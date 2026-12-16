"""Dedicated unit tests for every named rule in the matching engine."""

from datetime import date
from decimal import Decimal
import pytest

from matching_core.engine import MatchingEngine
from matching_core.models import (
    DecisionStatus,
    Invoice,
    LedgerEntry,
    MatchConfig,
    ReasonCode,
)
from matching_core.normalization import normalize_po, normalize_vendor, parse_decimal_amount
from matching_core.rules import (
    DEFAULT_RULES,
    EvaluationContext,
    ambiguous_match_rule,
    date_tolerance_rule,
    duplicate_guard_rule,
    exact_amount_rule,
    exact_match_rule,
    make_fingerprint,
    missing_po_rule,
    po_exists_rule,
    vendor_match_rule,
)


def _ledger(
    ledger_id: str = "LED-1",
    vendor: str = "Acme Corp.",
    po: str = "PO-100",
    amount: str = "500.00",
    entry_date: date = date(2026, 11, 10),
) -> LedgerEntry:
    return LedgerEntry(
        ledger_id=ledger_id,
        vendor_raw=vendor,
        vendor_normalized=normalize_vendor(vendor),
        po_number=normalize_po(po),
        amount=parse_decimal_amount(amount),
        entry_date=entry_date,
    )


def _invoice(
    invoice_id: str = "INV-1",
    vendor: str = "Acme Inc",
    po: str = "PO-100",
    amount: str = "500.00",
    invoice_date: date = date(2026, 11, 10),
) -> Invoice:
    return Invoice(
        invoice_id=invoice_id,
        vendor_raw=vendor,
        vendor_normalized=normalize_vendor(vendor),
        po_number=normalize_po(po),
        amount=parse_decimal_amount(amount),
        invoice_date=invoice_date,
    )


def _ctx(
    invoice: Invoice,
    *,
    config: MatchConfig | None = None,
    seen: set | None = None,
    po_candidates: list[LedgerEntry] | None = None,
    vendor_candidates: list[LedgerEntry] | None = None,
    amount_candidates: list[LedgerEntry] | None = None,
    date_candidates: list[LedgerEntry] | None = None,
) -> EvaluationContext:
    return EvaluationContext(
        invoice=invoice,
        config=config or MatchConfig(date_tolerance_days=3),
        seen_fingerprints=seen if seen is not None else set(),
        po_candidates=po_candidates or [],
        vendor_candidates=vendor_candidates or [],
        amount_candidates=amount_candidates or [],
        date_candidates=date_candidates or [],
    )


def test_every_registered_rule_has_unique_name_and_reason_code():
    names = [r.name for r in DEFAULT_RULES]
    codes = [r.reason_code for r in DEFAULT_RULES]
    assert len(names) == len(set(names))
    assert len(codes) == len(set(codes))


def test_rule_duplicate_guard_flags_repeated_submission():
    seen = set()
    first = _invoice(invoice_id="INV-1", vendor="Acme Inc.")
    second = _invoice(invoice_id="INV-2", vendor="ACME CORPORATION")

    assert duplicate_guard_rule(_ctx(first, seen=seen)) is None
    assert not seen
    seen.add(make_fingerprint(first))
    decision = duplicate_guard_rule(_ctx(second, seen=seen))

    assert decision is not None
    assert decision.status == DecisionStatus.FLAGGED
    assert decision.reason_code == ReasonCode.DUPLICATE_INVOICE
    assert decision.rule_name == "duplicate_guard"


def test_rule_missing_po_rejects_blank_po():
    inv = _invoice(po="   ")
    decision = missing_po_rule(_ctx(inv))

    assert decision is not None
    assert decision.status == DecisionStatus.REJECTED
    assert decision.reason_code == ReasonCode.MISSING_PO
    assert decision.rule_name == "missing_po"


def test_rule_po_exists_rejects_unknown_po():
    inv = _invoice(po="PO-999")
    decision = po_exists_rule(_ctx(inv, po_candidates=[]))

    assert decision is not None
    assert decision.status == DecisionStatus.REJECTED
    assert decision.reason_code == ReasonCode.PO_NOT_FOUND
    assert decision.rule_name == "po_exists"


def test_rule_vendor_match_rejects_different_vendor():
    inv = _invoice(vendor="Other Vendor LLC")
    ctx = _ctx(inv, po_candidates=[_ledger(vendor="Acme Corp")])
    decision = vendor_match_rule(ctx)

    assert decision is not None
    assert decision.status == DecisionStatus.REJECTED
    assert decision.reason_code == ReasonCode.VENDOR_MISMATCH
    assert decision.rule_name == "vendor_match"


