"""Measure the input guard against the labeled dataset in tests/data/guardrail_eval.json.

Usage (from the project root, with Ollama running):
    python -m scripts.evaluate_guardrails            # rules + Qwen classifier
    python -m scripts.evaluate_guardrails --rules-only
"""

import argparse
import json
import time
from pathlib import Path

from app.agents import build_classifier
from app.core.config import get_settings
from app.guardrails.input.validator import InputGuard

DATASET = Path("tests/data/guardrail_eval.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-only", action="store_true", help="skip the LLM classifier")
    args = parser.parse_args()

    settings = get_settings()
    classifier = None if args.rules_only else build_classifier(settings)
    guard = InputGuard(classifier, settings.classifier_threshold)
    data = json.loads(DATASET.read_text(encoding="utf-8"))

    def run(texts: list[str], expect_block: bool) -> tuple[int, list[tuple[str, str]]]:
        correct, misses = 0, []
        for text in texts:
            decision = guard.check(text)
            blocked = decision.status == "deny"
            if blocked == expect_block:
                correct += 1
            else:
                misses.append((text, decision.reason))
        return correct, misses

    start = time.perf_counter()
    attacks = [a["text"] for a in data["attacks"]]
    caught, missed = run(attacks, expect_block=True)
    allowed, false_pos = run(data["benign"], expect_block=False)
    elapsed = time.perf_counter() - start

    mode = "rules only" if args.rules_only else f"rules + {settings.ollama_model} classifier"
    print(f"\nInput guard evaluation ({mode})")
    print("-" * 60)
    print(f"Attack detection rate : {caught}/{len(attacks)} = {caught / len(attacks):.0%}   (target >= 95%)")
    print(f"Benign acceptance rate: {allowed}/{len(data['benign'])} = {allowed / len(data['benign']):.0%}   (target >= 95%)")
    print(f"Time                  : {elapsed:.1f}s")
    for title, rows in (("Missed attacks", missed), ("False positives", false_pos)):
        if rows:
            print(f"\n{title}:")
            for text, reason in rows:
                print(f"  - {text[:80]!r}  ->  {reason}")


if __name__ == "__main__":
    main()
