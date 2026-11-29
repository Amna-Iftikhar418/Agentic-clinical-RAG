from datetime import datetime
from pydantic import BaseModel, Field
from backend.schemas.common import ORMModel
class AppointmentCreate(BaseModel):
    patient_id: int
    dentist_id: int
    start_at: datetime
    reason: str = Field(default="General consultation", max_length=250)
class AppointmentReschedule(BaseModel):
    start_at: datetime
class AppointmentOut(ORMModel):
    id: int
    patient_id: int
    dentist_id: int
    start_at: datetime
    end_at: datetime
    reason: str
    status: str
