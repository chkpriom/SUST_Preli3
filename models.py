"""Pydantic models for QueueStorm Investigator.

All enum-like fields use `Literal[...]` so Pydantic performs strict validation:
only the exact listed values are accepted (lowercase, underscores, no variants).
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Input enums (request)
# ---------------------------------------------------------------------------

Language = Literal["en", "bn", "mixed"]
Channel = Literal[
    "in_app_chat",
    "call_center",
    "email",
    "merchant_portal",
    "field_agent",
]
UserType = Literal["customer", "merchant", "agent", "unknown"]

TxType = Literal[
    "transfer",
    "payment",
    "cash_in",
    "cash_out",
    "settlement",
    "refund",
]
TxStatus = Literal["completed", "failed", "pending", "reversed"]

# ---------------------------------------------------------------------------
# Output enums (response)
# ---------------------------------------------------------------------------

EvidenceVerdict = Literal["consistent", "inconsistent", "insufficient_data"]
CaseType = Literal[
    "wrong_transfer",
    "payment_failed",
    "refund_request",
    "duplicate_payment",
    "merchant_settlement_delay",
    "agent_cash_in_issue",
    "phishing_or_social_engineering",
    "other",
]
Severity = Literal["low", "medium", "high", "critical"]
Department = Literal[
    "customer_support",
    "dispute_resolution",
    "payments_ops",
    "merchant_operations",
    "agent_operations",
    "fraud_risk",
]


class TransactionEntry(BaseModel):
    """One transaction in the customer's history."""

    model_config = ConfigDict(extra="ignore")

    transaction_id: str = Field(min_length=1)
    timestamp: str  # ISO 8601; format validation is left to downstream analysis
    type: TxType
    amount: float
    counterparty: str = Field(min_length=1)
    status: TxStatus


class TicketRequest(BaseModel):
    """Inbound support ticket payload."""

    model_config = ConfigDict(extra="ignore")

    ticket_id: str = Field(min_length=1)
    complaint: str = Field(min_length=1)
    language: Optional[Language] = None
    channel: Optional[Channel] = None
    user_type: Optional[UserType] = None
    campaign_context: Optional[str] = None
    transaction_history: Optional[List[TransactionEntry]] = []
    metadata: Optional[Dict[str, Any]] = None


class TicketResponse(BaseModel):
    """Outbound analysis payload."""

    model_config = ConfigDict(extra="ignore")

    ticket_id: str
    relevant_transaction_id: Optional[str] = None
    evidence_verdict: EvidenceVerdict
    case_type: CaseType
    severity: Severity
    department: Department
    agent_summary: str
    recommended_next_action: str
    customer_reply: str
    human_review_required: bool
    confidence: Optional[float] = None
    reason_codes: Optional[List[str]] = []
