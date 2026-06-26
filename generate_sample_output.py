"""
QueueStorm Investigator — Part 3: Sample output generator.

Runs a handful of representative complaints through Parts 2 + 3 logic
and writes the resulting TicketResponse-shaped JSON to `sample_output.json`.

This script is a required deliverable per the Problem Statement, Section 11.
Run with:
    python generate_sample_output.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from response_builder import (
    build_agent_summary,
    build_customer_reply,
    build_recommended_next_action,
    needs_human_review,
)
from safety_filter import scrub
from reasoning_engine import analyze_evidence


# ---------------------------------------------------------------------------
# Sample case (drawn from the kind of cases in the public sample pack)
# ---------------------------------------------------------------------------

SAMPLE_CASE = {
    "ticket_id": "TKT-001",
    "complaint": "I sent 5000 taka to a wrong number around 2pm today. Please help me get it back.",
    "language": "en",
    "channel": "in_app_chat",
    "user_type": "customer",
    "campaign_context": "boishakh_bonanza_day_1",
    "transaction_history": [
        {
            "transaction_id": "TXN-9101",
            "timestamp": "2026-04-14T14:08:22Z",
            "type": "transfer",
            "amount": 5000,
            "counterparty": "+8801719876543",
            "status": "completed",
        }
    ],
}


def build_response(ticket: dict) -> dict:
    evidence = analyze_evidence(
        ticket["complaint"],
        ticket.get("transaction_history") or [],
        ticket.get("language"),
        ticket.get("user_type"),
    )

    summary = build_agent_summary(ticket["complaint"], evidence)
    next_action = build_recommended_next_action(evidence)
    reply = build_customer_reply(ticket["complaint"], evidence, ticket.get("language"))
    cleaned_reply, cleaned_action, _violations = scrub(reply, next_action)

    return {
        "ticket_id": ticket["ticket_id"],
        "relevant_transaction_id": evidence["relevant_transaction_id"],
        "evidence_verdict": evidence["evidence_verdict"],
        "case_type": evidence["case_type"],
        "severity": evidence["severity"],
        "department": evidence["department"],
        "agent_summary": summary,
        "recommended_next_action": cleaned_action,
        "customer_reply": cleaned_reply,
        "human_review_required": needs_human_review(evidence, ticket["complaint"]),
        "confidence": evidence["confidence"],
        "reason_codes": evidence["reason_codes"],
    }


def main() -> None:
    out_path = Path(__file__).with_name("sample_output.json")
    response = build_response(SAMPLE_CASE)
    out_path.write_text(json.dumps(response, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {out_path}")
    print(json.dumps(response, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()