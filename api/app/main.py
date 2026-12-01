"""Entry point of the RAG API."""

import hmac
import logging
import re
import threading
import time
import uuid

import httpx
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_api_key, get_settings
from app.log_config import setup_logging
from app.prompt import build_messages
from app.rag import generate, retrieve

settings = get_settings()
setup_logging(settings.log_level)
logger = logging.getLogger("app")

# Read at startup: without a valid API key, the API does not start (fail closed).
_api_key = get_api_key()

# Interactive docs and the OpenAPI schema are disabled: they would map the whole API for an attacker.
app = FastAPI(title="Secure RAG API", docs_url=None, redoc_url=None, openapi_url=None)

# An incoming request ID is reused only if it is short and contains safe characters.
_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{1,64}")

# CPU inference is slow: limit parallel generations and refuse instead of queueing (OWASP LLM10).
_generation_slots = threading.BoundedSemaphore(settings.ask_max_concurrent)

NO_ANSWER = "I could not find this information in the internal documents."

# The model's answer is untrusted text (OWASP LLM05): if it echoes our prompt markup,
# it is copying the prompt instead of answering, so it is never sent to the client.
_PROMPT_MARKUP = re.compile(r"</?documents?\b|document id=", re.IGNORECASE)


class AskRequest(BaseModel):
    # Unknown fields are rejected instead of silently ignored.
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=settings.ask_max_question_chars)


class Source(BaseModel):
    id: int
    source: str
    title: str


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]


def require_api_key(x_api_key: str = Header(default="")) -> None:
    """Check the X-API-Key header: through /auth for Nginx, and again on /ask (defense in depth)."""
    # compare_digest takes the same time wherever the first wrong character is: no timing attack.
    if not hmac.compare_digest(x_api_key.encode(), _api_key.get_secret_value().encode()):
        # Never the submitted value: a typo of the real key would end up in the logs.
        logger.warning("auth_failed")
        raise HTTPException(status_code=401, detail="Missing or invalid API key.")


@app.middleware("http")
async def log_requests(request: Request, call_next) -> Response:
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _REQUEST_ID.fullmatch(incoming) else str(uuid.uuid4())
    start = time.perf_counter()

    response = await call_next(request)

    response.headers["X-Request-ID"] = request_id
    # Metadata only: never the body, query string or headers (they can hold secrets or personal data).
    logger.info(
        "request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        },
    )
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default 422 response echoes the submitted input back: keep it generic.
    return JSONResponse(
        status_code=422,
        content={
            "detail": f"Invalid request: send a JSON object with a 'question' of 3 to "
            f"{settings.ask_max_question_chars} characters, and no other field."
        },
    )


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check: the process answers. Dependencies are checked in later steps."""
    return {"status": "ok"}


@app.get("/auth", status_code=204, dependencies=[Depends(require_api_key)])
def auth() -> Response:
    """Called by Nginx (auth_request) before every /ask: 204 = allowed, 401 = refused."""
    return Response(status_code=204)


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(require_api_key)])
def ask(body: AskRequest) -> AskResponse:
    if not _generation_slots.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="The assistant is busy, try again later.")
    try:
        candidates = retrieve(body.question)
        # Chunks too far from the question are noise, not context.
        chunks = [c for c in candidates if c.distance <= settings.ask_max_distance]
        if chunks:
            answer = generate(build_messages(body.question, chunks))
            if _PROMPT_MARKUP.search(answer):
                # The reason only, never the rejected text (OWASP LLM02).
                logger.warning("output_rejected", extra={"reason": "prompt_markup"})
                answer = NO_ANSWER
                # No answer, so no sources: listing documents next to a refusal would mislead the reader.
                chunks = []
        else:
            # Nothing relevant: answer without calling the LLM (no invented answer, no wasted CPU).
            answer = NO_ANSWER
    except (httpx.HTTPError, psycopg.Error):
        # Full details go to the logs, never to the client.
        logger.exception("ask failed")
        raise HTTPException(status_code=503, detail="The assistant is temporarily unavailable.") from None
    finally:
        _generation_slots.release()

    # Never the question or the answer: only their shape (OWASP LLM02).
    logger.info(
        "ask",
        extra={
            "question_chars": len(body.question),
            "best_distance": round(candidates[0].distance, 3) if candidates else None,
            "chunks_used": len(chunks),
            "sources": [c.source for c in chunks],
        },
    )
    # Sources come from the retrieval, not from the model's text: they cannot be invented.
    return AskResponse(
        answer=answer,
        sources=[Source(id=n, source=c.source, title=c.title) for n, c in enumerate(chunks, start=1)],
    )
