from sqlalchemy import Integer, ForeignKey, Time, Boolean, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.config.database import Base

class DentistSchedule(Base):
    __tablename__ = "dentist_schedules"
    __table_args__ = (UniqueConstraint("dentist_id", "weekday", name="uq_dentist_weekday"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dentist_id: Mapped[int] = mapped_column(ForeignKey("dentists.id", ondelete="CASCADE"), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # Monday=0
    start_time: Mapped[object] = mapped_column(Time, nullable=False)
    end_time: Mapped[object] = mapped_column(Time, nullable=False)
    slot_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dentist = relationship("Dentist", back_populates="schedules")
