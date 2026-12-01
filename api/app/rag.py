"""Question time: retrieve the closest chunks, then generate the answer."""

from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.db import connect, to_vector
from app.embeddings import embed


@dataclass(frozen=True)
class Chunk:
    source: str
    title: str
    content: str
    distance: float


def retrieve(question: str) -> list[Chunk]:
    """Return the closest chunks, nearest first. The caller decides which ones are close enough."""
    settings = get_settings()
    # Same model as the ingestion, with the query prefix.
    vector = embed([question], settings.embed_query_prefix)[0]
    with connect() as conn:
        rows = conn.execute(
            # <=> is pgvector's cosine distance: 0 = same meaning, larger = further apart.
            "SELECT d.source, d.title, c.content, c.embedding <=> %s::vector AS distance"
            " FROM rag.chunks c JOIN rag.documents d ON d.id = c.document_id"
            " ORDER BY distance LIMIT %s",
            (to_vector(vector), settings.ask_top_k),
        ).fetchall()
    return [Chunk(*row) for row in rows]


def generate(messages: list[dict[str, str]]) -> str:
    """Ask the local chat model. The answer length is capped (OWASP LLM10)."""
    settings = get_settings()
    response = httpx.post(
        f"{settings.ollama_url}/api/chat",
        json={
            "model": settings.chat_model,
            "messages": messages,
            "stream": False,
            "options": {
                # Low temperature: stick to the documents rather than be creative.
                "temperature": 0.1,
                # Maximum number of tokens generated for the answer.
                "num_predict": settings.ask_max_answer_tokens,
                # Context window: our prompt (4 chunks + rules + question) fits in about 1,200 tokens.
                "num_ctx": settings.ask_context_tokens,
            },
        },
        timeout=settings.ask_timeout_seconds,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]
