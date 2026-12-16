"""Tests for digital invoice PDF text extraction."""

from pathlib import Path

import pytest
from fpdf import FPDF
from pypdf import PdfWriter

from matching_core.pdf_extraction import (
    PdfExtractionError,
    extract_pdf_text,
)


def _write_pdf(path: Path, pages: list[list[str]]) -> None:
    pdf = FPDF()

    for lines in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)

        for index, line in enumerate(lines):
            pdf.text(15, 20 + index * 8, line)

    pdf.output(str(path))


def test_extract_single_page_invoice(tmp_path: Path):
    path = tmp_path / "invoice.pdf"

    _write_pdf(
        path,
        [[
            "Invoice INV-001",
            "Vendor: Acme Corporation",
            "PO: PO-1001",
            "Invoice date: 2026-11-10",
            "Total: 1250.50",
        ]],
    )

    text = extract_pdf_text(path)

    assert "INV-001" in text
    assert "Acme Corporation" in text
    assert "PO-1001" in text
    assert "2026-11-10" in text
    assert "1250.50" in text


def test_extract_multi_page_invoice_in_order(tmp_path: Path):
    path = tmp_path / "multi_page.pdf"

    _write_pdf(
        path,
        [
            ["Vendor: Acme Corporation", "PO: PO-1001"],
            ["Invoice date: 2026-11-10", "Total: 1250.50"],
        ],
    )

    text = extract_pdf_text(path)

    assert "PO-1001" in text
    assert "1250.50" in text
    assert text.index("Acme") < text.index("1250.50")


def test_blank_pdf_has_no_extractable_text(tmp_path: Path):
    path = tmp_path / "blank.pdf"
    _write_pdf(path, [[]])

    with pytest.raises(PdfExtractionError) as error:
        extract_pdf_text(path)

    assert error.value.code == "PDF_NO_TEXT"


def test_missing_pdf(tmp_path: Path):
    with pytest.raises(PdfExtractionError) as error:
        extract_pdf_text(tmp_path / "missing.pdf")

    assert error.value.code == "PDF_NOT_FOUND"


def test_invalid_file_type(tmp_path: Path):
    path = tmp_path / "invoice.txt"
    path.write_text("Invoice data", encoding="utf-8")

    with pytest.raises(PdfExtractionError) as error:
        extract_pdf_text(path)

    assert error.value.code == "INVALID_FILE_TYPE"


def test_corrupted_pdf(tmp_path: Path):
    path = tmp_path / "corrupted.pdf"
    path.write_bytes(b"This is not a valid PDF document.")

    with pytest.raises(PdfExtractionError) as error:
        extract_pdf_text(path)

    assert error.value.code == "PDF_READ_ERROR"


def test_encrypted_pdf(tmp_path: Path):
    path = tmp_path / "encrypted.pdf"

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("test-password")

    with path.open("wb") as handle:
        writer.write(handle)

    with pytest.raises(PdfExtractionError) as error:
        extract_pdf_text(path)

    assert error.value.code == "PDF_ENCRYPTED"


def test_blank_page_between_invoice_pages(tmp_path: Path):
    path = tmp_path / "invoice_with_blank_page.pdf"

    _write_pdf(
        path,
        [
            ["Vendor: Acme Corporation"],
            [],
            ["Total: 250.00"],
        ],
    )

    text = extract_pdf_text(path)

    assert "Acme Corporation" in text
    assert "250.00" in text
    assert text.index("Acme") < text.index("250.00")
