"""Text extraction for digital invoice PDFs."""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError


class PdfExtractionError(ValueError):
    """A PDF processing failure with a reportable reason code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def extract_pdf_text(path: str | Path) -> str:
    """Extract embedded text from a single invoice in page order."""
    file_path = Path(path)

    if file_path.suffix.lower() != ".pdf":
        raise PdfExtractionError(
            "INVALID_FILE_TYPE",
            f"Expected a PDF file: {file_path.name}",
        )

    try:
        with file_path.open("rb") as handle:
            reader = PdfReader(handle, strict=False)

            if reader.is_encrypted:
                raise PdfExtractionError(
                    "PDF_ENCRYPTED",
                    f"Encrypted PDF is unsupported: {file_path.name}",
                )

            pages = []

            for page in reader.pages:
                text = (page.extract_text() or "").strip()

                if text:
                    pages.append(text)

    except PdfExtractionError:
        raise

    except FileNotFoundError as exc:
        raise PdfExtractionError(
            "PDF_NOT_FOUND",
            f"PDF file not found: {file_path.name}",
        ) from exc

    except PermissionError as exc:
        raise PdfExtractionError(
            "PDF_ACCESS_DENIED",
            f"Cannot access PDF: {file_path.name}",
        ) from exc

    except (
        PyPdfError,
        DependencyError,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
    ) as exc:
        raise PdfExtractionError(
            "PDF_READ_ERROR",
            f"Unable to read PDF: {file_path.name}",
        ) from exc

    if not pages:
        raise PdfExtractionError(
            "PDF_NO_TEXT",
            f"No extractable text found: {file_path.name}",
        )

    return "\n\n".join(pages)
