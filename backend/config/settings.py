from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    groq_api_key: str
    groq_model: str = "openai/gpt-oss-120b"
    database_url: str
    auth_secret: str | None = None
    admin_email: str | None = None
    admin_password: str | None = None
    admin_full_name: str = "Clinic Administrator"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
