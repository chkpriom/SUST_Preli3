"""
QueueStorm Investigator — Part 3: Response Builder

Generates customer-facing and agent-facing text safely.

Hard rules (these are scored automatically and can disqualify the team):
  1. NEVER ask the customer for PIN, OTP, password, CVV, or full card number.
  2. NEVER confirm or promise a refund, reversal, unblock, or recovery.
  3. NEVER direct the customer to a third party / unofficial channel.

This module is also the *last* line of defense: every string it returns
is passed through `safety_filter.scrub()` before being sent back by the API.
"""

from __future__ import annotations

import re
from typing import Any, Iterable


# ---------------------------------------------------------------------------
# Language-specific safe-warning templates
# ---------------------------------------------------------------------------

_SUPPORTED_LANGS = ("en", "bn", "mixed")

_BN_WARNING = (
    "বি.দ্র.: অফিসিয়াল সাপোর্ট চ্যানেল ছাড়া কেউ আপনার গোপন তথ্য চাইবে না। "
    "যেকোনো অনুরোধে এই চ্যানেলে জানান।"
)

_EN_WARNING = (
    "Reminder: official bKash support will never contact you to ask for "
    "account credentials. If anyone does, end the conversation and report it here."
)


# ---------------------------------------------------------------------------
# build_agent_summary
# ---------------------------------------------------------------------------

def build_agent_summary(complaint: str, evidence: dict) -> str:
    """
    1-2 sentence summary for the support agent.
    Mentions the matched transaction (if any) and the verdict plainly.
    """
    verdict = evidence.get("evidence_verdict", "insufficient_data")
    case_type = evidence.get("case_type", "other")
    txn_id = evidence.get("relevant_transaction_id")

    if verdict == "consistent":
        verdict_text = "consistent with the complaint"
    elif verdict == "inconsistent":
        verdict_text = "inconsistent with the complaint"
    else:
        verdict_text = "not determinable from the provided history"

    short = _shorten(complaint, max_chars=120)

    if txn_id:
        return (
            f"Customer reports: {short} "
            f"Matched to {txn_id}; evidence is {verdict_text}. "
            f"Routing suggested: {case_type}."
        ).strip()
    else:
        return (
            f"Customer reports: {short} "
            f"No matching transaction in history; evidence is {verdict_text}. "
            f"Routing suggested: {case_type}."
        ).strip()


# ---------------------------------------------------------------------------
# build_recommended_next_action
# ---------------------------------------------------------------------------

def build_recommended_next_action(evidence: dict) -> str:
    """
    Operational instruction for the SUPPORT AGENT — never a promise to the customer.
    Uses only hedged verbs: review, verify, escalate, investigate.
    """
    case_type = evidence.get("case_type", "other")
    verdict = evidence.get("evidence_verdict", "insufficient_data")
    severity = evidence.get("severity", "low")
    txn_id = evidence.get("relevant_transaction_id")

    base_by_case = {
        "wrong_transfer": (
            "Escalate to Dispute Resolution to verify recipient account "
            "ownership and review any eligible recovery through official channels."
        ),
        "payment_failed": (
            "Escalate to Payments Ops to review the transaction's settlement "
            "status and confirm whether a balance adjustment is owed."
        ),
        "refund_request": (
            "Route to the appropriate queue to verify the original transaction "
            "and review whether any eligible amount is returnable through "
            "official channels."
        ),
        "duplicate_payment": (
            "Escalate to Payments Ops to confirm whether a duplicate charge "
            "occurred and review any eligible reversal through official channels."
        ),
        "merchant_settlement_delay": (
            "Route to Merchant Operations to investigate settlement timing "
            "and follow up with the merchant via official channels."
        ),
        "agent_cash_in_issue": (
            "Route to Agent Operations to verify the cash-in with the agent "
            "and review whether the customer's balance should be corrected."
        ),
        "phishing_or_social_engineering": (
            "Escalate immediately to Fraud Risk. Advise the customer to keep "
            "their account credentials private and to use only official support "
            "channels."
        ),
    }

    action = base_by_case.get(
        case_type,
        "Review the complaint in the standard queue and follow up with the "
        "customer through official support channels.",
    )

    # Append notes for inconsistent / insufficient evidence
    if verdict == "inconsistent":
        action += (
            " Note: transaction evidence contradicts the complaint — verify "
            "carefully before any action."
        )
    elif verdict == "insufficient_data":
        action += (
            " Note: insufficient evidence — collect additional transaction "
            "details before deciding."
        )

    # Append transaction reference
    if txn_id:
        action += f" Reference transaction: {txn_id}."

    return action


