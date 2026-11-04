import uuid
from decimal import Decimal
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Numeric, DateTime, ForeignKey, Index, TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base
from app.core.budget_config import Cost


class CostType(TypeDecorator):
    """
    SQLAlchemy TypeDecorator mapping PostgreSQL Numeric(24, 12) to Python Cost(Decimal).
    Guarantees sub-nanodollar financial precision while allowing seamless arithmetic/comparison.
    """
    impl = Numeric(24, 12)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is not None:
            return Cost(str(value))
        return None

    def process_bind_param(self, value, dialect):
        if value is not None:
            return Decimal(str(value))
        return None


class ApiUsageLedger(Base):
    __tablename__ = "api_usage_ledger"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True, index=True
    )

    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="gemini")
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="reserved", index=True)

    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    estimated_cost_usd: Mapped[Cost] = mapped_column(CostType(), default=Cost("0.0"), nullable=False)
    actual_cost_usd: Mapped[Cost] = mapped_column(CostType(), default=Cost("0.0"), nullable=False)
    pricing_version: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True, index=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)

    # Reconciliation audit fields (Task 1.3)
    reconciled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciliation_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    repository = relationship("Repository", foreign_keys=[repository_id])
    reconciler = relationship("User", foreign_keys=[reconciled_by])
