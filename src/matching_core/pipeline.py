"""Run one ordered PDF batch and write exception and usage records."""

from __future__ import annotations

import csv
from pathlib import Path

from matching_core.engine import MatchingEngine
from matching_core.extraction import ExtractionError
from matching_core.loaders import load_ledger_csv
from matching_core.models import DecisionStatus, MatchConfig
from matching_core.openai_extraction import OpenAIExtractor
from matching_core.pdf_extraction import PdfExtractionError, extract_pdf_text


def _csv_name(value: str) -> str:
    """Keep filenames from being interpreted as spreadsheet formulas."""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def run_batch(
    pdf_dir: Path,
    ledger: Path,
    output: Path,
    extractor: OpenAIExtractor,
    tolerance_days: int = 3,
) -> int:
    files = sorted(
        (p for p in pdf_dir.iterdir() if p.suffix.lower() == ".pdf" and p.is_file()),
        key=lambda p: (p.name.casefold(), p.name),
    )
    if not files:
        raise ValueError("No PDF files found in the input directory.")
    engine = MatchingEngine(load_ledger_csv(ledger), MatchConfig(tolerance_days))
    output.mkdir(parents=True, exist_ok=True)
    exceptions = output / "exceptions.csv"
    costs = output / "costs.csv"
    if exceptions.exists() or costs.exists():
        raise FileExistsError("Choose an output directory without existing reports.")

    approved = 0
    stopped = False
    with (
        exceptions.open("x", newline="", encoding="utf-8") as report,
        costs.open("x", newline="", encoding="utf-8") as log,
    ):
        rejected = csv.writer(report)
        usage_log = csv.writer(log)
        rejected.writerow(["filename", "status", "reason_code"])
        usage_log.writerow([
            "filename", "model", "input_tokens", "output_tokens", "total_tokens",
            "cached_tokens", "cache_write_tokens", "estimated_usd", "reason_code",
        ])
        for path in files:
            name = _csv_name(path.name)
            before = len(extractor.usage)
            if extractor.stop_reason:
                status, reason = "SKIPPED", extractor.stop_reason
            else:
                try:
                    text = extract_pdf_text(path)
                    invoice = extractor.extract(path.name, text)
                except (PdfExtractionError, ExtractionError) as exc:
                    reason = exc.code
                    status = "SKIPPED" if reason == "BUDGET_EXHAUSTED" else "FLAGGED"
                else:
                    decision = engine.evaluate_invoice(invoice)
                    status, reason = decision.status.value, decision.reason_code.value

            if status == DecisionStatus.APPROVED.value:
                approved += 1
            else:
                rejected.writerow([name, status, reason])
            if status == "SKIPPED" or extractor.stop_reason == "RUN_STOPPED":
                stopped = True

            if len(extractor.usage) > before:
                record = extractor.usage[-1]
                cost = record.estimated_usd(extractor.model)
                metrics = [
                    record.input_tokens, record.output_tokens, record.total,
                    record.cached_tokens, record.cache_write_tokens,
                    format(cost, "f") if cost is not None else "",
                ]
            elif reason in {"OPENAI_REQUEST_FAILED", "USAGE_UNKNOWN"}:
                metrics = [""] * 6
            else:
                metrics = [0] * 6
            usage_log.writerow([name, _csv_name(extractor.model), *metrics, reason])
            report.flush()
            log.flush()

    print(f"Files: {len(files)} | Approved: {approved} | Exceptions: {len(files) - approved}")
    print(f"Reported tokens: {sum(r.total for r in extractor.usage)} | Reports: {output}")
    if stopped:
        print("Processing stopped early. See exceptions.csv for affected files.")
        return 2
    return 0
