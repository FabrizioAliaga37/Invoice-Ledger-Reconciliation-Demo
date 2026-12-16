"""Deterministic rule engine orchestrating invoice-to-ledger matching."""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Sequence

from matching_core.models import (
    DecisionStatus,
    Invoice,
    LedgerEntry,
    MatchConfig,
    MatchDecision,
)
from matching_core.rules import (
    DEFAULT_RULES,
    DuplicateKey,
    EvaluationContext,
    NamedRule,
    make_fingerprint,
)


class MatchingEngine:
    """Evaluates invoices against a normalized ledger using an ordered named rule pipeline."""

    def __init__(
        self,
        ledger_entries: Iterable[LedgerEntry],
        config: MatchConfig | None = None,
        rules: Sequence[NamedRule] = DEFAULT_RULES,
    ) -> None:
        if not rules:
            raise ValueError("rules sequence cannot be empty")
        self.config = config or MatchConfig()
        self.rules: tuple[NamedRule, ...] = tuple(rules)
        self._seen_fingerprints: set[DuplicateKey] = set()
        self._ledger_by_po: dict[str, list[LedgerEntry]] = defaultdict(list)

        for entry in ledger_entries:
            if entry.po_number:
                self._ledger_by_po[entry.po_number].append(entry)

    @property
    def rule_names(self) -> tuple[str, ...]:
        """Return the ordered names of registered rules."""
        return tuple(rule.name for rule in self.rules)

    def evaluate_invoice(self, invoice: Invoice) -> MatchDecision:
        """Evaluate a single invoice sequentially across all named rules."""
        po_candidates = list(self._ledger_by_po.get(invoice.po_number, ()))
        ctx = EvaluationContext(
            invoice=invoice,
            config=self.config,
            seen_fingerprints=self._seen_fingerprints,
            po_candidates=po_candidates,
            vendor_candidates=[],
            amount_candidates=[],
            date_candidates=[],
        )

        for rule in self.rules:
            decision = rule.evaluate(ctx)
            if decision is not None:
                if decision.status is DecisionStatus.APPROVED:
                    self._seen_fingerprints.add(make_fingerprint(invoice))
                return decision

        raise RuntimeError(
            f"Rule pipeline completed without producing a decision for {invoice.invoice_id}"
        )

    def evaluate_batch(self, invoices: Iterable[Invoice]) -> list[MatchDecision]:
        """Evaluate a sequence of invoices in deterministic input order."""
        return [self.evaluate_invoice(invoice) for invoice in invoices]