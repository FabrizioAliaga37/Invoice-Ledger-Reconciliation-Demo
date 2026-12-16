"""Deterministic CSV loaders for ledger entries and invoices."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from matching_core.models import Invoice, LedgerEntry
from matching_core.normalization import (
    normalize_po,
    normalize_vendor,
    parse_decimal_amount,
    parse_iso_date,
)

REQUIRED_LEDGER_COLUMNS: frozenset[str] = frozenset(
    {"ledger_id", "vendor", "po_number", "amount", "entry_date"}
)
REQUIRED_INVOICE_COLUMNS: frozenset[str] = frozenset(
    {"invoice_id", "vendor", "po_number", "amount", "invoice_date"}
)


def _validate_headers(actual: list[str] | None, required: frozenset[str], source: str) -> None:
    if not actual:
        raise ValueError(f"{source} CSV is empty or missing header row")
    cleaned = {col.strip() for col in actual}
    missing = sorted(required - cleaned)
    if missing:
        raise ValueError(f"{source} CSV missing required columns: {', '.join(missing)}")


def _load_positive_amount(
    raw_amount: str, source: str, line_num: int,
) -> Decimal:
    """Require a positive monetary amount after rounding to cents."""
    amount = parse_decimal_amount(raw_amount)

    if amount <= 0:
        raise ValueError(
            f"{source} row {line_num}: amount must be greater than zero"
        )

    return amount


def load_ledger_csv(path: str | Path) -> list[LedgerEntry]:
    """Load and normalize ledger entries from a CSV file."""
    file_path = Path(path)
    entries: list[LedgerEntry] = []

    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _validate_headers(reader.fieldnames, REQUIRED_LEDGER_COLUMNS, "Ledger")

        for line_num, raw_row in enumerate(reader, start=2):
            row = {k.strip(): (v or "") for k, v in raw_row.items() if k is not None}
            ledger_id = row["ledger_id"].strip()
            if not ledger_id:
                raise ValueError(f"Ledger row {line_num}: ledger_id cannot be empty")

            vendor_raw = row["vendor"].strip()
            entries.append(
                LedgerEntry(
                    ledger_id=ledger_id,
                    vendor_raw=vendor_raw,
                    vendor_normalized=normalize_vendor(vendor_raw),
                    po_number=normalize_po(row["po_number"]),
                    amount=_load_positive_amount(
                        row["amount"], "Ledger", line_num
                    ),
                    entry_date=parse_iso_date(row["entry_date"]),
                )
            )

    return entries


def load_invoices_csv(path: str | Path) -> list[Invoice]:
    """Load and normalize incoming invoices from a CSV file."""
    file_path = Path(path)
    invoices: list[Invoice] = []

    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _validate_headers(reader.fieldnames, REQUIRED_INVOICE_COLUMNS, "Invoices")

        for line_num, raw_row in enumerate(reader, start=2):
            row = {k.strip(): (v or "") for k, v in raw_row.items() if k is not None}
            invoice_id = row["invoice_id"].strip()
            if not invoice_id:
                raise ValueError(f"Invoice row {line_num}: invoice_id cannot be empty")

            vendor_raw = row["vendor"].strip()
            invoices.append(
                Invoice(
                    invoice_id=invoice_id,
                    vendor_raw=vendor_raw,
                    vendor_normalized=normalize_vendor(vendor_raw),
                    po_number=normalize_po(row["po_number"]),
                    amount=_load_positive_amount(
                        row["amount"], "Invoice", line_num
                    ),
                    invoice_date=parse_iso_date(row["invoice_date"]),
                )
            )

    return invoices