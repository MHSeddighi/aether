"""Payment use cases: the publish checkout flow.

    POST /payments          → create checkout, redirect user to Zarinpal
    POST /payments/{id}/verify → called when the user returns; settles or fails
    POST /bots/{id}/publish → requires a settled payment; starts the prod build

Payments are append-only decisions, so the pending row is created before any gateway call lands and
the verify endpoint is idempotent. The publish gate re-reads settlement state at request time —
a `paid` row from a previous checkout is checked again inside the publish route (single source, the
payments table).
"""

from __future__ import annotations

from app.application.ports import PaymentRepositoryPort, ZarinpalGateway
from app.domain.ids import new_id


class CheckoutNotConfigured(Exception):
    """`zarinpal_merchant_id` is unset: the API must fail closed, not redirect to nowhere."""


class CheckoutFailed(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PaymentNotFound(Exception):
    def __init__(self, payment_id: str) -> None:
        super().__init__(f"payment {payment_id!r} was not found")
        self.payment_id = payment_id


class PaymentService:
    def __init__(
        self,
        payments: PaymentRepositoryPort,
        gateway: ZarinpalGateway,
        *,
        price_toman: int,
        app_public_url: str,
    ) -> None:
        self._payments = payments
        self._gateway = gateway
        self._price = price_toman
        # The gateway calls the browser back here; the SPA route verifies on landing.
        self._callback = f"{app_public_url.rstrip('/')}/publish/callback"

    async def create_checkout(self, workspace_id: str, bot_id: str) -> dict:
        """One pending row per checkout: no gateway call mutates state before this commit.
        Returns the redirect payload for the frontend. Idempotent at the row level (new id per call)
        so a double-click creates two checkouts but never overwrites a settled one.
        """
        if not getattr(self._gateway, "configured", True):
            raise CheckoutNotConfigured("the payment gateway is not configured")
        payment_id = new_id("pay")
        payment = await self._payments.add(
            {
                "payment_id": payment_id,
                "workspace_id": workspace_id,
                "bot_id": bot_id,
                "amount": self._price,
                "status": "pending",
            }
        )
        try:
            request = await self._gateway.request(
                amount_toman=self._price,
                callback_url=f"{self._callback}?payment_id={payment_id}",
                description=f"Publish bot {bot_id}",
            )
        except Exception as exc:
            await self._payments.mark_result(payment_id, status="failed", failure={"message": str(exc)})
            raise CheckoutFailed(f"payment gateway refused the checkout: {exc}") from exc
        return {
            **payment,
            "authority": request["authority"],
            "redirect_url": self._start_pay_url(request["authority"]),
        }

    def _start_pay_url(self, authority: str) -> str:
        return getattr(self._gateway, "start_pay_url", lambda a: f"{a}")(authority)

    async def verify(self, workspace_id: str, payment_id: str) -> dict:
        """Settle the checkout from the gateway's answer about *this* authority.

        A gateway refusal marks the row `failed` with the gateway's message (the UI shows it); a
        settle marks it `paid` with the ref id. Re-verifying a paid row re-verifies the same
        authority — Zarinpal answers 101 for "already verified", so the call is idempotent.
        """
        payment = await self._payments.get(payment_id, workspace_id)
        if payment is None:
            raise PaymentNotFound(payment_id)
        if payment["status"] == "paid":
            return payment  # already settled; nothing to ask the gateway again about
        verification = await self._gateway.verify(
            authority=payment["authority"] or "", amount_toman=payment["amount"]
        )
        if verification.get("settled"):
            updated = await self._payments.mark_result(
                payment_id, status="paid", ref_id=verification.get("ref_id")
            )
            return {**(updated or payment), "status": "paid"}
        failure = {
            "code": verification.get("code"),
            "message": verification.get("message", "payment was not settled"),
        }
        await self._payments.mark_result(payment_id, status="failed", failure=failure)
        return {**(await self._payments.get(payment_id, workspace_id) or payment), "failure": failure}
