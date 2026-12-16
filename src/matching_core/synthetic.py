"""Deterministic synthetic ledger and invoice dataset generator."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from matching_core.loaders import load_invoices_csv, load_ledger_csv
from matching_core.models import Invoice, LedgerEntry, ReasonCode


@dataclass(frozen=True)
class SyntheticScenario:
    """A single synthetic invoice paired with its expected deterministic outcome."""

    invoice_id: str
    vendor: str
    po_number: str
    amount: str
    invoice_date: str
    expected_reason: ReasonCode


def build_synthetic_dataset(
    *, tolerance_days: int = 3,
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, ReasonCode]]:
    """Build 53 ledger entries and 60 controlled synthetic invoices with known outcomes."""
    def expected_for_offset(days: int) -> ReasonCode:
        if -tolerance_days <= days <= tolerance_days:
            return ReasonCode.EXACT_MATCH
        return ReasonCode.DATE_OUT_OF_TOLERANCE

    base_date = date(2026, 11, 1)
    vendors = [
        ("Northstar Logistics Inc.", "Northstar Logistics"),
        ("Apex Industrial Corp", "Apex Industrial, Corp."),
        ("BlueRidge Components Corporation", "BLUERIDGE COMPONENTS"),
        ("Summit Precision LLC", "Summit Precision"),
        ("Harborline Supply Co.", "Harborline Supply"),
    ]

    ledger_rows: list[dict[str, str]] = []
    invoice_rows: list[dict[str, str]] = []
    expected: dict[str, ReasonCode] = {}

    # 1. Create 50 base ledger entries (PO-1001 .. PO-1050)
    for idx in range(1, 51):
        ledger_vendor, _ = vendors[(idx - 1) % len(vendors)]
        po_num = f"PO-{1000 + idx}"
        amount_val = (Decimal("125.00") + Decimal(idx) * Decimal("17.35")).quantize(Decimal("0.01"))
        entry_dt = base_date + timedelta(days=(idx % 14))
        ledger_rows.append(
            {
                "ledger_id": f"LED-{idx:03d}",
                "vendor": ledger_vendor,
                "po_number": po_num,
                "amount": f"{amount_val:.2f}",
                "entry_date": entry_dt.isoformat(),
            }
        )

    # 2. First 40 invoices: Date offsets within the default tolerance window
    for idx in range(1, 41):
        _, inv_vendor = vendors[(idx - 1) % len(vendors)]
        ledger_entry = ledger_rows[idx - 1]
        day_offset = (idx % 7) - 3  # -3 to +3 days (all within default +/-3 day tolerance)
        inv_dt = date.fromisoformat(ledger_entry["entry_date"]) + timedelta(days=day_offset)
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": inv_vendor,
                "po_number": ledger_entry["po_number"],
                "amount": ledger_entry["amount"],
                "invoice_date": inv_dt.isoformat(),
            }
        )
        expected[inv_id] = expected_for_offset(day_offset)

    # 3. Invoices 41..45: Controlled amount mismatches (off by 1 cent to several dollars)
    for offset, idx in enumerate(range(41, 46), start=1):
        ledger_entry = ledger_rows[idx - 1]
        mismatched_amt = Decimal(ledger_entry["amount"]) + Decimal("0.01") * Decimal(offset)
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": ledger_entry["vendor"],
                "po_number": ledger_entry["po_number"],
                "amount": f"{mismatched_amt:.2f}",
                "invoice_date": ledger_entry["entry_date"],
            }
        )
        expected[inv_id] = ReasonCode.AMOUNT_MISMATCH

    # 4. Invoices 46..48: Controlled date offsets (+4, -5, +10 days)
    for extra_days, idx in zip((4, -5, 10), range(46, 49)):
        ledger_entry = ledger_rows[idx - 1]
        out_dt = date.fromisoformat(ledger_entry["entry_date"]) + timedelta(days=extra_days)
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": ledger_entry["vendor"],
                "po_number": ledger_entry["po_number"],
                "amount": ledger_entry["amount"],
                "invoice_date": out_dt.isoformat(),
            }
        )
        expected[inv_id] = expected_for_offset(extra_days)

    # 5. Invoices 49..52: Controlled missing PO numbers (distinct amounts avoid duplicate collision)
    for offset, idx in enumerate(range(49, 53), start=1):
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": "Northstar Logistics Inc.",
                "po_number": "",
                "amount": f"{250 + offset}.00",
                "invoice_date": base_date.isoformat(),
            }
        )
        expected[inv_id] = ReasonCode.MISSING_PO

    # 6. Invoices 53..55: Controlled unknown PO numbers
    for idx in range(53, 56):
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": "Apex Industrial Corp",
                "po_number": f"PO-99{idx}",
                "amount": "410.00",
                "invoice_date": base_date.isoformat(),
            }
        )
        expected[inv_id] = ReasonCode.PO_NOT_FOUND

    # 7. Invoices 56..58: Controlled duplicate submissions of earlier invoices (INV-001..INV-003)
    for dup_source_idx, idx in enumerate(range(56, 59)):
        original = invoice_rows[dup_source_idx]
        inv_id = f"INV-{idx:03d}"
        invoice_rows.append(
            {
                "invoice_id": inv_id,
                "vendor": original["vendor"],
                "po_number": original["po_number"],
                "amount": original["amount"],
                "invoice_date": original["invoice_date"],
            }
        )
        original_reason = expected[original["invoice_id"]]
        expected[inv_id] = (
            ReasonCode.DUPLICATE_INVOICE
            if original_reason is ReasonCode.EXACT_MATCH
            else original_reason
        )

    # 8. Invoice 59: Cent-rounding boundary match (ledger 999.99, invoice 999.985 -> rounds HALF_UP to 999.99)
    ledger_rows.append(
        {
            "ledger_id": "LED-051",
            "vendor": "Summit Precision LLC",
            "po_number": "PO-1051",
            "amount": "999.99",
            "entry_date": base_date.isoformat(),
        }
    )
    invoice_rows.append(
        {
            "invoice_id": "INV-059",
            "vendor": "Summit Precision",
            "po_number": "PO-1051",
            "amount": "999.985",
            "invoice_date": base_date.isoformat(),
        }
    )
    expected["INV-059"] = ReasonCode.EXACT_MATCH

    # 9. Invoice 60: Ambiguous match (two identical ledger entries for PO-1052)
    for sub in ("A", "B"):
        ledger_rows.append(
            {
                "ledger_id": f"LED-052{sub}",
                "vendor": "Harborline Supply Co.",
                "po_number": "PO-1052",
                "amount": "750.00",
                "entry_date": base_date.isoformat(),
            }
        )
    invoice_rows.append(
        {
            "invoice_id": "INV-060",
            "vendor": "Harborline Supply",
            "po_number": "PO-1052",
            "amount": "750.00",
            "invoice_date": base_date.isoformat(),
        }
    )
    expected["INV-060"] = ReasonCode.AMBIGUOUS_MATCH

    return ledger_rows, invoice_rows, expected


def write_synthetic_csvs(
    output_dir: str | Path, *, tolerance_days: int = 3,
) -> tuple[Path, Path, dict[str, ReasonCode]]:
    """Write synthetic ledger.csv and invoices.csv to disk and return their paths + expected map."""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)

    ledger_rows, invoice_rows, expected = build_synthetic_dataset(tolerance_days=tolerance_days)
    ledger_path = target / "ledger.csv"
    invoices_path = target / "invoices.csv"

    with ledger_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["ledger_id", "vendor", "po_number", "amount", "entry_date"]
        )
        writer.writeheader()
        writer.writerows(ledger_rows)

    with invoices_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["invoice_id", "vendor", "po_number", "amount", "invoice_date"]
        )
        writer.writeheader()
        writer.writerows(invoice_rows)

    return ledger_path, invoices_path, expected


def load_synthetic_models(
    output_dir: str | Path, *, tolerance_days: int = 3,
) -> tuple[list[LedgerEntry], list[Invoice], dict[str, ReasonCode]]:
    """Generate synthetic CSVs and load them through the production CSV loaders."""
    ledger_path, invoices_path, expected = write_synthetic_csvs(
        output_dir, tolerance_days=tolerance_days
    )
    return load_ledger_csv(ledger_path), load_invoices_csv(invoices_path), expected