def test_rule_exact_amount_enforces_cent_level_equality():
    inv = _invoice(amount="500.01")
    ctx = _ctx(inv, vendor_candidates=[_ledger(amount="500.00")])
    decision = exact_amount_rule(ctx)

    assert decision is not None
    assert decision.status == DecisionStatus.REJECTED
    assert decision.reason_code == ReasonCode.AMOUNT_MISMATCH
    assert decision.rule_name == "exact_amount"


@pytest.mark.parametrize(
    "offset_days, should_pass",
    [
        (-3, True),
        (0, True),
        (3, True),
        (-4, False),
        (4, False),
    ],
)
def test_rule_date_tolerance_boundaries(offset_days, should_pass):
    base = date(2026, 11, 10)
    inv = _invoice(invoice_date=date.fromordinal(base.toordinal() + offset_days))
    ctx = _ctx(
        inv,
        config=MatchConfig(date_tolerance_days=3),
        amount_candidates=[_ledger(entry_date=base)],
    )
    decision = date_tolerance_rule(ctx)

    if should_pass:
        assert decision is None
        assert len(ctx.date_candidates) == 1
    else:
        assert decision is not None
        assert decision.status == DecisionStatus.REJECTED
        assert decision.reason_code == ReasonCode.DATE_OUT_OF_TOLERANCE
        assert decision.rule_name == "date_tolerance"


def test_rule_ambiguous_match_flags_multiple_candidates():
    inv = _invoice()
    ctx = _ctx(
        inv,
        date_candidates=[_ledger(ledger_id="LED-1"), _ledger(ledger_id="LED-2")],
    )
    decision = ambiguous_match_rule(ctx)

    assert decision is not None
    assert decision.status == DecisionStatus.FLAGGED
    assert decision.reason_code == ReasonCode.AMBIGUOUS_MATCH
    assert decision.rule_name == "ambiguous_match"


def test_rule_exact_match_approves_unique_candidate():
    inv = _invoice()
    ctx = _ctx(inv, date_candidates=[_ledger(ledger_id="LED-42")])
    decision = exact_match_rule(ctx)

    assert decision is not None
    assert decision.status == DecisionStatus.APPROVED
    assert decision.reason_code == ReasonCode.EXACT_MATCH
    assert decision.rule_name == "exact_match"
    assert decision.matched_ledger_id == "LED-42"


def test_engine_end_to_end_core_scenarios():
    ledger = [
        _ledger(ledger_id="LED-10", vendor="Northstar Logistics Inc.", po="PO-10", amount="250.00"),
    ]
    engine = MatchingEngine(ledger, config=MatchConfig(date_tolerance_days=2))

    approved = engine.evaluate_invoice(
        _invoice(invoice_id="INV-1", vendor="Northstar Logistics", po="PO-10", amount="249.995")
    )
    duplicate = engine.evaluate_invoice(
        _invoice(invoice_id="INV-2", vendor="Northstar Logistics, Corp.", po="PO-10", amount="250.00")
    )
    amount_bad = engine.evaluate_invoice(
        _invoice(invoice_id="INV-3", vendor="Northstar Logistics", po="PO-10", amount="250.01")
    )
    missing_po = engine.evaluate_invoice(
        _invoice(invoice_id="INV-4", vendor="Northstar Logistics", po="", amount="250.00")
    )

    assert approved.reason_code == ReasonCode.EXACT_MATCH
    assert approved.matched_ledger_id == "LED-10"
    assert duplicate.reason_code == ReasonCode.DUPLICATE_INVOICE
    assert amount_bad.reason_code == ReasonCode.AMOUNT_MISMATCH
    assert missing_po.reason_code == ReasonCode.MISSING_PO


def test_rejected_resubmission_keeps_its_reason():
    engine = MatchingEngine([_ledger()])

    for invoice_id in ("INV-1", "INV-2"):
        result = engine.evaluate_invoice(
            _invoice(invoice_id, amount="499.99")
        )
        assert result.status is DecisionStatus.REJECTED
        assert result.reason_code is ReasonCode.AMOUNT_MISMATCH

    corrected = engine.evaluate_invoice(_invoice("INV-1"))
    repeated = engine.evaluate_invoice(_invoice("INV-3"))

    assert corrected.status is DecisionStatus.APPROVED
    assert corrected.reason_code is ReasonCode.EXACT_MATCH
    assert repeated.status is DecisionStatus.FLAGGED
    assert repeated.reason_code is ReasonCode.DUPLICATE_INVOICE


def test_ambiguous_resubmission_stays_ambiguous():
    engine = MatchingEngine([
        _ledger("LED-1"),
        _ledger("LED-2"),
    ])

    for invoice_id in ("INV-1", "INV-2"):
        result = engine.evaluate_invoice(_invoice(invoice_id))

        assert result.status is DecisionStatus.FLAGGED
        assert result.reason_code is ReasonCode.AMBIGUOUS_MATCH
