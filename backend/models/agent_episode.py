"""Structured record of meaningful, authenticated agent tool executions."""
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.config.database import Base


class AgentEpisode(Base):
    __tablename__ = "agent_episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Account scope is authoritative. patient_id remains useful for patient
    # events and doctor events involving a patient, but is nullable for doctor
    # schedule and directory actions.
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE", name="fk_agent_episodes_user_id_auth_users"), index=True, nullable=True
    )
    role: Mapped[str | None] = mapped_column(String(20), index=True, nullable=True)
    patient_id: Mapped[int | None] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), index=True, nullable=True
    )
    thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    action_arguments: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    outcome: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
