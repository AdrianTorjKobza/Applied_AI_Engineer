"""Evaluate LLM categorization against the labeled synthetic dataset.

Usage:
    python scripts/eval_categorization.py                 # uses FC_LLM_PROVIDER (default: ollama, qwen2.5:7b)
    python scripts/eval_categorization.py --provider offline
    python scripts/eval_categorization.py --with-seed-rules

Rules are disabled by default so the score reflects the model alone. Results are printed and
written to docs/eval_results.md.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import time
from collections import Counter, defaultdict
from importlib import resources
from pathlib import Path
from statistics import median

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from finance_coach.core.config import Settings
from finance_coach.domain.enums import Category, RuleSource
from finance_coach.graphs.categorize import CategorizeGraph, MerchantContext, RuleView
from finance_coach.llm.factory import create_provider
from finance_coach.llm.prompts import PromptLibrary
from finance_coach.services.normalization import normalize_merchant


def load_contexts(path: Path) -> tuple[list[MerchantContext], dict[str, Category], Counter[str]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            grouped[normalize_merchant(row["description"])].append(row)
    contexts, truth, weights = [], {}, Counter()
    for idx, (merchant, rows) in enumerate(sorted(grouped.items()), start=1):
        amounts = [float(r["amount"]) for r in rows]
        contexts.append(
            MerchantContext(
                id=idx,
                merchant=merchant,
                example=rows[0]["description"][:80],
                direction="out" if sum(a < 0 for a in amounts) >= len(amounts) / 2 else "in",
                typical_amount=round(median(abs(a) for a in amounts), 2),
                count=len(rows),
            )
        )
        truth[merchant] = Category(Counter(r["true_category"] for r in rows).most_common(1)[0][0])
        weights[merchant] = len(rows)
    return contexts, truth, weights


def seed_rules() -> list[RuleView]:
    raw = resources.files("finance_coach.data").joinpath("seed_rules.yaml").read_text(encoding="utf-8")
    return [RuleView(p, Category(c), RuleSource.SEED) for p, c in yaml.safe_load(raw).items()]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("data/demo/labeled_transactions.csv"))
    parser.add_argument("--provider", choices=["ollama", "offline"], default=None)
    parser.add_argument("--with-seed-rules", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("docs/eval_results.md"))
    args = parser.parse_args()

    settings = Settings(**({"llm_provider": args.provider} if args.provider else {}))
    provider = create_provider(settings)
    contexts, truth, weights = load_contexts(args.data)
    graph = CategorizeGraph(provider, PromptLibrary(), settings)

    started = time.perf_counter()
    outcome = await graph.run(contexts, seed_rules() if args.with_seed_rules else [])
    elapsed = time.perf_counter() - started
    await provider.aclose()

    predicted = {m: d.category for m, d in outcome.decisions.items()}
    correct = [m for m in truth if predicted.get(m) == truth[m]]
    merchant_acc = len(correct) / len(truth)
    txn_acc = sum(weights[m] for m in correct) / sum(weights.values())
    review = sum(1 for d in outcome.decisions.values() if d.needs_review)

    lines = [
        "# Categorization evaluation",
        "",
        f"- Model: `{provider.model_name}` · rules: {'seed' if args.with_seed_rules else 'none (model only)'}",
        f"- Merchants: {len(truth)} · transactions: {sum(weights.values())} · LLM calls: {outcome.llm_calls}",
        f"- Duration: {elapsed:.1f}s" + (f" · degraded: {outcome.degraded_reason}" if outcome.degraded_reason else ""),
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Merchant-level accuracy | {merchant_acc:.1%} |",
        f"| Transaction-weighted accuracy | {txn_acc:.1%} |",
        f"| Sent to review queue | {review} merchants |",
        "",
        "| Category | Precision | Recall | F1 | Support (merchants) |",
        "|---|---|---|---|---|",
    ]
    for cat in sorted(set(truth.values()), key=lambda c: c.value):
        tp = sum(1 for m in truth if truth[m] == cat and predicted.get(m) == cat)
        fp = sum(1 for m in truth if truth[m] != cat and predicted.get(m) == cat)
        fn = sum(1 for m in truth if truth[m] == cat and predicted.get(m) != cat)
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        lines.append(f"| {cat.value} | {p:.2f} | {r:.2f} | {f1:.2f} | {tp + fn} |")
    errors = [(m, truth[m], predicted.get(m)) for m in truth if predicted.get(m) != truth[m]]
    if errors:
        lines += ["", "**Misclassified merchants**", "", "| Merchant | Expected | Predicted |", "|---|---|---|"]
        lines += [f"| {m} | {t.value} | {p.value if p else '-'} |" for m, t, p in errors]

    report = "\n".join(lines) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    asyncio.run(main())
