import json
from datetime import date
from decimal import Decimal

import pytest

from matching_core.extraction import ExtractionError, InvoiceFields, parse_invoice

FIELDS = {
    "vendor": "  Northstar Logistics Inc. ",
    "amount": "19.995",
    "date": "2024-02-29",
    "po_number": " po-00071 ",
}


def test_schema_has_no_optional_keys_or_extras():
    schema = InvoiceFields.model_json_schema()
    assert set(schema["required"]) == set(FIELDS)
    assert schema["additionalProperties"] is False


def test_invoice_uses_matcher_normalization_without_float_conversion():
    invoice = parse_invoice("sample.pdf", json.dumps(FIELDS))
    assert invoice.invoice_id == "sample.pdf"
    assert invoice.vendor_raw == "Northstar Logistics Inc."
    assert invoice.vendor_normalized == "northstar logistics"
    assert invoice.amount == Decimal("20.00")
    assert invoice.po_number == "PO-00071"
    assert invoice.invoice_date == date(2024, 2, 29)


@pytest.mark.parametrize("key", FIELDS)
@pytest.mark.parametrize("value", [None, "  "])
def test_required_values_cannot_be_unknown(key, value):
    with pytest.raises(ExtractionError, match="EXTRACTION_INCOMPLETE"):
        parse_invoice("test", json.dumps({**FIELDS, key: value}))


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"amount": 9.99}, "EXTRACTION_INVALID"),
        ({"amount": "0.004"}, "INVALID_AMOUNT"),
        ({"amount": "-1.00"}, "INVALID_AMOUNT"),
        ({"amount": "12,50"}, "INVALID_AMOUNT"),
        ({"amount": "1e3"}, "INVALID_AMOUNT"),
        ({"amount": "NaN"}, "INVALID_AMOUNT"),
        ({"vendor": "LLC"}, "EXTRACTION_INVALID"),
        ({"po_number": "N/A"}, "EXTRACTION_INCOMPLETE"),
        ({"po_number": 71}, "EXTRACTION_INVALID"),
        ({"date": "2025-02-29"}, "INVALID_DATE"),
        ({"date": "20260101"}, "INVALID_DATE"),
        ({"approved": True}, "EXTRACTION_INVALID"),
    ],
)
def test_invalid_fields_do_not_produce_invoices(change, reason):
    with pytest.raises(ExtractionError, match=reason):
        parse_invoice("test", json.dumps({**FIELDS, **change}))


@pytest.mark.parametrize("payload, reason", [
    ("{}", "EXTRACTION_INCOMPLETE"),
    ("{broken", "EXTRACTION_INVALID"),
])
def test_malformed_or_missing_fields(payload, reason):
    with pytest.raises(ExtractionError, match=reason):
        parse_invoice("test", payload)
