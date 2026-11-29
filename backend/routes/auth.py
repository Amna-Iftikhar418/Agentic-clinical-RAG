"""Basic role-based account registration and login for the clinic application."""
import base64, hashlib, hmac, json, os, time
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import select
from backend.config.database import get_db
from backend.models.auth_user import AuthUser
from backend.models.patient import Patient
from backend.models.dentist import Dentist
from backend.config.settings import settings

router = APIRouter(prefix="/auth", tags=["Authentication"])
def _secret() -> bytes:
    value = (settings.auth_secret or "").strip()
    if len(value) < 32 or value.lower() in {
        "change-this-secret-before-production",
        "replace-with-a-long-random-secret",
        "secret",
    } or value.lower().startswith(("generate-at-least-", "replace-with-")):
        raise RuntimeError(
            "AUTH_SECRET must be configured in .env with at least 32 random characters."
        )
    return value.encode("utf-8")


def validate_auth_secret() -> None:
    """Fail application startup if token signing is not securely configured."""
    _secret()


def _hash(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return base64.b64encode(salt + digest).decode()

def _verify(password: str, stored: str) -> bool:
    try:
        raw = base64.b64decode(stored); salt, expected = raw[:16], raw[16:]
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
        return hmac.compare_digest(actual, expected)
    except Exception: return False

def _token(user: AuthUser) -> str:
    password_fingerprint = hashlib.sha256(str(getattr(user, "password_hash", "")).encode("utf-8")).hexdigest()
    payload = base64.urlsafe_b64encode(json.dumps({"uid":user.id,"exp":int(time.time())+86400,"pwd":password_fingerprint}).encode()).decode().rstrip("=")
    sig = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + sig



def bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer authentication. Please log in again.")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(401, "Missing bearer authentication. Please log in again.")
    return token
def current_user(token: str, db: Session) -> AuthUser:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected): raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload)%4)))
        if data["exp"] < time.time(): raise ValueError()
        user = db.get(AuthUser, int(data["uid"]))
        if not user:
            raise ValueError()
        expected_password_fingerprint = hashlib.sha256(str(getattr(user, "password_hash", "")).encode("utf-8")).hexdigest()
        if not hmac.compare_digest(str(data.get("pwd", "")), expected_password_fingerprint):
            raise ValueError()
        # Re-check the linked clinic record on every request. This makes
        # deactivation effective immediately for already-issued bearer tokens.
        if user.role == "admin":
            return user
        person = (db.get(Patient, user.patient_id) if user.role == "patient"
                  else db.get(Dentist, user.dentist_id) if user.role == "doctor" else None)
        if person is None:
            raise HTTPException(403, "This clinic account is inactive. Please contact the clinic.")
        if user.role == "doctor" and person.approval_status != "approved":
            raise HTTPException(403, "Your dentist registration is pending administrator approval.")
        if not person.active:
            raise HTTPException(403, "This clinic account is inactive. Please contact the clinic.")
        return user
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(401, "Your session is invalid or expired. Please log in again.")

class RegisterIn(BaseModel):
    role: str
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: str | None = None
    specialization: str | None = None
    notes: str | None = None

class LoginIn(BaseModel):
    email: EmailStr
    password: str

