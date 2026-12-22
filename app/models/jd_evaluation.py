from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, Float, ForeignKey, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base


class JDEvaluation(Base):
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    resume_id: Mapped[int] = mapped_column(
        ForeignKey("resume.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True, nullable=False
    )
    jd_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    job_description_preview: Mapped[str] = mapped_column(String(120), nullable=False)
    job_description: Mapped[str] = mapped_column(Text, nullable=False)
    match_score: Mapped[float] = mapped_column(Float, nullable=False)
    deterministic_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    evaluation_reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    matched_skills: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    missing_keywords: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
