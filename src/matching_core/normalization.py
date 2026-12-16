"""Deterministic string, vendor, date, and Decimal currency normalization."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

_LEGAL_SUFFIXES: tuple[str, ...] = (
    "corporation",
    "incorporated",
    "company",
    "limited",
    "corp",
    "inc",
    "llc",
    "ltd",
    "co",
)

_PUNCTUATION_RE = re.compile(r"[^\w\s]")
_WHITESPACE_RE = re.compile(r"\s+")
_CURRENCY_SYMBOLS_RE = re.compile(r"[,$\s]")


def normalize_text(value: str | None) -> str:
    """Trim, lowercase, strip punctuation, and collapse whitespace."""
    if value is None:
        return ""
    cleaned = _PUNCTUATION_RE.sub(" ", value.strip().lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def normalize_vendor(vendor: str | None) -> str:
    """Normalize vendor name by stripping punctuation, casing, and trailing legal suffixes."""
    tokens = normalize_text(vendor).split()
    while tokens and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_po(po_number: str | None) -> str:
    """Normalize PO number by trimming whitespace and uppercasing."""
    if po_number is None:
        return ""
    return po_number.strip().upper()


def parse_decimal_amount(raw_amount: str | int | float | Decimal) -> Decimal:
    """Parse an amount into a finite Decimal rounded to cents with ROUND_HALF_UP."""
    if isinstance(raw_amount, float):
        raise TypeError("float inputs are disallowed; pass str, int, or Decimal")

    if isinstance(raw_amount, Decimal):
        value = raw_amount
    elif isinstance(raw_amount, int):
        value = Decimal(raw_amount)
    elif isinstance(raw_amount, str):
        cleaned = _CURRENCY_SYMBOLS_RE.sub("", raw_amount.strip())
        if not cleaned:
            raise ValueError("amount string cannot be empty")
        try:
            value = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"invalid decimal amount: {raw_amount!r}") from exc
    else:
        raise TypeError(f"unsupported amount type: {type(raw_amount).__name__}")

    if not value.is_finite():
        raise ValueError("amount must be finite")

    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_iso_date(raw_date: str | date) -> date:
    """Parse an ISO-8601 date string (YYYY-MM-DD) into a date object."""
    if isinstance(raw_date, date):
        return raw_date
    if not isinstance(raw_date, str) or not raw_date.strip():
        raise ValueError(f"invalid date value: {raw_date!r}")
    return date.fromisoformat(raw_date.strip())