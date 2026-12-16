"""Named deterministic matching rules with explicit reason codes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable

from matching_core.models import (
    DecisionStatus,
    Invoice,
    LedgerEntry,
    MatchConfig,
    MatchDecision,
    ReasonCode,
)

DuplicateKey = tuple[str, str, Decimal, date]


@dataclass
class EvaluationContext:
    """Per-invoice evaluation state passed sequentially through the rule pipeline."""

    invoice: Invoice
    config: MatchConfig
    seen_fingerprints: set[DuplicateKey]
    po_candidates: list[LedgerEntry]
    vendor_candidates: list[LedgerEntry]
    amount_candidates: list[LedgerEntry]
    date_candidates: list[LedgerEntry]


RuleFn = Callable[[EvaluationContext], MatchDecision | None]


@dataclass(frozen=True)
class NamedRule:
    """A named rule paired with its primary reason code and evaluator function."""

    name: str
    reason_code: ReasonCode
    evaluate: RuleFn


def make_fingerprint(invoice: Invoice) -> DuplicateKey:
    """Return the normalized (vendor, PO, amount, date) duplicate-detection tuple."""
    return (
        invoice.vendor_normalized,
        invoice.po_number,
        invoice.amount,
        invoice.invoice_date,
    )


def duplicate_guard_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Flag invoices matching a previously approved invoice."""
    fingerprint = make_fingerprint(ctx.invoice)
    if fingerprint in ctx.seen_fingerprints:
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.FLAGGED,
            reason_code=ReasonCode.DUPLICATE_INVOICE,
            rule_name="duplicate_guard",
            details="Duplicate vendor, PO number, amount, and invoice date detected",
        )
    return None


def missing_po_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Reject invoices that do not provide a PO number."""
    if not ctx.invoice.po_number:
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.REJECTED,
            reason_code=ReasonCode.MISSING_PO,
            rule_name="missing_po",
            details="Invoice is missing a PO number",
        )
    return None


def po_exists_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Reject invoices whose PO number does not exist in the ledger."""
    if not ctx.po_candidates:
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.REJECTED,
            reason_code=ReasonCode.PO_NOT_FOUND,
            rule_name="po_exists",
            details=f"PO {ctx.invoice.po_number!r} not found in ledger",
        )
    return None


def vendor_match_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Reject invoices where the normalized vendor does not match the ledger PO vendor."""
    matches = [
        entry
        for entry in ctx.po_candidates
        if entry.vendor_normalized == ctx.invoice.vendor_normalized
    ]
    if not matches:
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.REJECTED,
            reason_code=ReasonCode.VENDOR_MISMATCH,
            rule_name="vendor_match",
            details=f"Vendor {ctx.invoice.vendor_raw!r} does not match ledger PO vendor",
        )
    ctx.vendor_candidates = matches
    return None


def exact_amount_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Reject invoices whose cent-rounded Decimal amount differs from matching ledger entries."""
    matches = [
        entry for entry in ctx.vendor_candidates if entry.amount == ctx.invoice.amount
    ]
    if not matches:
        expected = ", ".join(str(e.amount) for e in ctx.vendor_candidates)
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.REJECTED,
            reason_code=ReasonCode.AMOUNT_MISMATCH,
            rule_name="exact_amount",
            details=f"Invoice amount {ctx.invoice.amount} != ledger amount ({expected})",
        )
    ctx.amount_candidates = matches
    return None


def date_tolerance_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Reject invoices whose date falls outside the configured tolerance window."""
    tolerance = ctx.config.date_tolerance_days
    matches = [
        entry
        for entry in ctx.amount_candidates
        if abs((ctx.invoice.invoice_date - entry.entry_date).days) <= tolerance
    ]
    if not matches:
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.REJECTED,
            reason_code=ReasonCode.DATE_OUT_OF_TOLERANCE,
            rule_name="date_tolerance",
            details=f"Invoice date {ctx.invoice.invoice_date} outside +/-{tolerance} day tolerance",
        )
    ctx.date_candidates = matches
    return None


def ambiguous_match_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Flag invoices when multiple distinct ledger entries satisfy all exact match criteria."""
    if len(ctx.date_candidates) > 1:
        ids = ", ".join(entry.ledger_id for entry in ctx.date_candidates)
        return MatchDecision(
            invoice_id=ctx.invoice.invoice_id,
            status=DecisionStatus.FLAGGED,
            reason_code=ReasonCode.AMBIGUOUS_MATCH,
            rule_name="ambiguous_match",
            details=f"Multiple ledger entries matched ({ids})",
        )
    return None


def exact_match_rule(ctx: EvaluationContext) -> MatchDecision | None:
    """Approve invoices that satisfy every prior rule with a unique ledger entry."""
    matched = ctx.date_candidates[0]
    return MatchDecision(
        invoice_id=ctx.invoice.invoice_id,
        status=DecisionStatus.APPROVED,
        reason_code=ReasonCode.EXACT_MATCH,
        rule_name="exact_match",
        matched_ledger_id=matched.ledger_id,
        details=f"Matched ledger entry {matched.ledger_id}",
    )


DEFAULT_RULES: tuple[NamedRule, ...] = (
    NamedRule("duplicate_guard", ReasonCode.DUPLICATE_INVOICE, duplicate_guard_rule),
    NamedRule("missing_po", ReasonCode.MISSING_PO, missing_po_rule),
    NamedRule("po_exists", ReasonCode.PO_NOT_FOUND, po_exists_rule),
    NamedRule("vendor_match", ReasonCode.VENDOR_MISMATCH, vendor_match_rule),
    NamedRule("exact_amount", ReasonCode.AMOUNT_MISMATCH, exact_amount_rule),
    NamedRule("date_tolerance", ReasonCode.DATE_OUT_OF_TOLERANCE, date_tolerance_rule),
    NamedRule("ambiguous_match", ReasonCode.AMBIGUOUS_MATCH, ambiguous_match_rule),
    NamedRule("exact_match", ReasonCode.EXACT_MATCH, exact_match_rule),
)