"""Zarinpal payment gateway client (REST).

Prefix-API on `{base}/pg/v4/payment/...`:

* `request`  → `{data: {authority}}` or `{errors: {...}}`; the frontend then sends the user to
  `{base}/pg/StartPay/{authority}`;
* `verify`   → `{data: {code: 100|101, ref_id}}`; 100 = new verification, 101 = already verified
  (both count as settled, which makes the verify call idempotent).

Only this module knows about statuses like `-71` ("authority cancelled"): everything is mapped to
either a settled payment, a failed payment (`failure` dict for the row), or a `GatewayError` for
transport problems — the application layer never parses gateway error codes (Rule 38).
"""

from __future__ import annotations

import httpx

from app.infrastructure.logging_config import get_logger

logger = get_logger(__name__)

OK_NEW = 100
OK_ALREADY_VERIFIED = 101


class ZarinpalNotConfigured(Exception):
    """Raised when no merchant id is set: requests fail closed (no gateway call is made)."""


class GatewayError(Exception):
    """Transport-level failure; the checkout stays pending so the user can retry verify."""


class ZarinpalClient:
    def __init__(self, merchant_id: str, base_url: str) -> None:
        self._merchant_id = merchant_id
        self._base = base_url.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self._merchant_id)

    def start_pay_url(self, authority: str) -> str:
        return f"{self._base}/pg/StartPay/{authority}"

    async def request(self, *, amount_toman: int, callback_url: str, description: str) -> dict:
        if not self._merchant_id:
            raise ZarinpalNotConfigured("zarinpal merchant id is not configured")
        payload = {
            "merchant_id": self._merchant_id,
            "amount": amount_toman,
            "callback_url": callback_url,
            "description": description,
        }
        data = await self._post("/pg/v4/payment/request.json", payload)
        authority = data.get("authority")
        if not authority:
            raise GatewayError(str(data.get("errors") or data))
        return {"authority": str(authority)}

    async def verify(self, *, authority: str, amount_toman: int) -> dict:
        if not self._merchant_id:
            raise ZarinpalNotConfigured("zarinpal merchant id is not configured")
        payload = {
            "merchant_id": self._merchant_id,
            "amount": amount_toman,
            "authority": authority,
        }
        data = await self._post("/pg/v4/payment/verify.json", payload)
        code = data.get("code")
        if code in (OK_NEW, OK_ALREADY_VERIFIED):
            return {"settled": True, "already_verified": code == OK_ALREADY_VERIFIED,
                    "ref_id": str(data.get("ref_id") or "")}
        return {"settled": False, "code": code, "message": str(data.get("message") or data)}

    async def _post(self, path: str, payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(f"{self._base}{path}", json=payload)
        except httpx.HTTPError as exc:
            logger.error("zarinpal request failed", extra={"path": path, "error": str(exc)})
            raise GatewayError(f"payment gateway unreachable: {exc}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise GatewayError(f"payment gateway returned non-json body: {response.status_code}") from exc
        data = body.get("data")
        # A gateway `errors` body carries no `data`; treat it as a caller-fixable rejection.
        if data is None:
            raise GatewayError(str(body.get("errors") or body))
        return data


def gateway_from_settings(settings) -> ZarinpalClient:
    return ZarinpalClient(
        merchant_id=settings.zarinpal_merchant_id,
        base_url=settings.zarinpal_base_url,
    )


__all__ = [
    "GatewayError",
    "ZarinpalClient",
    "ZarinpalNotConfigured",
    "gateway_from_settings",
]
