"""Acceptance tests for the 60-invoice synthetic demo batch."""

from pathlib import Path

import pytest

from matching_core.cli import run_demo
from matching_core.engine import MatchingEngine
from matching_core.models import MatchConfig, ReasonCode
from matching_core.synthetic import load_synthetic_models


def test_synthetic_batch_meets_50_invoice_minimum_and_all_expectations(tmp_path: Path):
    ledger_entries, invoices, expected = load_synthetic_models(tmp_path)
    assert len(invoices) >= 50

    engine = MatchingEngine(ledger_entries, config=MatchConfig(date_tolerance_days=3))
    decisions = engine.evaluate_batch(invoices)

    assert len(decisions) == len(invoices)
    for decision in decisions:
        assert decision.reason_code == expected[decision.invoice_id]

    observed_codes = {d.reason_code for d in decisions}
    assert ReasonCode.EXACT_MATCH in observed_codes
    assert ReasonCode.AMOUNT_MISMATCH in observed_codes
    assert ReasonCode.DUPLICATE_INVOICE in observed_codes
    assert ReasonCode.MISSING_PO in observed_codes
    assert ReasonCode.PO_NOT_FOUND in observed_codes
    assert ReasonCode.DATE_OUT_OF_TOLERANCE in observed_codes
    assert ReasonCode.AMBIGUOUS_MATCH in observed_codes


def test_cli_demo_exits_cleanly_and_prints_decisions(capsys):
    exit_code = run_demo(tolerance_days=3)
    captured = capsys.readouterr().out

    assert exit_code == 0
    assert "INV-001" in captured
    assert "INV-060" in captured
    assert "EXACT_MATCH" in captured
    assert "DUPLICATE_INVOICE" in captured
    assert "AMOUNT_MISMATCH" in captured
    assert "MISSING_PO" in captured


@pytest.mark.parametrize(
    "days, approved",
    [(0, 7), (2, 31), (4, 42), (5, 43), (10, 44)],
)
def test_demo_custom_date_windows(days, approved, capsys):
    assert run_demo(tolerance_days=days) == 0
    output = capsys.readouterr().out
    rows = [
        line.split()
        for line in output.splitlines()
        if line.startswith("INV-")
    ]

    assert len(rows) == 60
    assert sum(row[1] == "APPROVED" for row in rows) == approved
    assert "Verified all 60" in output
