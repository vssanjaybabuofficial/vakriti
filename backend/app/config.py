"""Runtime configuration. Values come from env vars (prefix VAKRITI_) or .env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VAKRITI_", env_file=".env", extra="ignore")

    # Gemini access: Vertex AI (uses hackathon credits) when use_vertex is True,
    # otherwise an AI Studio API key (GOOGLE_API_KEY) for local development.
    use_vertex: bool = True
    gcp_project: str = ""
    gcp_location: str = "us-central1"

    live_model: str = "gemini-live-2.5-flash-native-audio"
    pro_model: str = "gemini-2.5-pro"
    flash_model: str = "gemini-2.5-flash"
    voice_name: str = "Kore"

    database_url: str = "sqlite+aiosqlite:///./vakriti.db"
    doc_vault_bucket: str = ""  # empty -> local ./vault directory
    portal_base_url: str = "http://localhost:8090"

    undo_window_seconds: float = 15.0
    max_harness_retries: int = 3
    low_confidence_threshold: float = 0.6
    max_asr_misses: int = 2
    pdf_max_bytes: int = 200 * 1024

    whatsapp_token: str = ""
    whatsapp_phone_id: str = ""
    whatsapp_verify_token: str = "vakriti-dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
