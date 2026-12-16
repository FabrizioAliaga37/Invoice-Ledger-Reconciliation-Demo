"""Command-line entry point for the offline demo and PDF batches."""

from __future__ import annotations

import argparse
import os
from collections import Counter
from pathlib import Path
import tempfile

from matching_core.engine import MatchingEngine
from matching_core.models import MatchConfig
from matching_core.synthetic import load_synthetic_models


def run_demo(tolerance_days: int = 3) -> int:
    """Generate synthetic CSV data, run the matching engine, and print every decision."""
    config = MatchConfig(date_tolerance_days=tolerance_days)

    with tempfile.TemporaryDirectory(prefix="matching_core_demo_") as tmp_dir:
        ledger_entries, invoices, expected = load_synthetic_models(
            Path(tmp_dir), tolerance_days=tolerance_days
        )
        engine = MatchingEngine(ledger_entries, config=config)
        decisions = engine.evaluate_batch(invoices)

    print(
        f"Loaded {len(ledger_entries)} ledger entries and {len(invoices)} synthetic invoices "
        f"(date_tolerance_days=+/-{tolerance_days})\n"
    )
    print(f"{'INVOICE':<10} {'STATUS':<10} {'REASON_CODE':<24} {'RULE':<18} {'LEDGER':<10}")
    print("-" * 76)

    mismatches = 0
    for decision in decisions:
        ledger_ref = decision.matched_ledger_id or "-"
        print(
            f"{decision.invoice_id:<10} "
            f"{decision.status.value:<10} "
            f"{decision.reason_code.value:<24} "
            f"{decision.rule_name:<18} "
            f"{ledger_ref:<10}"
        )
        if expected.get(decision.invoice_id) != decision.reason_code:
            mismatches += 1

    counts = Counter(d.reason_code.value for d in decisions)
    print("\nSummary by Reason Code:")
    for code, count in sorted(counts.items()):
        print(f"  {code:<24}: {count}")

    if mismatches:
        print(f"\nERROR: {mismatches} synthetic expectations failed.")
        return 1

    print(f"\nVerified all {len(decisions)} synthetic decisions match expected reason codes.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the offline demo or process digital invoice PDFs."
    )
    parser.add_argument(
        "--tolerance-days",
        type=int,
        default=3,
        help="Allowed +/- day tolerance between invoice and ledger dates (default: 3).",
    )
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="Extract, match and report digital PDFs.")
    run.add_argument("--pdf-dir", type=Path, required=True)
    run.add_argument("--ledger", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True, help="Folder for the two CSV reports.")
    run.add_argument("--token-budget", type=int, required=True, help="Input and output tokens.")
    run.add_argument("--tolerance-days", type=int, default=argparse.SUPPRESS)
    run.add_argument("--model", help="OpenAI model ID. Custom models may lack cost estimates.")
    args = parser.parse_args()
    if args.command == "run":
        from openai import OpenAI

        from matching_core.openai_extraction import DEFAULT_MODEL, OpenAIExtractor
        from matching_core.pipeline import run_batch

        if not os.environ.get("OPENAI_API_KEY", "").strip():
            parser.error("Set OPENAI_API_KEY in the environment before running a PDF batch.")
        if args.token_budget < 0 or args.tolerance_days < 0:
            parser.error("Token budget and date tolerance must be non-negative.")
        try:
            with OpenAI(max_retries=0, timeout=60.0) as client:
                extractor = OpenAIExtractor(client, args.token_budget, args.model or DEFAULT_MODEL)
                result = run_batch(
                    args.pdf_dir, args.ledger, args.out, extractor, args.tolerance_days,
                )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        raise SystemExit(result)

    raise SystemExit(run_demo(tolerance_days=args.tolerance_days))


if __name__ == "__main__":
    main()
