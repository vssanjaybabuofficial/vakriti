"""Runtime configuration (non-secret). Values come from env vars (prefix VAKRITI_) or .env.

Secrets (Gemini API key, WhatsApp token, database URL) are NOT settings: they are read from
Google Secret Manager through `app.security.secrets`."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VAKRITI_", env_file=".env", extra="ignore")

    # Gemini access: Vertex AI when use_vertex is True, otherwise an AI Studio API key
    # read from Secret Manager (secret `gemini-api-key`).
    use_vertex: bool = True
    secrets_backend: str = "gcp"  # gcp = Secret Manager; env = tests/CI only
    gcp_project: str = ""
    gcp_location: str = "global"  # text/vision/embeddings (gemini-3.x is served from the global endpoint)
    gcp_live_location: str = "us-central1"  # Gemini Live (voice) is regional

    live_model: str = "gemini-3.8-live"
    pro_model: str = "gemini-3.1-pro-preview"
    flash_model: str = "gemini-3.8-flash"
    voice_name: str = "Kore"

    # Local default; in the cloud the `db-url` secret overrides it (see database_url_resolved).
    database_url: str = "sqlite+aiosqlite:///./vakriti.db"
    doc_vault_bucket: str = ""  # empty -> local ./vault directory
    portal_base_url: str = "http://localhost:8090"

    undo_window_seconds: float = 15.0
    max_harness_retries: int = 3
    low_confidence_threshold: float = 0.6
    max_asr_misses: int = 2
    pdf_max_bytes: int = 200 * 1024

    whatsapp_verify_token: str = "vakriti-dev"

    # Memory & context (see app/memory, app/harness/context.py)
    context_char_budget: int = 6000  # cap on the context pack injected into one model call
    memory_episode_window: int = 5  # recent episodes recalled per agent step
    harness_backoff_seconds: float = 0.2  # base for exponential backoff between retries

    # Agent memory backend (see app/memory/store.py): local = case database; gcp = Firestore + Vertex AI
    # Vector Search (semantic) + Memory Bank (lessons). Cloud Run sets gcp.
    memory_backend: str = "local"
    firestore_database: str = "(default)"
    vector_location: str = "asia-south1"
    vector_index: str = ""  # projects/<p>/locations/<loc>/indexes/<id> (streaming updates)
    vector_endpoint: str = ""  # projects/<p>/locations/<loc>/indexEndpoints/<id> (public endpoint)
    vector_deployed_index_id: str = "vakriti_semantic"
    agent_engine: str = ""  # projects/<p>/locations/<loc>/reasoningEngines/<id>; empty = lessons stay semantic

    # Semantic recall: Vertex/Gemini embeddings (keyword overlap when off/offline)
    memory_embeddings: bool = True
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    memory_min_similarity: float = 0.55  # cosine floor for a vector-only hit (keyword hits always qualify)

    # Analytics: audit + episodic rows copied to BigQuery by /tasks/export (empty dataset = off)
    analytics_dataset: str = ""  # e.g. "vakriti" -> <project>.vakriti.audit_events / memory_episodic

    def database_url_resolved(self) -> str:
        from app.security.secrets import secrets

        return secrets().get("database_url") or self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
