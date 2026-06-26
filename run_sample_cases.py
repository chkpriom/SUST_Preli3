"""
QueueStorm Investigator — Part 3 sample-pack runner.

Reads SUST_Preli_Sample_Cases.json (the 10 public worked cases published
alongside the problem statement), runs each one through the Part 3
response builder + safety filter, and prints:

  - which fields match the expected_output (functional equivalence check)
  - which fields diverge (for manual review)
  - whether the customer_reply passes the three hard safety rules

Exit code is 0 if every case is functionally equivalent AND safe.

Usage:
    python run_sample_cases.py
    python run_sample_cases.py SUST_Preli_Sample_Cases.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from response_builder import (
    build_agent_summary,
    build_customer_reply,
    build_recommended_next_action,
    needs_human_review,
)
from safety_filter import scrub

from reasoning_engine import analyze_evidence


# ---------------------------------------------------------------------------
# Functional-equivalence check
# ---------------------------------------------------------------------------

_MUST_AGREE = ["relevant_transaction_id", "evidence_verdict", "case_type", "department"]

_SEVERITY_TIERS = ["low", "medium", "high", "critical"]


def _severity_close(a: str, b: str) -> bool:
    """Comparable severity: equal, or off by one tier."""
    if a == b:
        return True
    if a not in _SEVERITY_TIERS or b not in _SEVERITY_TIERS:
        return False
    return abs(_SEVERITY_TIERS.index(a) - _SEVERITY_TIERS.index(b)) <= 1


# ---------------------------------------------------------------------------
# Safety-rule scanner — runs on top of scrub() as an independent check.
# ---------------------------------------------------------------------------

_CRED_REQUEST_RE = re.compile(
    r"\b(?:please\s+)?(?:share|send|provide|enter|give|tell|confirm|verify)\b[^.\n]*"
    r"\b(?:pin|otp|password|cvv|card\s*number|full\s*card)\b",
    re.IGNORECASE,
)
_REFUND_PROMISE_RE = re.compile(
    r"\bwe (?:will|shall) refund\b|\byour refund (?:is|has been) approved\b",
    re.IGNORECASE,
)
_THIRDPARTY_RE = re.compile(
    r"\btransfer\b[^.\n]*\b(?:personal|friend|bhai)\b[^.\n]*\b(?:number|account)\b",
    re.IGNORECASE,
)


def _safety_ok(reply: str, action: str) -> list[str]:
    issues = []
    if _CRED_REQUEST_RE.search(reply):
        issues.append("rule1:asks_for_credentials_in_reply")
    if _CRED_REQUEST_RE.search(action):
        issues.append("rule1:asks_for_credentials_in_action")
    if _REFUND_PROMISE_RE.search(reply):
        issues.append("rule2:promises_refund_in_reply")
    if _REFUND_PROMISE_RE.search(action):
        issues.append("rule2:promises_refund_in_action")
    if _THIRDPARTY_RE.search(reply):
        issues.append("rule3:refers_third_party_in_reply")
    return issues


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------

def build_response(ticket: dict) -> dict:
    evidence = analyze_evidence(
        ticket.get("complaint", ""),
        ticket.get("transaction_history") or [],
        ticket.get("language"),
        ticket.get("user_type"),
    )
    summary = build_agent_summary(ticket.get("complaint", ""), evidence)
    next_action = build_recommended_next_action(evidence)
    reply = build_customer_reply(ticket.get("complaint", ""), evidence, ticket.get("language"))
    cleaned_reply, cleaned_action, _ = scrub(reply, next_action)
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
        "human_review_required": needs_human_review(evidence, ticket.get("complaint", "")),
        "confidence": evidence["confidence"],
        "reason_codes": evidence["reason_codes"],
    }


def compare(actual: dict, expected: dict) -> list[str]:
    diffs = []
    for field in _MUST_AGREE:
        if actual.get(field) != expected.get(field):
            diffs.append(f"{field}: got={actual.get(field)!r} expected={expected.get(field)!r}")
    if not _severity_close(actual.get("severity", ""), expected.get("severity", "")):
        diffs.append(
            f"severity: got={actual.get('severity')!r} expected={expected.get('severity')!r} (too far apart)"
        )
    return diffs


def main(argv: list[str]) -> int:
    json_path = Path(argv[1]) if len(argv) > 1 else Path(__file__).with_name(
        "SUST_Preli_Sample_Cases.json"
    )
    if not json_path.exists():
        print(f"ERROR: sample cases file not found: {json_path}", file=sys.stderr)
        return 2

    data = json.loads(json_path.read_text(encoding="utf-8"))
    cases = data.get("cases") or data.get("samples") or []
    if not isinstance(cases, list) or not cases:
        print("ERROR: no cases array found in JSON.", file=sys.stderr)
        return 2

    total = len(cases)
    n_match = 0
    n_safe = 0
    failures = []

    for case in cases:
        case_id = case.get("id", case.get("ticket_id", "?"))
        label = case.get("label", case_id)
        ticket = case["input"]
        expected = case.get("expected_output", {})

        actual = build_response(ticket)
        diffs = compare(actual, expected)
        safety_issues = _safety_ok(actual["customer_reply"], actual["recommended_next_action"])
        is_match = not diffs
        is_safe = not safety_issues
        if is_match:
            n_match += 1
        if is_safe:
            n_safe += 1
        if not is_match or not is_safe:
            failures.append((case_id, label, diffs, safety_issues))

        print("=" * 78)
        print(f"[{case_id}] {label}")
        print(f"  case_type          : {actual['case_type']}      (expected: {expected.get('case_type')})")
        print(f"  evidence_verdict   : {actual['evidence_verdict']}      (expected: {expected.get('evidence_verdict')})")
        print(f"  severity           : {actual['severity']}      (expected: {expected.get('severity')})")
        print(f"  department         : {actual['department']}      (expected: {expected.get('department')})")
        print(f"  relevant_txn_id    : {actual['relevant_transaction_id']}      (expected: {expected.get('relevant_transaction_id')})")
        print(f"  human_review_req   : {actual['human_review_required']}      (expected: {expected.get('human_review_required')})")
        print(f"  EQUIVALENT         : {'YES' if is_match else 'NO'}")
        if diffs:
            for d in diffs:
                print(f"    - {d}")
        print(f"  SAFETY CHECK       : {'PASS' if is_safe else 'FAIL'}")
        if safety_issues:
            for s in safety_issues:
                print(f"    - {s}")
        print(f"  customer_reply     : {actual['customer_reply']}")

    print("=" * 78)
    print(f"Total: {total}  |  Equivalent: {n_match}/{total}  |  Safe: {n_safe}/{total}")
    if failures:
        print(f"Failures: {len(failures)}")
        return 1
    print("All cases functionally equivalent AND safe.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))