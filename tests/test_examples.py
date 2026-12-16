"""Verify the bundled digital PDFs against the example ledger without a live API."""

import json
from pathlib import Path
from unittest.mock import Mock

from matching_core.openai_extraction import OpenAIExtractor
from matching_core.pipeline import run_batch


def test_bundled_invoice_batch(tmp_path):
    examples = Path(__file__).resolve().parents[1] / "examples"

    def extract(**request):
        text = " ".join(request["input"].split())
        assert "INVOICE TOTAL (USD)" in text
        data = {
            "vendor": text.split("ISSUED BY ")[1].split(" BILL TO")[0],
            "date": text.split("INVOICE DATE ")[1].split()[0],
            "amount": text.split("INVOICE TOTAL (USD) ")[1].split()[0].replace(",", ""),
            "po_number": next((word for word in text.split() if word.startswith("PO-")), None),
        }
        return Mock(
            status="completed", output=[], output_text=json.dumps(data),
            usage=Mock(input_tokens=100, output_tokens=40, total_tokens=140,
                       input_tokens_details=None),
        )

    client = Mock()
    client.with_options.return_value = client
    client.responses.input_tokens.count.return_value.input_tokens = 100
    client.responses.create.side_effect = extract
    result = run_batch(
        examples / "invoices", examples / "ledger.csv", tmp_path,
        OpenAIExtractor(client, 5000),
    )
    assert result == 0
    assert client.responses.create.call_count == 5
    assert (tmp_path / "exceptions.csv").read_text(encoding="utf-8").splitlines() == [
        "filename,status,reason_code",
        "02.pdf,FLAGGED,DUPLICATE_INVOICE",
        "03.pdf,REJECTED,AMOUNT_MISMATCH",
        "04.pdf,FLAGGED,EXTRACTION_INCOMPLETE",
        "05.pdf,REJECTED,DATE_OUT_OF_TOLERANCE",
    ]
