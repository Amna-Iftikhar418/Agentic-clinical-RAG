from pydantic import BaseModel, Field
from backend.schemas.common import ORMModel
class DentistCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    specialization: str = Field(min_length=2, max_length=120)
class DentistOut(ORMModel):
    id: int
    full_name: str
    specialization: str
    active: bool