@router.post("/register")
def register(data: RegisterIn, db: Session = Depends(get_db)):
    role = data.role.lower().strip()
    if role not in {"patient", "doctor"}: raise HTTPException(400, "Role must be patient or doctor.")
    if db.scalar(select(AuthUser).where(AuthUser.email == data.email.lower())): raise HTTPException(409, "An account with this email already exists.")
    try:
        if role == "patient":
            if not data.phone: raise HTTPException(400, "Phone number is required for patient registration.")
            from sqlalchemy import func
            from sqlalchemy.exc import IntegrityError
            from backend.schemas.patient import PatientCreate
            payload = PatientCreate(full_name=data.full_name.strip(), phone=data.phone, email=data.email, notes=data.notes)
            if db.scalar(select(Patient).where(Patient.phone == payload.phone)):
                raise HTTPException(400, "A patient with this phone number already exists.")
            if payload.email and db.scalar(select(Patient).where(func.lower(Patient.email) == str(payload.email).lower())):
                raise HTTPException(400, "A patient with this email already exists.")
            patient = Patient(**payload.model_dump())
            db.add(patient)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                raise HTTPException(400, "A patient with these contact details already exists.")
            user = AuthUser(email=data.email.lower(), password_hash=_hash(data.password), role=role, patient_id=patient.id)
        else:
            if not data.specialization: raise HTTPException(400, "Specialization is required for doctor registration.")
            dentist = Dentist(full_name=data.full_name.strip(), specialization=data.specialization.strip(), active=False, approval_status="pending")
            db.add(dentist); db.flush()
            user = AuthUser(email=data.email.lower(), password_hash=_hash(data.password), role=role, dentist_id=dentist.id, display_name=data.full_name.strip())
        db.add(user); db.commit(); db.refresh(user)
        if role == "doctor":
            return {"pending_approval": True, "message": "Registration submitted. Your account will be available after clinic administrator approval.", "user": {"id":user.id,"email":user.email,"role":user.role,"full_name":data.full_name,"patient_id":None,"dentist_id":user.dentist_id}}
        return {"token":_token(user),"user":{"id":user.id,"email":user.email,"role":user.role,"full_name":data.full_name,"patient_id":user.patient_id,"dentist_id":user.dentist_id}}
    except HTTPException: db.rollback(); raise
    except Exception as exc: db.rollback(); raise HTTPException(400, str(exc))

@router.post("/login")
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(AuthUser).where(AuthUser.email == data.email.lower()))
    if not user or not _verify(data.password, user.password_hash): raise HTTPException(401, "Invalid email or password.")
    if user.role == "admin":
        return {"token":_token(user),"user":{"id":user.id,"email":user.email,"role":"admin","full_name":user.display_name or settings.admin_full_name,"patient_id":None,"dentist_id":None}}
    person = db.get(Patient, user.patient_id) if user.role == "patient" else db.get(Dentist, user.dentist_id)
    if not person: raise HTTPException(403, "This clinic account is inactive.")
    if user.role == "doctor" and person.approval_status != "approved": raise HTTPException(403, "Your dentist registration is pending administrator approval.")
    if not person.active: raise HTTPException(403, "This clinic account is inactive.")
    return {"token":_token(user),"user":{"id":user.id,"email":user.email,"role":user.role,"full_name":person.full_name,"patient_id":user.patient_id,"dentist_id":user.dentist_id}}

class AssistantIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=12)


def _public_user(user: AuthUser, db: Session):
    if user.role == "admin":
        return {"id": user.id, "email": user.email, "role": "admin", "full_name": user.display_name or settings.admin_full_name, "patient_id": None, "dentist_id": None}
    person = db.get(Patient, user.patient_id) if user.role == "patient" else db.get(Dentist, user.dentist_id)
    if not person or not person.active:
        raise HTTPException(403, "This clinic account is inactive.")
    return {"id": user.id, "email": user.email, "role": user.role,
            "full_name": person.full_name, "patient_id": user.patient_id,
            "dentist_id": user.dentist_id}


def _email_in(text: str):
    import re
    match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", text, re.I)
    return match.group(0).lower() if match else None



