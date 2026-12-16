"""Core domain models, decision records, and reason codes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum


class ReasonCode(str, Enum):
    """Deterministic reason codes for every invoice matching outcome."""

    EXACT_MATCH = "EXACT_MATCH"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    MISSING_PO = "MISSING_PO"
    PO_NOT_FOUND = "PO_NOT_FOUND"
    VENDOR_MISMATCH = "VENDOR_MISMATCH"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
    DATE_OUT_OF_TOLERANCE = "DATE_OUT_OF_TOLERANCE"
    AMBIGUOUS_MATCH = "AMBIGUOUS_MATCH"


class DecisionStatus(str, Enum):
    """High-level outcome status for a processed invoice."""

    APPROVED = "APPROVED"
    FLAGGED = "FLAGGED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class MatchConfig:
    """Configuration parameters for deterministic matching."""

    date_tolerance_days: int = 3

    def __post_init__(self) -> None:
        if self.date_tolerance_days < 0:
            raise ValueError("date_tolerance_days must be non-negative")


@dataclass(frozen=True)
class LedgerEntry:
    """Normalized ledger record."""

    ledger_id: str
    vendor_raw: str
    vendor_normalized: str
    po_number: str
    amount: Decimal
    entry_date: date


@dataclass(frozen=True)
class Invoice:
    """Normalized incoming invoice record."""

    invoice_id: str
    vendor_raw: str
    vendor_normalized: str
    po_number: str
    amount: Decimal
    invoice_date: date


@dataclass(frozen=True)
class MatchDecision:
    """Auditable outcome produced by the rule engine for a single invoice."""

    invoice_id: str
    status: DecisionStatus
    reason_code: ReasonCode
    rule_name: str
    matched_ledger_id: str | None = None
    details: str = ""