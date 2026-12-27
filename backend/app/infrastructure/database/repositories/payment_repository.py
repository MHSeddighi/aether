"""Payment persistence (Zarinpal checkout records).

Owned payments reuse the dict-shaped read contract the build repository uses: the application layer
sees plain data, this class does the row mapping, and tests can substitute a fake (Rule 38).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.domain.ids import new_id
from app.infrastructure.database.tables import PaymentRow
from app.infrastructure.logging_config import get_logger

logger = get_logger(__name__)


def payment_to_dict(row: PaymentRow) -> dict[str, Any]:
    return {
        "payment_id": row.id,
        "workspace_id": row.workspace_id,
        "bot_id": row.bot_id,
        "amount": row.amount,
        "status": row.status,
        "authority": row.authority,
        "ref_id": row.ref_id,
        "failure": row.failure,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


class PaymentRepository:
    def __init__(self, session) -> None:
        self._session = session

    async def add(self, payment: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC)
        row = PaymentRow(
            id=payment["payment_id"],
            workspace_id=payment["workspace_id"],
            bot_id=payment["bot_id"],
            amount=int(payment["amount"]),
            status=str(payment["status"]),
            authority=payment.get("authority"),
            created_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row, ["id", "created_at"])
        return payment_to_dict(row)

    async def get(self, payment_id: str, workspace_id: str) -> dict[str, Any] | None:
        row = await self._session.get(PaymentRow, payment_id)
        if row is None or row.workspace_id != workspace_id:
            return None
        return payment_to_dict(row)

    async def latest_settled_for_bot(self, bot_id: str, workspace_id: str) -> dict[str, Any] | None:
        """The most recent `paid` payment for this bot, if any."""
        result = await self._session.execute(
            select(PaymentRow)
            .where(
                PaymentRow.bot_id == bot_id,
                PaymentRow.workspace_id == workspace_id,
                PaymentRow.status == "paid",
            )
            .order_by(PaymentRow.created_at.desc())
            .limit(1)
        )
        row = result.scalars().first()
        return payment_to_dict(row) if row else None

    async def mark_result(
        self,
        payment_id: str,
        *,
        status: str,
        ref_id: str | None = None,
        failure: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        row = await self._session.get(PaymentRow, payment_id)
        if row is None:
            return None
        row.status = status
        row.ref_id = ref_id
        row.failure = failure
        row.finished_at = datetime.now(UTC)
        await self._session.flush()
        return payment_to_dict(row)


def new_payment_id() -> str:
    return new_id("pay")
