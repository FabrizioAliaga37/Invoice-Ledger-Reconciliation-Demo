"""Validate structured extraction results before creating matcher inputs."""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, ValidationError

from matching_core.models import Invoice
from matching_core.normalization import normalize_po, normalize_vendor, parse_decimal_amount


class ExtractionError(ValueError):
    """Safe reason code for a document that must not enter the matcher."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class InvoiceFields(BaseModel):
    """Every key is required. Unknown values must be explicit nulls."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    vendor: str | None
    amount: str | None
    date: str | None
    po_number: str | None


def parse_invoice(invoice_id: str, payload: str) -> Invoice:
    """Accept only complete, unambiguous fields in the extraction wire format."""
    try:
        fields = InvoiceFields.model_validate_json(payload)
    except ValidationError as exc:
        missing = all(error["type"] == "missing" for error in exc.errors())
        code = "EXTRACTION_INCOMPLETE" if missing else "EXTRACTION_INVALID"
        raise ExtractionError(code) from exc

    vendor, amount = fields.vendor, fields.amount
    issued, po = fields.date, fields.po_number
    if not vendor or not amount or not issued or not po:
        raise ExtractionError("EXTRACTION_INCOMPLETE")

    for value in (vendor, po):
        if value.casefold() in {"n/a", "none", "null", "unknown", "not provided"}:
            raise ExtractionError("EXTRACTION_INCOMPLETE")
        if not value.isprintable():
            raise ExtractionError("EXTRACTION_INVALID")

    normalized = normalize_vendor(vendor)
    if not normalized or not any(char.isalnum() for char in po):
        raise ExtractionError("EXTRACTION_INVALID")

    # Reject ambiguous separators and scientific notation before normalization.
    if not re.fullmatch(r"[0-9]{1,24}(?:\.[0-9]+)?", amount):
        raise ExtractionError("INVALID_AMOUNT")
    total = parse_decimal_amount(amount)
    if total <= 0:
        raise ExtractionError("INVALID_AMOUNT")

    try:
        invoice_date = date.fromisoformat(issued)
    except ValueError as exc:
        raise ExtractionError("INVALID_DATE") from exc
    if invoice_date.isoformat() != issued:
        raise ExtractionError("INVALID_DATE")

    return Invoice(
        invoice_id=invoice_id,
        vendor_raw=vendor,
        vendor_normalized=normalized,
        po_number=normalize_po(po),
        amount=total,
        invoice_date=invoice_date,
    )
