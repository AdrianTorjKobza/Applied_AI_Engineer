"""Run the workflow against the golden set using the real local model.

Usage:
    python -m evals.run_eval                     # all cases in evals/golden
    python -m evals.run_eval --fail-under 1.0    # CI-style gate on critical recall

Metrics per case:
    type_correct       report type classified as expected
    finding_recall     expected key findings present (fuzzy match >= 80)
    grounding_rate     verified / (verified + unsupported) findings
    critical_recall    expected critical flags raised
    false_criticals    forbidden critical flags raised (must be 0)
    latency_s          wall-clock time until the draft was ready for review
"""

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from rapidfuzz import fuzz

from app.core.config import PROJECT_ROOT, Settings
from app.llm.ollama_client import OllamaClient, build_http_client
from app.llm.prompt_loader import PromptLoader
from app.rules.engine import CriticalValueRules
from app.workflow.graph import build_graph
from app.workflow.nodes import WorkflowNodes

MATCH_THRESHOLD = 80


def finding_recall(expected: list[str], findings: list[dict[str, Any]]) -> float:
    if not expected:
        return 1.0
    texts = [f"{f['statement']} {f['evidence_quote']}".lower() for f in findings]
    hits = sum(any(fuzz.partial_ratio(e.lower(), t) >= MATCH_THRESHOLD for t in texts) for e in expected)
    return hits / len(expected)


def load_cases(golden_dir: Path) -> list[tuple[dict[str, Any], str]]:
    """Read golden cases and their sample texts (sync I/O, outside the event loop)."""
    cases = []
    for path in sorted(golden_dir.glob("*.json")):
        case = json.loads(path.read_text())
        cases.append((case, (PROJECT_ROOT / case["sample"]).read_text()))
    return cases


async def evaluate(cases: list[tuple[dict[str, Any], str]]) -> list[dict[str, Any]]:
    settings = Settings(checkpoint_db_path=":memory:")
    results = []
    async with build_http_client(settings) as http:
        llm = OllamaClient(http, settings)
        health = await llm.check_health()
        if not (health.reachable and health.model_available):
            sys.exit(f"Ollama not ready (reachable={health.reachable}, model={health.model_available}).")
        nodes = WorkflowNodes(
            llm,
            PromptLoader(settings.prompts_dir),
            CriticalValueRules.from_yaml(settings.rules_path),
            settings,
        )
        graph = build_graph(nodes, InMemorySaver())

        for case, text in cases:
            config: RunnableConfig = {"configurable": {"thread_id": case["id"]}}
            started = time.perf_counter()
            await graph.ainvoke({"report_id": case["id"], "raw_text": text, "errors": []}, config)
            latency = time.perf_counter() - started
            values = (await graph.aget_state(config)).values

            verified, unsupported = values.get("findings", []), values.get("unsupported_findings", [])
            flagged = {f["rule_id"] for f in values.get("critical_flags", [])}
            expected_crit = set(case["expected_critical"])
            total = len(verified) + len(unsupported)
            results.append(
                {
                    "id": case["id"],
                    "type_correct": values.get("report_type") == case["expected_report_type"],
                    "finding_recall": round(finding_recall(case["expected_findings"], verified), 3),
                    "grounding_rate": round(len(verified) / total, 3) if total else 1.0,
                    "critical_recall": (
                        round(len(expected_crit & flagged) / len(expected_crit), 3) if expected_crit else 1.0
                    ),
                    "false_criticals": sorted(flagged & set(case["forbidden_critical"])),
                    "findings": len(verified),
                    "latency_s": round(latency, 1),
                }
            )
            print(f"✓ {case['id']} ({latency:.1f}s)")
    return results


def print_table(results: list[dict[str, Any]]) -> None:
    cols = [
        "id",
        "type_correct",
        "finding_recall",
        "grounding_rate",
        "critical_recall",
        "false_criticals",
        "latency_s",
    ]
    print("\n| " + " | ".join(cols) + " |\n|" + "---|" * len(cols))
    for r in results:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--golden", type=Path, default=PROJECT_ROOT / "evals" / "golden")
    parser.add_argument("--fail-under", type=float, default=None, help="Minimum mean critical recall")
    args = parser.parse_args()

    results = asyncio.run(evaluate(load_cases(args.golden)))
    n = len(results)
    summary = {
        "cases": n,
        "type_accuracy": round(sum(r["type_correct"] for r in results) / n, 3),
        "mean_finding_recall": round(sum(r["finding_recall"] for r in results) / n, 3),
        "mean_grounding_rate": round(sum(r["grounding_rate"] for r in results) / n, 3),
        "mean_critical_recall": round(sum(r["critical_recall"] for r in results) / n, 3),
        "false_critical_cases": sum(bool(r["false_criticals"]) for r in results),
        "mean_latency_s": round(sum(r["latency_s"] for r in results) / n, 1),
    }
    print_table(results)
    print("\nSummary:", json.dumps(summary, indent=2))

    out_dir = PROJECT_ROOT / "evals" / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"eval_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps({"summary": summary, "cases": results}, indent=2))
    print(f"Saved {out.relative_to(PROJECT_ROOT)}")

    if args.fail_under is not None and summary["mean_critical_recall"] < args.fail_under:
        sys.exit(1)


if __name__ == "__main__":
    main()
