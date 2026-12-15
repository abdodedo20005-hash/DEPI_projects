"""Application settings, read from environment variables / .env (never hard-code secrets)."""
import os

import jwt
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-change-me"
DEV_SEED_PASSWORD = "ChangeMe123!"
MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"  # dev | test | production
    database_url: str = "sqlite:///./dev.db"
    jwt_secret: str = DEV_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    bcrypt_rounds: int = 12
    seed_password: str = DEV_SEED_PASSWORD
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_service_role_key: SecretStr = SecretStr("")

    @property
    def use_supabase(self) -> bool:
        return bool(self.supabase_url)

    def check_supabase(self) -> None:
        if not self.use_supabase:
            return
        if not (self.supabase_publishable_key and self.supabase_service_role_key.get_secret_value()):
            raise RuntimeError("Supabase needs its publishable key and backend service-role key")
        if not self.supabase_publishable_key.startswith("sb_publishable_"):
            try:
                role = jwt.decode(self.supabase_publishable_key, options={"verify_signature": False}).get("role")
            except jwt.PyJWTError:
                role = None
            if role != "anon":
                raise RuntimeError("SUPABASE_PUBLISHABLE_KEY must be a publishable or legacy anon key")
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise RuntimeError("Supabase requires a PostgreSQL DATABASE_URL")
        if not 1 <= self.max_upload_mb <= 5:
            raise RuntimeError("SUPABASE CV uploads require MAX_UPLOAD_MB between 1 and 5")

    # Login throttling (failed attempts only; disabled when APP_ENV=test so the suite can log in freely)
    login_max_attempts: int = 10
    login_window_seconds: int = 300
    # Trust the X-Forwarded-For header for the client address. Only set this behind a reverse proxy you control:
    # any client can send that header, so trusting it directly lets a password guesser mint a fresh counter per attempt.
    trusted_proxy: bool = False

    # How a booking confirmation is delivered: console (prints) | gmail (SMTP with GMAIL_* settings)
    email_sender: str = "console"

    # LLM: fake (default, no key needed) | anthropic | openai
    llm_provider: str = "fake"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_s: int = 60
    llm_cache_dir: str = ""  # set to a folder to cache LLM answers on disk (cheaper, reproducible evaluations)
    llm_base_url: str = ""  # only for OpenAI-compatible providers (e.g. Gemini: https://generativelanguage.googleapis.com/v1beta/openai/)
    llm_temperature: str = "0"  # a number, or empty / "default" to use the provider's default
    llm_max_calls: int = 0  # safety cap on LLM calls per process (0 = unlimited): protects your budget from loops
    llm_max_retries: int = 2  # short waits on per-minute rate limits before giving up / failing over
    llm_reasoning_effort: str = "low"  # sent to OpenAI-compatible providers; dropped automatically if unsupported
    # FREE setup: an ordered chain of presets, first = primary. Example: LLM_PROVIDERS=groq,gemini
    llm_providers: str = ""
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"  # the id the OpenAI-compatible endpoint accepts; "models/gemini-2.5-flash" 404s there
    openrouter_api_key: str = ""
    openrouter_model: str = ""  # free model ids change often: copy one ending in ":free" from openrouter.ai/models
    # Optional single fallback used automatically when the primary provider fails (rate limit, outage, no credit)
    llm_fallback_provider: str = ""
    llm_fallback_model: str = ""
    llm_fallback_api_key: str = ""
    llm_fallback_base_url: str = ""
    gmail_user: str = ""
    gmail_app_password: str = ""
    gmail_smtp_host: str = "smtp.gmail.com"
    gmail_smtp_port: int = 587

    # Embeddings
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    fake_embeddings: bool = True  # True = hashed bag-of-words vectors (no model download); set False for real runs

    upload_dir: str = "uploads"
    max_upload_mb: int = 5

    @property
    def temperature(self) -> float | None:
        t = self.llm_temperature.strip().lower()
        return None if t in ("", "default", "none") else float(t)

    def check_production(self) -> None:
        """Refuse to start with development defaults in production."""
        self.check_supabase()
        if self.app_env != "production" or self.use_supabase:
            return
        if self.jwt_secret == DEV_SECRET or len(self.jwt_secret) < MIN_SECRET_LENGTH:
            raise RuntimeError(f"JWT_SECRET must be set to a random secret of at least {MIN_SECRET_LENGTH} characters in production")
        if self.seed_password == DEV_SEED_PASSWORD:
            raise RuntimeError("SEED_PASSWORD must be changed in production (the demo password is public)")

    def insecure_defaults(self) -> list[str]:
        """Names of settings still on a development default (used for a start-up warning, never for a hard failure)."""
        if self.use_supabase:
            return []
        problems = []
        if self.jwt_secret == DEV_SECRET or len(self.jwt_secret) < MIN_SECRET_LENGTH:
            problems.append("JWT_SECRET")
        if self.seed_password == DEV_SEED_PASSWORD:
            problems.append("SEED_PASSWORD")
        return problems


profile_file = os.environ.get("TAWZEEFAI_ENV_FILE")
settings = Settings(_env_file=(".env", profile_file) if profile_file else ".env")
