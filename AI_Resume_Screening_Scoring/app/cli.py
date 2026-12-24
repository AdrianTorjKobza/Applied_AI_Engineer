"""Command-line demo: screen the bundled dummy CVs against the sample job.

Usage:
    python -m app.cli                 # sample job + sample CVs
    python -m app.cli --job path/to/jd.md --cvs path/to/folder
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.config import get_settings
from app.documents import SUPPORTED_EXTENSIONS, load_sample_cvs, load_sample_job, to_candidate
from app.llm import LLMError, OllamaClient, build_http_client, check_ollama
from app.schemas import ScreeningResult
from app.service import ScreeningService


def print_report(result: ScreeningResult) -> None:
    print(f"\nRole: {result.rubric.job_title}   (model: {result.model}, "
          f"{result.duration_seconds}s)\n")
    print("Rubric:")
    for r in result.rubric.requirements:
        print(f"  {r.id:<4} [{r.type.value:<12} w={r.weight}] {r.description}")
    print("\nRanking:")
    print(f"  {'#':<3}{'Candidate':<24}{'Score':>6}  {'Band':<8}{'Confidence':<11}Flags")
    for c in result.candidates:
        print(f"  {c.rank:<3}{c.display_name[:23]:<24}{c.fit_score:>6.1f}  {c.band:<8}"
              f"{c.confidence:<11}{', '.join(c.flags) or '-'}")
    for c in result.candidates:
        print(f"\n#{c.rank} {c.display_name} - {c.fit_score} ({c.band})")
        print(f"  {c.headline}")
        print(f"  {c.summary}")
        for a in c.assessments:
            evidence = f' - "{a.evidence[0]}"' if a.evidence else ""
            print(f"   - {a.requirement_id} {a.verdict.value:<8} {a.description}{evidence}")


async def main() -> int:
    parser = argparse.ArgumentParser(description="Smart Resume Screening POC")
    parser.add_argument("--job", type=Path, help="Job description file (.md/.txt)")
    parser.add_argument("--cvs", type=Path, help="Folder with CVs (.md/.txt/.pdf)")
    parser.add_argument("--out", type=Path, default=Path("output/results.json"))
    args = parser.parse_args()

    settings = get_settings()
    job = args.job.read_text(encoding="utf-8") if args.job else load_sample_job(settings.data_dir)
    if args.cvs:
        files = sorted(p for p in args.cvs.iterdir() if p.suffix.lower() in SUPPORTED_EXTENSIONS)
        candidates = [to_candidate(p.name, p.read_bytes()) for p in files]
    else:
        candidates = load_sample_cvs(settings.data_dir)

    async with build_http_client(settings) as http_client:
        health = await check_ollama(http_client, settings)
        if not health["model_available"]:
            print(f"Ollama/model not ready: {health}. Try: ollama pull {settings.ollama_model}")
            return 1
        service = ScreeningService(OllamaClient(http_client, settings), settings)
        print(f"Screening {len(candidates)} CVs with {settings.ollama_model}... "
              "(this can take a few minutes on a laptop)")
        try:
            result = await service.screen(job, candidates)
        except LLMError as exc:
            print(f"Screening failed: {exc}")
            return 1

    print_report(result)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result.model_dump(mode="json"), indent=2), encoding="utf-8")
    print(f"\nFull results saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
