import csv
import json
import sys
from unittest.mock import Mock

import pytest
from fpdf import FPDF

from matching_core import cli
from matching_core.engine import MatchingEngine
from matching_core.openai_extraction import OpenAIExtractor
from matching_core.pipeline import run_batch


@pytest.fixture
def batch(tmp_path):
    folder = tmp_path / "pdfs"
    folder.mkdir()
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(
        "ledger_id,vendor,po_number,amount,entry_date\n"
        "L-1,Acme,PO-001,42.50,2026-12-01\n", encoding="utf-8",
    )
    return folder, ledger, tmp_path / "out"


def make_pdf(path):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.text(15, 20, "Acme Inc. | PO-001 | 2026-12-01 | Total: 42.50")
    pdf.output(str(path))


def completion(**changes):
    data = dict(vendor="Acme Inc.", amount="42.50", po_number="PO-001", date="2026-12-01")
    result = Mock(status="completed", output=[], output_text=json.dumps({**data, **changes}))
    result.usage = Mock(input_tokens=100, output_tokens=40, total_tokens=140,
                        input_tokens_details=None)
    return result


def make_client(*outputs):
    client = Mock()
    client.with_options.return_value = client
    client.responses.input_tokens.count.return_value.input_tokens = 100
    client.responses.create.side_effect = outputs
    return client


def rows(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_full_cli_batch(monkeypatch, batch):
    folder, ledger, output = batch
    for name in ("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.PDF"):
        make_pdf(folder / name)
    (folder / "6.pdf").write_bytes(b"broken")
    client = make_client(
        completion(), completion(), completion(po_number=None),
        completion(amount="99.00"), completion(date="2026-12-05"),
    )
    manager = Mock()
    manager.__enter__ = Mock(return_value=client)
    manager.__exit__ = Mock(return_value=False)
    monkeypatch.setattr("openai.OpenAI", Mock(return_value=manager))
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(sys, "argv", [
        "cli", "run", "--pdf-dir", str(folder), "--ledger", str(ledger),
        "--out", str(output), "--token-budget", "2000",
    ])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert [(r["filename"], r["reason_code"]) for r in rows(output / "exceptions.csv")] == [
        ("2.pdf", "DUPLICATE_INVOICE"), ("3.pdf", "EXTRACTION_INCOMPLETE"),
        ("4.pdf", "AMOUNT_MISMATCH"), ("5.PDF", "DATE_OUT_OF_TOLERANCE"),
        ("6.pdf", "PDF_READ_ERROR"),
    ]
    costs = rows(output / "costs.csv")
    assert len(costs) == 6
    assert sum(int(row["total_tokens"]) for row in costs) == 700
    assert costs[2]["estimated_usd"] == "0.00003"
    assert client.responses.create.call_count == 5


def test_incomplete_fields_never_reach_matcher(batch, monkeypatch):
    folder, _, output = batch
    make_pdf(folder / "bad.pdf")
    evaluate = Mock(side_effect=AssertionError("invalid invoice reached matcher"))
    monkeypatch.setattr(MatchingEngine, "evaluate_invoice", evaluate)
    run_batch(*batch, OpenAIExtractor(make_client(completion(vendor=None)), 500))
    evaluate.assert_not_called()
    assert rows(output / "exceptions.csv")[0]["status"] == "FLAGGED"


def test_stop_accounts_for_every_file_and_keeps_reports(batch):
    folder, _, output = batch
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        make_pdf(folder / name)
    client = make_client(completion())
    run = OpenAIExtractor(client, 140)
    assert run_batch(*batch, run) == 2
    assert client.responses.input_tokens.count.call_count == 1
    assert client.responses.create.call_count == 1
    assert [r["reason_code"] for r in rows(output / "exceptions.csv")] == [
        "BUDGET_EXHAUSTED", "BUDGET_EXHAUSTED",
    ]
    assert [r["total_tokens"] for r in rows(output / "costs.csv")] == ["140", "0", "0"]
    with pytest.raises(FileExistsError):
        run_batch(*batch, run)


def test_missing_usage_is_not_reported_as_free(batch):
    folder, _, output = batch
    make_pdf(folder / "a.pdf")
    result = completion()
    result.usage = None
    assert run_batch(*batch, OpenAIExtractor(make_client(result), 140)) == 2
    row = rows(output / "costs.csv")[0]
    assert row["reason_code"] == "USAGE_UNKNOWN"
    assert row["estimated_usd"] == ""


def test_empty_directory_does_not_create_reports(batch):
    with pytest.raises(ValueError, match="No PDF"):
        run_batch(*batch, OpenAIExtractor(make_client(), 500))
    assert not batch[2].exists()
