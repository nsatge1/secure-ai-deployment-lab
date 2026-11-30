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


@lru_cache
def get_settings() -> Settings:
    """Read and validate the shared settings once, then reuse them."""
    return Settings()
