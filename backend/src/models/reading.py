from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, utcnow


class Reading(Base):
    """One rack measurement. The incrementing key keeps retest order stable."""

    __tablename__ = "readings"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch: Mapped[str] = mapped_column(String(36), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    sample_id: Mapped[str] = mapped_column(String(120), index=True)
    tension_n: Mapped[float]
    observed_drop_mm: Mapped[float]
    actor: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