@router.get("/me")
def who_am_i(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """Validate a persisted bearer token and return the current role-scoped user."""
    user = current_user(bearer_token(authorization), db)
    if user.role == "admin":
        return {"id": user.id, "email": user.email, "role": "admin",
                "full_name": user.display_name or settings.admin_full_name,
                "patient_id": None, "dentist_id": None}
    person = db.get(Patient, user.patient_id) if user.role == "patient" else db.get(Dentist, user.dentist_id)
    if not person or not person.active:
        raise HTTPException(403, "This clinic account is inactive.")
    if user.role == "doctor" and person.approval_status != "approved":
        raise HTTPException(403, "Your dentist registration is pending administrator approval.")
    return {"id": user.id, "email": user.email, "role": user.role,
            "full_name": person.full_name, "patient_id": user.patient_id,
            "dentist_id": user.dentist_id}


@router.post("/assistant")
def registration_assistant(data: AssistantIn, db: Session = Depends(get_db)):
    """Conversational public onboarding; authentication is completed only by the password form."""
    message = data.message.strip()
    normalized = message.lower().strip()
    history = data.history[-10:]
    history_text = " ".join(str(item.get("content", "")) for item in history).lower()

    register_intent = any(word in normalized for word in ("register", "sign up", "signup", "create account", "new account", "join"))
    patient_role = any(word in normalized for word in ("patient", "paitent"))
    doctor_role = any(word in normalized for word in ("doctor", "dentist"))
    login_intent = any(term in normalized for term in ("login", "log in", "log me in", "sign in"))
    was_asking_email = any(term in history_text for term in ("what is your email", "share your email", "what's your email", "email address")) and any(term in history_text for term in ("login", "log in", "sign in"))

    if login_intent:
        return {"reply": "Sure! What is your registered email address?", "action": "ask_login_email", "role": None}

    email = _email_in(message) if was_asking_email else None
    if email:
        user = db.scalar(select(AuthUser).where(AuthUser.email == email))
        if not user:
            return {"reply": "I couldn't find an account with that email. Would you like to register as a patient or a doctor?", "action": "none", "role": None}
        person = db.get(Patient, user.patient_id) if user.role == "patient" else db.get(Dentist, user.dentist_id)
        if not person or not person.active:
            raise HTTPException(403, "This clinic account is inactive.")
        # Email is an identifier, never proof of identity. Do not issue a token
        # from the public conversational endpoint; the secure login form verifies
        # the password through POST /auth/login.
        return {
            "reply": (
                f"I found the account for **{email}**. For your security, "
                "please enter your password in the secure Login form. "
                "Do not send your password in this chat."
            ),
            "action": "prompt_secure_login",
            "role": user.role,
        }

    if register_intent:
        if patient_role:
            return {"reply": "Absolutely! Let's register you as a **patient**. Please enter your details in the patient registration form.", "action": "open_registration", "role": "patient"}
        if doctor_role:
            return {"reply": "Absolutely! Let's register you as a **doctor**. Please enter your details in the doctor registration form.", "action": "open_registration", "role": "doctor"}
        return {"reply": "Of course! Are you registering as a **patient** or a **doctor**?", "action": "choose_role", "role": None}

    if patient_role and any(term in history_text for term in ("register", "sign up", "create account")):
        return {"reply": "Great! I've selected patient registration. Please complete the patient registration details.", "action": "open_registration", "role": "patient"}
    if doctor_role and any(term in history_text for term in ("register", "sign up", "create account")):
        return {"reply": "Great! I've selected doctor registration. Please complete the doctor registration details.", "action": "open_registration", "role": "doctor"}

    if normalized in {"hi", "hello", "hey", "salam", "assalam o alaikum", "good morning", "good afternoon"}:
        return {"reply": "Hello! 👋 Welcome to Dental Clinic AI. I can help you find dentists, manage appointments, or register an account. What would you like to do?", "action": "none", "role": None}

    clinic_intent = any(term in normalized for term in ("doctor", "dentist", "appointment", "available", "slot", "history", "book", "cancel", "reschedule"))
    if clinic_intent:
        return {"reply": "I can help with that. First, tell me your registered email address to log in, or say **register me as a patient** / **register me as a doctor** if you're new.", "action": "none", "role": None}

    return {"reply": "I'm your Dental Clinic AI assistant. You can ask about clinic services, say **login me**, or say **register me as a patient** or **register me as a doctor**.", "action": "none", "role": None}
