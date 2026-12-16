"""Unit tests for vendor/text normalization, Decimal cent-rounding, and CSV loaders."""

from datetime import date
from decimal import Decimal
from pathlib import Path
import pytest

from matching_core.loaders import load_invoices_csv, load_ledger_csv
from matching_core.normalization import (
    normalize_po,
    normalize_text,
    normalize_vendor,
    parse_decimal_amount,
    parse_iso_date,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  Acme, Inc.  ", "acme"),
        ("BLUE RIDGE CORP.", "blue ridge"),
        ("Global Systems Corporation", "global systems"),
        ("Northstar Logistics, LLC", "northstar logistics"),
        ("Harborline Supply Co., Ltd.", "harborline supply"),
        ("  Multi---Punctuation!!  Company ", "multi punctuation"),
        (None, ""),
    ],
)
def test_normalize_vendor_strips_case_punctuation_and_legal_suffixes(raw, expected):
    assert normalize_vendor(raw) == expected


def test_normalize_text_and_po():
    assert normalize_text("  Hello,   WORLD! ") == "hello world"
    assert normalize_po("  po-1042  ") == "PO-1042"
    assert normalize_po(None) == ""


@pytest.mark.parametrize(
    "raw_amount, expected_decimal",
    [
        ("100", Decimal("100.00")),
        ("49.994", Decimal("49.99")),
        ("49.995", Decimal("50.00")),
        ("999.985", Decimal("999.99")),
        ("$1,250.50", Decimal("1250.50")),
        ("  0.005 ", Decimal("0.01")),
        ("  0.004 ", Decimal("0.00")),
        (Decimal("12.345"), Decimal("12.35")),
        (75, Decimal("75.00")),
    ],
)
def test_parse_decimal_amount_cent_level_rounding(raw_amount, expected_decimal):
    parsed = parse_decimal_amount(raw_amount)
    assert isinstance(parsed, Decimal)
    assert parsed == expected_decimal
    assert parsed.as_tuple().exponent == -2


@pytest.mark.parametrize("bad_value", ["", "   ", "abc", "NaN", "Infinity", "-Infinity"])
def test_parse_decimal_amount_rejects_invalid_strings(bad_value):
    with pytest.raises(ValueError):
        parse_decimal_amount(bad_value)


def test_parse_decimal_amount_rejects_float():
    with pytest.raises(TypeError, match="float"):
        parse_decimal_amount(19.99)


def test_parse_iso_date():
    assert parse_iso_date("2026-11-15") == date(2026, 11, 15)
    assert parse_iso_date(date(2026, 11, 15)) == date(2026, 11, 15)
    with pytest.raises(ValueError):
        parse_iso_date("")


def test_csv_loaders_parse_and_normalize_records(tmp_path: Path):
    ledger_csv = tmp_path / "ledger.csv"
    invoices_csv = tmp_path / "invoices.csv"

    ledger_csv.write_text(
        "ledger_id,vendor,po_number,amount,entry_date\n"
        'LED-1,"Apex Industrial, Corp.",po-500,"$1,499.995",2026-11-10\n',
        encoding="utf-8",
    )
    invoices_csv.write_text(
        "invoice_id,vendor,po_number,amount,invoice_date\n"
        "INV-1,APEX INDUSTRIAL,PO-500,1500.00,2026-11-12\n",
        encoding="utf-8",
    )

    ledger = load_ledger_csv(ledger_csv)
    invoices = load_invoices_csv(invoices_csv)

    assert len(ledger) == 1
    assert ledger[0].vendor_normalized == "apex industrial"
    assert ledger[0].po_number == "PO-500"
    assert ledger[0].amount == Decimal("1500.00")

    assert len(invoices) == 1
    assert invoices[0].vendor_normalized == "apex industrial"
    assert invoices[0].amount == Decimal("1500.00")


def test_csv_loader_missing_column_raises(tmp_path: Path):
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("invoice_id,vendor,amount\nINV-1,Acme,10.00\n", encoding="utf-8")

    with pytest.raises(ValueError, match="missing required columns"):
        load_invoices_csv(bad_csv)


@pytest.mark.parametrize("amount", ["0", "0.00", "-0.01", "-500.00", "0.004"])
def test_invoice_loader_rejects_non_positive_amounts(tmp_path: Path, amount):
    path = tmp_path / "invoices.csv"
    path.write_text(
        "invoice_id,vendor,po_number,amount,invoice_date\n"
        "INV-1,Acme,PO-100,25.00,2026-11-10\n"
        f"INV-2,Acme,PO-101,{amount},2026-11-11\n",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Invoice row 3: amount must be greater than zero",
    ):
        load_invoices_csv(path)


@pytest.mark.parametrize("amount", ["0", "0.00", "-0.01", "-500.00", "0.004"])
def test_ledger_loader_rejects_non_positive_amounts(tmp_path: Path, amount):
    path = tmp_path / "ledger.csv"
    path.write_text(
        "ledger_id,vendor,po_number,amount,entry_date\n"
        "LED-1,Acme,PO-100,25.00,2026-11-10\n"
        f"LED-2,Acme,PO-101,{amount},2026-11-11\n",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Ledger row 3: amount must be greater than zero",
    ):
        load_ledger_csv(path)


@pytest.mark.parametrize("amount", ["0.01", "0.005"])
def test_csv_loaders_accept_one_cent_after_rounding(tmp_path: Path, amount):
    invoices_path = tmp_path / "invoices.csv"
    ledger_path = tmp_path / "ledger.csv"

    invoices_path.write_text(
        "invoice_id,vendor,po_number,amount,invoice_date\n"
        f"INV-1,Acme,PO-100,{amount},2026-11-10\n",
        encoding="utf-8",
    )

    ledger_path.write_text(
        "ledger_id,vendor,po_number,amount,entry_date\n"
        f"LED-1,Acme,PO-100,{amount},2026-11-10\n",
        encoding="utf-8",
    )

    assert load_invoices_csv(invoices_path)[0].amount == Decimal("0.01")
    assert load_ledger_csv(ledger_path)[0].amount == Decimal("0.01")
