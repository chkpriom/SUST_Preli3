"""QueueStorm Investigator — FastAPI backend skeleton.

Run (development):
    uvicorn main:app --host 0.0.0.0 --port $PORT

Run (Docker fallback):
    See Dockerfile.

Endpoints:
    GET  /health           → liveness probe
    GET  /                 → friendly root (manual checks)
    POST /analyze-ticket   → analyze a support ticket

Design notes:
- Enum fields use `Literal[...]` (see models.py) so only exact listed values
  are accepted — strict validation, no normalization/aliases.
- Missing required field (ticket_id / complaint) → HTTP 400.
- Empty complaint / bad enum / other semantic errors → HTTP 422.
- Malformed JSON body → HTTP 400.
- Any unexpected internal error → HTTP 500 with a generic message.
  Never leak stack traces, keys, or internal values in responses or logs.
- Logging is restricted to ticket_id + elapsed_ms.
- CORS is permissive (cross-origin judge harness).
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from models import TicketRequest, TicketResponse
from reasoning_engine import analyze_evidence
from response_builder import (
    build_agent_summary,
    build_customer_reply,
    build_recommended_next_action,
    needs_human_review,
)
from safety_filter import scrub

# Load .env if present; no-op otherwise.
load_dotenv()

# ---------------------------------------------------------------------------
# Logging — ticket_id + timing only. No request/response bodies.
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("queuestorm")

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="QueueStorm Investigator")

# Permissive CORS so the judge harness can call cross-origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> Dict[str, str]:
    """Liveness probe. Must respond within 60s of process start.

    Intentionally does no I/O, no model loading, and no heavy imports.
    """
    return {"status": "ok"}


@app.get("/")
def root() -> Dict[str, str]:
    """Friendly root for manual sanity checks. Not part of the judge harness."""
    return {
        "message": (
            "QueueStorm Investigator backend. "
            "Try GET /health or POST /analyze-ticket."
        )
    }


# ---------------------------------------------------------------------------
# Core analysis — single integration point.
# ---------------------------------------------------------------------------


def analyze_ticket(request: TicketRequest) -> TicketResponse:
    """Analyze a ticket and return a structured response.

    This is the SINGLE integration point that wires together:
      * Part 2: reasoning_engine.analyze_evidence() — evidence analysis
      * Part 3: response_builder — text generation + human-review logic
      * Part 3: safety_filter.scrub() — last-line-of-defense scanner

    Free of routing/validation concerns (those are handled by FastAPI).
    Robust to missing/empty transaction_history.
    """
    history = request.transaction_history or []
    history_dicts = [t.model_dump() for t in history]

    # Step 1: Run the reasoning engine (Part 2)
    evidence = analyze_evidence(
        complaint=request.complaint,
        transaction_history=history_dicts,
        language=request.language,
        user_type=request.user_type,
    )

    # Step 2: Generate text responses (Part 3)
    agent_summary = build_agent_summary(request.complaint, evidence)
    next_action = build_recommended_next_action(evidence)
    customer_reply = build_customer_reply(
        request.complaint, evidence, request.language
    )

    # Step 3: Safety filter — last line of defense
    cleaned_reply, cleaned_action, _violations = scrub(
        customer_reply, next_action
    )

    # Step 4: Human review decision
    human_review = needs_human_review(evidence, request.complaint)

    return TicketResponse(
        ticket_id=request.ticket_id,
        relevant_transaction_id=evidence.get("relevant_transaction_id"),
        evidence_verdict=evidence.get("evidence_verdict", "insufficient_data"),
        case_type=evidence.get("case_type", "other"),
        severity=evidence.get("severity", "low"),
        department=evidence.get("department", "customer_support"),
        agent_summary=agent_summary,
        recommended_next_action=cleaned_action,
        customer_reply=cleaned_reply,
        human_review_required=human_review,
        confidence=evidence.get("confidence"),
        reason_codes=evidence.get("reason_codes", []),
    )


# ---------------------------------------------------------------------------
# Validation error mapping
# ---------------------------------------------------------------------------
# FastAPI's default handler returns 422 for everything. We split:
#   * malformed JSON             → 400
#   * missing required field     → 400
#   * semantic (empty / bad enum)→ 422


def _format_loc(loc: Any) -> str:
    """Render a Pydantic error location as a short dotted path."""
    parts = [str(p) for p in (loc or [])]
    # Drop the leading "body" segment for readability.
    if parts and parts[0] == "body":
        parts = parts[1:]
    return ".".join(parts) if parts else "body"


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = exc.errors() or []

    # 1. Malformed JSON body.
    for e in errors:
        if e.get("type") == "json_invalid":
            return JSONResponse(
                status_code=400,
                content={"error": "malformed JSON body"},
            )

    # 2. Missing required field(s) — ticket_id / complaint.
    for e in errors:
        if e.get("type") == "missing":
            field = _format_loc(e.get("loc"))
            return JSONResponse(
                status_code=400,
                content={"error": f"missing required field: {field}"},
            )

    # 3. Well-formed but semantically invalid (empty strings, bad enums, …).
    if errors:
        first = errors[0]
        path = _format_loc(first.get("loc"))
        msg = first.get("msg") or "invalid value"
        return JSONResponse(
            status_code=422,
            content={"error": f"{path}: {msg}"},
        )

    return JSONResponse(status_code=422, content={"error": "invalid request"})


# ---------------------------------------------------------------------------
# /analyze-ticket endpoint
# ---------------------------------------------------------------------------


@app.post("/analyze-ticket")
def analyze_ticket_endpoint(request: TicketRequest):
    """Run `analyze_ticket` and return its result.

    Wraps the core call in try/except. Any unexpected internal error returns
    HTTP 500 with a generic, non-sensitive message. Logs only ticket_id + ms.
    """
    start = time.perf_counter()
    ticket_id = request.ticket_id

    try:
        result = analyze_ticket(request)
    except Exception:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        # No traceback, no internal values — just a generic error log line.
        logger.error(
            "ticket_id=%s internal_error elapsed_ms=%.2f",
            ticket_id,
            elapsed_ms,
        )
        return JSONResponse(
            status_code=500,
            content={"error": "internal server error"},
        )

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    logger.info(
        "ticket_id=%s elapsed_ms=%.2f",
        ticket_id,
        elapsed_ms,
    )
    return result


# ---------------------------------------------------------------------------
# Local entrypoint (convenience only — production uses uvicorn directly)
# ---------------------------------------------------------------------------

if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port)