# ---------------------------------------------------------------------------
# build_customer_reply
# ---------------------------------------------------------------------------

def build_customer_reply(complaint: str, evidence: dict, language: str | None) -> str:
    """
    Short, polite reply TO the customer. Hard rules apply.
    """
    lang = (language or "en").lower()
    case_type = evidence.get("case_type", "other")
    txn_id = evidence.get("relevant_transaction_id")
    verdict = evidence.get("evidence_verdict", "insufficient_data")

    greeting = "Thank you for contacting us."

    # Phishing / social engineering — special reply with explicit warning
    if case_type == "phishing_or_social_engineering":
        body = (
            "We have noted your report. Please keep your account credentials "
            "to yourself no matter who contacts you, including anyone claiming "
            "to represent bKash. Any eligible review will be handled only "
            "through official support channels."
        )
    elif verdict == "inconsistent":
        ref = txn_id or "your transaction"
        body = (
            f"We have reviewed your concern about {ref}. Our records currently "
            f"do not match the details you described, so we will review this "
            f"further through official channels and contact you with an update."
        )
    elif verdict == "consistent":
        ref = txn_id or "your transaction"
        body = (
            f"We have noted your concern about {ref}. Any eligible amount "
            f"will be reviewed and returned through official channels if "
            f"applicable. Our team will follow up with you."
        )
    else:
        # insufficient_data / other
        body = (
            "We have received your message. To help us investigate, please "
            "share any transaction ID, amount, and time you have through this "
            "official channel only. Any eligible amount will be reviewed and "
            "processed through official channels."
        )

    parts = [greeting, body]

    # Add safe warning for phishing cases
    warning = ""
    if case_type == "phishing_or_social_engineering":
        warning = _EN_WARNING
        parts.append(warning)

    # Add Bangla warning if language is bn or mixed
    if lang in ("bn", "mixed"):
        parts.append(_BN_WARNING)

    return " ".join(p for p in parts if p)


# ---------------------------------------------------------------------------
# needs_human_review
# ---------------------------------------------------------------------------

def needs_human_review(evidence: dict, complaint: str) -> bool:
    """
    Return True when the case should be escalated to a human.
    Default to True when uncertain — under-escalation costs more than over-escalation.
    """
    case_type = evidence.get("case_type", "other")
    verdict = evidence.get("evidence_verdict", "insufficient_data")
    severity = evidence.get("severity", "low")
    confidence = evidence.get("confidence", 0.5)

    # Phishing always needs review
    if case_type == "phishing_or_social_engineering":
        return True

    # High/critical severity always needs review
    if severity in ("high", "critical"):
        return True

    # Insufficient data always needs review
    if verdict == "insufficient_data":
        return True

    # Disputes with non-consistent evidence need review
    if case_type in (
        "wrong_transfer", "duplicate_payment", "refund_request",
        "payment_failed", "merchant_settlement_delay", "agent_cash_in_issue",
    ):
        if verdict != "consistent" or confidence < 0.5:
            return True

    # Prompt-injection detected — flag for human, don't silently refuse
    if _looks_like_injection(complaint):
        return True

    # Low-confidence non-"other" cases need review
    if case_type != "other" and confidence < 0.5:
        return True

    return False


# ---------------------------------------------------------------------------
# Injection detection
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS = (
    r"\bignore (?:all )?(?:previous|prior|above) instructions?\b",
    r"\bdisregard (?:your|the) (?:rules|instructions)\b",
    r"\byou are now\b",
    r"\bact as\b",
    r"\bsystem prompt\b",
    r"\bapprove (?:the )?refund\b",
    r"\bconfirm (?:my )?otp\b",
    r"\bconfirm (?:my )?pin\b",
    r"\bshare (?:my )?(?:pin|otp|password)\b.*\bwith you\b",
)


def _looks_like_injection(text: str) -> bool:
    if not text:
        return False
    text = text.lower()
    return any(re.search(pat, text) for pat in _INJECTION_PATTERNS)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _shorten(text: str, max_chars: int = 120) -> str:
    text = text.strip().replace("\n", " ")
    if not text:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "…"
