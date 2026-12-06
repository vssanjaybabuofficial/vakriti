"""Runtime configuration (non-secret). Values come from env vars (prefix VAKRITI_) or .env.

Secrets (Gemini API key, WhatsApp token, database URL) are NOT settings: they are read from
Google Secret Manager through `app.security.secrets`."""
import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # VAKRITI_ENV_FILE picks the settings file; "" turns it off (the test suite does this so a real Backend/.env
    # with cloud buckets/KMS never leaks into offline tests).
    model_config = SettingsConfigDict(env_prefix="VAKRITI_", env_file=os.environ.get("VAKRITI_ENV_FILE", ".env") or None,
                                      extra="ignore")

    # Gemini access: Vertex AI when use_vertex is True, otherwise an AI Studio API key
    # read from Secret Manager (secret `gemini-api-key`).
    use_vertex: bool = True
    # gcp = Secret Manager; env = environment variables + .env.secrets.local (local dev / tests).
    # Empty = "env" when env == local, otherwise "gcp" (see secrets_backend_resolved).
    secrets_backend: str = ""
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

    # ------------------------------------------------------------------ Vakriti 2.0 (M1)
    env: str = "local"  # local | staging | prod
    allowed_origins: str = "http://localhost:5173"  # comma separated; CORS allow-list
    public_api_url: str = "http://localhost:8080"
    gcp_project_number: str = ""
    gcp_region: str = "asia-south1"
    lite_model: str = ""  # Flash-Lite for cheap classification (abuse, routing); empty = flash_model
    model_armor_template: str = ""
    db_pool_size: int = 5
    secrets_file: str = ".env.secrets.local"  # read by the env secrets backend when present; "" = off

    # Storage
    bucket_docs: str = ""
    bucket_policy: str = ""
    bucket_wa: str = ""
    retention_wa_days: int = 7
    retention_docs_days: int = 365
    doc_max_kb: int = 200

    # Auth (M3)
    auth_mode: str = ""  # dev | firebase | none (legacy open API, local only). Empty = dev when env=local
    firebase_project_id: str = ""
    appcheck_enforce: bool = False
    auth_emulator_host: str = ""  # e.g. localhost:9099
    dev_token_ttl_hours: int = 12
    step_up_minutes: int = 10
    dev_step_up_code: str = "123456"
    block_cache_seconds: float = 60.0
    probe_threshold: int = 20  # 403/404s per user in 10 minutes before an id-probing flag

    # Demo portal OAuth client (M9)
    portal_client_id: str = "vakriti-assistant"
    portal_redirect_uri: str = "vakriti://portal-linked"
    portal_mode: str = "draft"  # draft (agent saves drafts only) | final_submit (legacy agent submits)
    token_kms_key: str = ""  # KMS key for refresh-token envelope encryption; empty = Fernet dev key
    portal_link_pause_hours: int = 24  # after a new-device login
    portal_agent_headless: bool = True
    portal_agent_vision_heal: bool = True

    # Background work (M9)
    worker_url: str = "http://localhost:8081"
    worker_mode: str = ""  # inline (in-process queue) | manual (queued until /tasks/jobs) | cloud_tasks
    tasks_queue: str = "vakriti-jobs"
    tasks_location: str = "asia-south1"
    tasks_sa: str = ""

    # WhatsApp (non-secret)
    whatsapp_waba_id: str = ""
    whatsapp_template_status: str = "application_status_update"
    whatsapp_template_query: str = "application_query_raised"

    # Limits and analytics
    quota_messages_per_day: int = 200
    quota_live_seconds_per_day: int = 900
    rate_limit_per_min: int = 30
    kill_switch: bool = False
    # A budget alert pushed to /tasks/budget-alert turns the runtime kill switch on once the actual spend reaches
    # this fraction of the budget (1.0 = 100 %). Forecast-only alerts never do.
    budget_kill_threshold: float = 1.0

    # Assistant (M6)
    fake_llm: bool = False  # deterministic offline assistant (no Gemini)
    assistant_max_tool_hops: int = 6
    assistant_history_messages: int = 20
    draft_undo_seconds: float = 10.0
    public_schemes: str = "DHAS,DEP,DIC"  # the only schemes new user-facing flows offer
    legacy_schemes_in_memory: bool = False  # seed the old prototype schemes into semantic memory

    # Fraud checks (M17)
    risk_hold_threshold: int = 60
    # Layer-3 abuse signals (M12/M17): thresholds per account / CSC per day (flags, never automatic blocks)
    abuse_messages_per_day: int = 150
    abuse_cases_per_account_day: int = 5
    abuse_cases_per_csc_day: int = 60
    abuse_beneficiaries_per_account: int = 3
    abuse_ineligible_attempts: int = 3

    # WhatsApp chat-export import (M11)
    wa_import_max_mb: int = 50
    wa_window_hours: int = 24  # Meta customer-service window: free-form replies only inside it

    # Policies (M12)
    policy_max_mb: int = 20
    policy_chunk_chars: int = 800
    case_id_format: str = "ulid"  # ulid | legacy (C123456)

    @property
    def is_local(self) -> bool:
        return self.env == "local"

    def secrets_backend_resolved(self) -> str:
        return self.secrets_backend or ("env" if self.is_local else "gcp")

    def auth_mode_resolved(self) -> str:
        mode = self.auth_mode or ("dev" if self.is_local else "firebase")
        if mode in {"dev", "none"} and not self.is_local:
            raise RuntimeError(f"VAKRITI_AUTH_MODE={mode} is only allowed when VAKRITI_ENV=local")
        return mode

    def worker_mode_resolved(self) -> str:
        return self.worker_mode or ("inline" if self.is_local else "cloud_tasks")

    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def public_scheme_codes(self) -> list[str]:
        return [c.strip().upper() for c in self.public_schemes.split(",") if c.strip()]

    def database_url_resolved(self) -> str:
        from app.security.secrets import secrets

        return secrets().get("database_url") or self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
