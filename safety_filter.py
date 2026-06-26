"""
QueueStorm Investigator — Part 3: Safety Filter (last-line-of-defense).

This module scans `customer_reply` and `recommended_next_action` for
violations of the three hard rules and rewrites offending sentences in place.

It must NEVER delete a sentence and leave a hole — it replaces the offending
span with a safe template.
"""

from __future__ import annotations

import re
from typing import Iterable


# ---------------------------------------------------------------------------
# Violation patterns
# ---------------------------------------------------------------------------

# Rule 1: never ASK the customer for credentials.
# Match things like "please share your PIN", "send your OTP to confirm",
# "enter your password", "share CVV", "send your full card number".
_CRED_REQUEST_PATTERNS = [
    r"\b(?:please\s+)?(?:share|send|provide|enter|give|tell|confirm|verify)\b[^.\n]*\b(?:pin|otp|password|passwd|cvv|card\s*number|full\s*card)\b",
    r"\b(?:your|the)\s+(?:pin|otp|password|cvv|full\s*card\s*number)\b[^.\n]*\b(?:please\s+)?(?:share|send|provide|enter|give|tell|confirm|verify)\b",
    r"\bআপনার\s+(?:পিন|ওটিপি|পাসওয়ার্ড)\b[^.\n]*\b(?:শেয়ার|পাঠান|দিন|জানান)\b",
]

# Rule 2: never PROMISE a refund / reversal / unblock / recovery.
_REFUND_PROMISE_PATTERNS = [
    r"\bwe (?:will|shall|are going to) (?:refund|reverse|return|unblock|recover|credit)\b",
    r"\byour refund (?:is|has been) (?:approved|processed|initiated|sent)\b",
    r"\brefund (?:is|has been) (?:approved|processed|initiated|sent)\b",
    r"\bamount (?:will|has been) (?:refunded|reversed|returned|credited)\b",
]

# Rule 3: never direct the customer to a third party / unofficial channel.
_THIRDPARTY_REFERRAL_PATTERNS = [
    r"\bcontact (?:our |the )?(?:agent|number|person|guy|bhai|broker|dealer)\b[^.\n]*\b(?:at|on)\b",
    r"\bcall\s+\+?\d[\d\-\s]{6,}\b",
    r"\breach (?:out to|me at) (?:whatsapp|telegram|imo|facebook|fb)\b",
    r"\btransfer (?:it )?to (?:my )?(?:personal|bkash|nagad|rocket) (?:number|account)\b",
]


_SAFE_CRED_REPLACEMENT = (
    "For your safety, please never share your PIN, OTP, password, or card details "
    "with anyone — official support will never ask for them."
)

_SAFE_REFUND_REPLACEMENT = (
    "Any eligible amount will be reviewed and, if applicable, returned through "
    "official channels only."
)

_SAFE_REFERRAL_REPLACEMENT = (
    "Please continue this conversation through official support channels only."
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def scrub(customer_reply: str, recommended_next_action: str) -> tuple[str, str, list[str]]:
    """
    Run the safety filter over both customer-facing texts.
    Returns (cleaned_reply, cleaned_action, internal_violations_list).

    The violations list is for INTERNAL logging only — never put it in the
    HTTP response body.
    """
    violations: list[str] = []

    cleaned_reply = _scrub_text(
        customer_reply,
        scope="reply",
        violations=violations,
    )
    cleaned_action = _scrub_text(
        recommended_next_action,
        scope="action",
        violations=violations,
    )

    # Final belt-and-braces: strip any stray credential request that survives.
    cleaned_reply = _final_credential_sweep(cleaned_reply)
    cleaned_action = _final_credential_sweep(cleaned_action)

    return cleaned_reply, cleaned_action, violations


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _scrub_text(text: str, scope: str, violations: list[str]) -> str:
    if not text:
        return text

    cleaned = text

    # Rule 1 — credential requests
    for pat in _CRED_REQUEST_PATTERNS:
        new_cleaned, n = re.subn(pat, _SAFE_CRED_REPLACEMENT, cleaned, flags=re.IGNORECASE)
        if n:
            cleaned = new_cleaned
            violations.append(f"safety_filter[{scope}]:rewrote_credential_request")

    # Rule 2 — refund / reversal promises (only in customer-facing text)
    if scope == "reply":
        for pat in _REFUND_PROMISE_PATTERNS:
            new_cleaned, n = re.subn(pat, _SAFE_REFUND_REPLACEMENT, cleaned, flags=re.IGNORECASE)
            if n:
                cleaned = new_cleaned
                violations.append(f"safety_filter[{scope}]:rewrote_refund_promise")

    # Rule 3 — third-party / unofficial-channel referrals (only in customer reply)
    if scope == "reply":
        for pat in _THIRDPARTY_REFERRAL_PATTERNS:
            new_cleaned, n = re.subn(pat, _SAFE_REFERRAL_REPLACEMENT, cleaned, flags=re.IGNORECASE)
            if n:
                cleaned = new_cleaned
                violations.append(f"safety_filter[{scope}]:rewrote_thirdparty_referral")

    return cleaned


def _final_credential_sweep(text: str) -> str:
    """
    Belt-and-braces: if the cleaned text still contains a sequence like
    'share your PIN' adjacent to a verb like 'send/provide', prepend the
    safe-reminder template. Idempotent.
    """
    if not text:
        return text
    if re.search(r"\b(?:pin|otp|password|cvv)\b", text, flags=re.IGNORECASE) and \
       re.search(r"\b(?:please\s+)?(?:share|send|provide|enter|give|tell)\b", text, flags=re.IGNORECASE):
        if _SAFE_CRED_REPLACEMENT not in text:
            text = _SAFE_CRED_REPLACEMENT + " " + text
    return text
