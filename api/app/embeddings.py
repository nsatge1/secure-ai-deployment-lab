"""Turn texts into vectors with the local Ollama. No text is sent to an external service."""

import httpx

from app.config import get_settings


def embed(texts: list[str], prefix: str) -> list[list[float]]:
    """Return one vector per text. `prefix` is the model's task prefix (document or query)."""
    settings = get_settings()
    response = httpx.post(
        f"{settings.ollama_url}/api/embed",
        json={"model": settings.embed_model, "input": [prefix + text for text in texts]},
        # CPU-only inference is slow: allow time, but never wait forever.
        timeout=120.0,
    )
    response.raise_for_status()
    vectors = response.json()["embeddings"]

    # Do not trust a dependency's output blindly: check the number and the size of the vectors.
    if len(vectors) != len(texts) or any(len(v) != settings.embed_dim for v in vectors):
        raise ValueError("Unexpected embedding output from Ollama")
    return vectors
