from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    environment: str = "development"

    database_url: str

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30

    email_confirm_code_expire_minutes: int = 15
    password_reset_code_expire_minutes: int = 10
    password_reset_session_expire_minutes: int = 10
    email_change_code_expire_minutes: int = 15

    smtp_host: str
    smtp_port: int = 587
    smtp_username: str
    smtp_password: str
    smtp_from_email: str
    smtp_from_name: str = "BookMe"

    frontend_url: str = "http://localhost:3000"

    reminder_lead_minutes: int = 60
    reminder_check_interval_minutes: int = 5
    high_risk_reminder_lead_minutes: int = 1440

    anthropic_api_key: str | None = None

    stripe_secret_key: str | None = None
    stripe_webhook_secret: str | None = None


settings = Settings()
