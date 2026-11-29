import re
from pydantic import BaseModel, Field, field_validator, EmailStr, ConfigDict
from backend.schemas.common import ORMModel

def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("0092"): digits = digits[2:]
    if digits.startswith("92") and len(digits) == 12: return "+" + digits
    if digits.startswith("0") and len(digits) == 11: return "+92" + digits[1:]
    if len(digits) == 10: return "+92" + digits
    if value and value.strip().startswith("+") and 10 <= len(digits) <= 15: return "+" + digits
    raise ValueError("Enter a valid phone number, e.g. 03001234567 or +923001234567")

class PatientCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=10, max_length=20)
    email: EmailStr | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value): return normalize_phone(value)

class PatientUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, min_length=10, max_length=20)
    email: EmailStr | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value): return normalize_phone(value) if value is not None else value

class PatientOut(ORMModel):
    id: int
    full_name: str
    phone: str
    email: str | None
    notes: str | None

class PatientListOut(BaseModel):
    id: int
    full_name: str
    model_config = ConfigDict(from_attributes=True)
