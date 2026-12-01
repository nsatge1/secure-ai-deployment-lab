"""Application settings, read from environment variables only."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings shared by the API and the ingestion."""

    # No env_file: inside the container, Compose injects only the variables this service needs.
    model_config = SettingsConfigDict(extra="ignore")

    # An unexpected value stops the application at startup (fail closed).
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Local Ollama, reachable only on the internal "backend" network.
    ollama_url: str = "http://ollama:11434"
    embed_model: str = "nomic-embed-text"
    # Must match vector(768) in db/init/02-schema.sql.
    embed_dim: int = 768
    # Task prefixes expected by nomic-embed-text (see ADR 0002).
    embed_doc_prefix: str = "search_document: "
    embed_query_prefix: str = "search_query: "

    chat_model: str = "llama3.2:3b"

    # /ask limits (OWASP LLM10: Unbounded Consumption).
    ask_max_question_chars: int = Field(default=500, gt=0)
    ask_top_k: int = Field(default=4, gt=0, le=10)
    # Cosine distance above which a chunk is unrelated to the question. A coarse filter:
    # measured on step 6 (English questions <= 0.379; off-topic and French questions >= 0.477).
    ask_max_distance: float = Field(default=0.43, gt=0, le=2)
    ask_max_answer_tokens: int = Field(default=300, gt=0)
    ask_max_concurrent: int = Field(default=1, gt=0)
    # Context window given to the model (prompt + answer). Smaller = faster and less memory.
    ask_context_tokens: int = Field(default=2048, ge=512)
    # CPU-only generation is slow: generous, but never infinite.
    ask_timeout_seconds: float = Field(default=300, gt=0)


class DatabaseSettings(BaseSettings):
    """Read from DB_* variables. Each service gets its own role: rag_reader or rag_ingest."""

    model_config = SettingsConfigDict(env_prefix="DB_", extra="ignore")

    host: str = "db"
    name: str
    user: str
    # SecretStr hides the value when printed or logged: it shows "**********".
    password: SecretStr


class IngestSettings(BaseSettings):
    """Read from INGEST_* variables. Used only by the ingestion service."""

    model_config = SettingsConfigDict(env_prefix="INGEST_", extra="ignore")

    docs_dir: Path = Path("/data/docs")
    chunk_size: int = Field(default=800, gt=100)
    chunk_overlap: int = Field(default=100, ge=0)
    max_file_bytes: int = Field(default=200_000, gt=0)

    @model_validator(mode="after")
    def overlap_smaller_than_size(self) -> "IngestSettings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("INGEST_CHUNK_OVERLAP must be smaller than INGEST_CHUNK_SIZE")
        return self


class AuthSettings(BaseSettings):
    """Read from API_KEY. Used only by the API service: the ingestion never receives it."""

    model_config = SettingsConfigDict(extra="ignore")

    api_key: SecretStr


@lru_cache
def get_settings() -> Settings:
    """Read and validate the shared settings once, then reuse them."""
    return Settings()


@lru_cache
def get_api_key() -> SecretStr:
    """Read the API key once. A short key can be guessed, so the API refuses to start."""
    key = AuthSettings().api_key
    # Checked here, not with a pydantic validator: its error message would print the rejected value.
    if len(key.get_secret_value()) < 32:
        raise RuntimeError("API_KEY must be at least 32 characters long")
    return key
