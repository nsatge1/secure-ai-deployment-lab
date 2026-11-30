"""One-shot ingestion: read the documents, chunk them, embed them, store them.

Run with `make ingest`. It connects with the rag_ingest role: the API itself never writes.
"""

import hashlib
import logging
import sys
from pathlib import Path

import psycopg

from app.chunking import chunk_text
from app.config import IngestSettings, get_settings
from app.db import connect
from app.embeddings import embed
from app.log_config import setup_logging

logger = logging.getLogger("ingest")

# Plain text only: no PDF or Office parser, whose bugs could be exploited by a malicious file.
ALLOWED_SUFFIXES = {".md", ".txt"}


def find_documents(folder: Path, max_bytes: int) -> list[Path]:
    """Return the files that are safe to ingest. The others are logged and skipped."""
    files = []
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_file():
            # A symbolic link could point outside the folder, e.g. to a secret file.
            reason = "not a regular file"
        elif path.suffix.lower() not in ALLOWED_SUFFIXES:
            reason = "file type not allowed"
        elif path.stat().st_size > max_bytes:
            reason = "file too large"
        else:
            files.append(path)
            continue
        logger.warning("skipped", extra={"source": path.name, "reason": reason})
    return files


def title_of(text: str, fallback: str) -> str:
    """The first Markdown level-1 heading, or the file name."""
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def to_vector(values: list[float]) -> str:
    """pgvector text format: [0.1,0.2,...]."""
    return "[" + ",".join(str(v) for v in values) + "]"


def ingest_file(conn: psycopg.Connection, path: Path, settings: IngestSettings) -> None:
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    source = path.name

    row = conn.execute("SELECT sha256 FROM rag.documents WHERE source = %s", (source,)).fetchone()
    if row and row[0] == sha256:
        logger.info("unchanged", extra={"source": source})
        return

    # Strict decoding: a file that is not valid UTF-8 raises an error and is skipped.
    text = raw.decode("utf-8")
    chunks = chunk_text(text, settings.chunk_size, settings.chunk_overlap)
    if not chunks:
        logger.warning("skipped", extra={"source": source, "reason": "empty file"})
        return

    # Slow call made BEFORE the transaction, to keep the transaction short.
    vectors = embed(chunks, get_settings().embed_doc_prefix)

    # All or nothing: a failure leaves the previous version of the document intact.
    with conn.transaction():
        conn.execute("DELETE FROM rag.documents WHERE source = %s", (source,))
        document_id = conn.execute(
            "INSERT INTO rag.documents (source, title, sha256) VALUES (%s, %s, %s) RETURNING id",
            (source, title_of(text, path.stem), sha256),
        ).fetchone()[0]
        for position, (content, vector) in enumerate(zip(chunks, vectors)):
            # Query parameters (%s): the driver sends values separately from the SQL (no injection).
            conn.execute(
                "INSERT INTO rag.chunks (document_id, position, content, embedding)"
                " VALUES (%s, %s, %s, %s::vector)",
                (document_id, position, content, to_vector(vector)),
            )

    logger.info(
        "ingested",
        extra={
            "source": source,
            "sha256": sha256,
            "chunks": len(chunks),
            "action": "updated" if row else "added",
        },
    )


def main() -> int:
    setup_logging(get_settings().log_level)
    settings = IngestSettings()

    files = find_documents(settings.docs_dir, settings.max_file_bytes)
    if not files:
        # Safety net: an empty or badly mounted folder must not wipe the knowledge base.
        logger.error("no documents found, nothing changed", extra={"folder": str(settings.docs_dir)})
        return 1

    with connect() as conn:
        for path in files:
            try:
                ingest_file(conn, path, settings)
            except UnicodeDecodeError:
                logger.warning("skipped", extra={"source": path.name, "reason": "not valid UTF-8"})

        # A document removed from the folder is removed from the base: no stale answers.
        removed = conn.execute(
            "DELETE FROM rag.documents WHERE source <> ALL(%s) RETURNING source",
            ([path.name for path in files],),
        ).fetchall()
        for (source,) in removed:
            logger.info("removed", extra={"source": source})

    return 0


if __name__ == "__main__":
    sys.exit(main())
