from sqlalchemy import Integer, ForeignKey, DateTime, String, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.config.database import Base

class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (Index("ix_active_dentist_start", "dentist_id", "start_at", postgresql_where=text("status = 'booked'"), sqlite_where=text("status = 'booked'")),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False)
    dentist_id: Mapped[int] = mapped_column(ForeignKey("dentists.id"), nullable=False)
    start_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(250), default="General consultation", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="booked", nullable=False, index=True)
    patient = relationship("Patient", back_populates="appointments")
    dentist = relationship("Dentist", back_populates="appointments")
