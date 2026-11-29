from sqlalchemy import String, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.config.database import Base

class Dentist(Base):
    __tablename__ = "dentists"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    specialization: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(20), default="approved", nullable=False, index=True)
    schedules = relationship("DentistSchedule", back_populates="dentist", cascade="all, delete-orphan")
    appointments = relationship("Appointment", back_populates="dentist")
