"""Application configuration loaded from the root .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Typed runtime settings for the HIPAA Clinical Workflow Orchestrator."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core application
    app_env: str = "development"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:3000"
    backend_url: str = "http://localhost:8000"

    # Security & HIPAA encryption
    phi_aes256_key: str

    # Database & Redis
    database_url: str = (
        "postgresql+asyncpg://hipaa_user:hipaa_local_dev_password@localhost:5432/hipaa_orchestrator"
    )
    redis_url: str = "redis://localhost:6379/0"

    # EMR Sandbox (HAPI FHIR R4)
    fhir_base_url: str = "http://localhost:8080/fhir"

    # LLM Provider
    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    # Trello (Non-PHI Operations Board)
    trello_auth_mode: str = "oauth2"
    trello_client_id: str = ""
    trello_client_secret: str = ""
    trello_redirect_uri: str = "http://localhost:3000/"
    trello_access_token: str = ""
    trello_refresh_token: str = ""
    trello_api_key: str = ""
    trello_api_token: str = ""
    trello_board_id: str = ""
    trello_list_triage: str = ""
    trello_list_refill: str = ""
    trello_list_urgent: str = ""
    trello_list_approved: str = ""
    trello_list_hold: str = ""
    trello_list_lab_review: str = ""
    trello_list_completed: str = ""

    # Mock Legacy Pharmacy Portal
    mock_pharmacy_url: str = "http://localhost:3000/mock-pharmacy"
    mock_pharmacy_username: str = "pharmacist@legacyrx.local"
    mock_pharmacy_password: str = "DemoLegacyPass2026!"
    # Browser agent route in the Next.js app; secret must match PORTAL_AGENT_SECRET there.
    portal_agent_url: str = "http://localhost:3000/api/portal-agent"
    portal_agent_secret: str = ""

    # Path A API-enabled pharmacy (mock receiver hosted in this FastAPI app)
    pharmacy_api_url: str = "http://localhost:8000/api/v1/pharmacy/mock-api/orders"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
