"""Database connection. The role used depends on the DB_* variables of each service."""

import psycopg

from app.config import DatabaseSettings


def connect() -> psycopg.Connection:
    settings = DatabaseSettings()
    return psycopg.connect(
        host=settings.host,
        dbname=settings.name,
        user=settings.user,
        password=settings.password.get_secret_value(),
        connect_timeout=5,
        # Each statement is committed on its own, except inside an explicit
        # `with conn.transaction():` block, which is all-or-nothing.
        autocommit=True,
    )


def to_vector(values: list[float]) -> str:
    """pgvector text format: [0.1,0.2,...]."""
    return "[" + ",".join(str(v) for v in values) + "]"
