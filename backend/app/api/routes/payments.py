"""Payment routes (the paid publish flow, State 13).

    POST /payments                      {bot_id}        → 201 checkout + Zarinpal redirect URL
    POST /payments/{payment_id}/verify  {}              → settlement; the SPA calls this when the
    user returns from the gateway

The checkout is created *before* the gateway call so the ledger never depends on a network round
trip; the redirect lands on `app_public_url/publish/callback`, where the frontend immediately
verifies. Publish (`POST /bots/{bot_id}/publish`) is in `builds.py` because it starts a build.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import PaymentServiceDep, WorkspaceId
from app.api.errors import ConflictError, NotFoundError
from app.api.schemas import PaymentCheckoutRequest
from app.application.payment_service import (
    CheckoutFailed,
    CheckoutNotConfigured,
    PaymentNotFound,
)

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_checkout(
    payload: PaymentCheckoutRequest, service: PaymentServiceDep, workspace: WorkspaceId
) -> dict:
    """Create a Zarinpal checkout for publishing this bot; returns the redirect URL."""
    try:
        return await service.create_checkout(workspace, payload.bot_id)
    except CheckoutNotConfigured as exc:
        raise ConflictError(str(exc), details={"reason": "gateway_not_configured"}) from exc
    except CheckoutFailed as exc:
        raise ConflictError(str(exc), details={"reason": "gateway_refused"}) from exc


@router.post("/{payment_id}/verify")
async def verify_payment(payment_id: str, service: PaymentServiceDep, workspace: WorkspaceId) -> dict:
    """Settle (or fail) the checkout; idempotent for already-paid rows."""
    try:
        return await service.verify(workspace, payment_id)
    except PaymentNotFound as exc:
        raise NotFoundError("payment", payment_id) from exc
