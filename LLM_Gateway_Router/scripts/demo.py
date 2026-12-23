"""Fire a mixed prompt set at the gateway and print a routing/cost report.

Usage:
    python scripts/demo.py                       # gateway on localhost:8000
    python scripts/demo.py --chaos               # also demo fallback with chaos mode
    python scripts/demo.py --base-url http://localhost:8000 --api-key dev-key-123
"""

import argparse
import sys
from typing import Any

import httpx

PROMPTS: list[tuple[str, str]] = [
    ("easy", "What is the capital of France?"),
    ("easy", "Translate 'good morning' to Spanish."),
    ("easy", "Define photosynthesis in one sentence."),
    ("hard", "Prove that the square root of 2 is irrational."),
    (
        "hard",
        "Design a rate limiter for a multi-region API. Compare token bucket and sliding "
        "window and explain the trade-offs step by step.",
    ),
    (
        "hard",
        "Debug this function, it always returns None:\n```python\n"
        "def total(items):\n    result = sum(i.price for i in items)\n```",
    ),
    # Repeats -> cache hits (temperature 0)
    ("repeat", "What is the capital of France?"),
    ("repeat", "Prove that the square root of 2 is irrational."),
]


def ask(client: httpx.Client, prompt: str) -> dict[str, Any]:
    res = client.post(
        "/v1/chat/completions",
        json={"model": "auto", "messages": [{"role": "user", "content": prompt}], "temperature": 0},
    )
    if res.status_code != 200:
        return {"error": res.json().get("error", {}).get("type", res.status_code)}
    return dict(res.json()["gateway"])


def row(label: str, prompt: str, gw: dict[str, Any]) -> str:
    short = (prompt.replace("\n", " ")[:42] + "…") if len(prompt) > 43 else prompt
    if "error" in gw:
        return f"{label:<7} {short:<44} ERROR: {gw['error']}"
    return (
        f"{label:<7} {short:<44} {gw['tier'] or '-':<5} {gw['model_used']:<14} "
        f"{gw['cache']:<6} {gw['fallback_count']:<3} {gw['latency_ms']:>6}ms  ${gw['cost_usd']}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default="dev-key-123")
    parser.add_argument("--chaos", action="store_true", help="run extra requests in chaos mode")
    args = parser.parse_args()

    headers = {"Authorization": f"Bearer {args.api_key}"}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=180) as client:
        try:
            client.delete("/admin/cache").raise_for_status()
        except httpx.HTTPError as exc:
            print(f"Gateway not reachable at {args.base_url}: {exc}", file=sys.stderr)
            return 1

        print(
            f"{'label':<7} {'prompt':<44} {'tier':<5} {'model':<14} {'cache':<6} fb  latency  cost"
        )
        print("-" * 110)
        for label, prompt in PROMPTS:
            print(row(label, prompt, ask(client, prompt)))

        if args.chaos:
            client.post("/admin/chaos", json={"enabled": True})
            print("\nChaos mode ON (flaky provider first in every chain):")
            for i in range(3):
                prompt = f"Give me fun fact #{i + 1} about octopuses."
                print(row("chaos", prompt, ask(client, prompt)))
            client.post("/admin/chaos", json={"enabled": False})

        u = client.get("/v1/usage", params={"group_by": "model"}).json()
        print("\nUsage summary")
        print("-" * 40)
        print(f"requests          {u['total_requests']}")
        print(f"actual cost       ${u['total_cost_usd']}")
        print(f"baseline cost     ${u['baseline_cost_usd']}  (everything on the baseline model)")
        print(f"savings           ${u['savings_usd']}  ({u['savings_pct']}%)")
        print(f"cache hit rate    {u['cache_hit_rate']:.1%}")
        print(f"fallback rate     {u['fallback_rate']:.1%}")
        print(f"latency p50/p95   {u['latency_p50_ms']} / {u['latency_p95_ms']} ms")
        for g in u["groups"]:
            print(f"  {g['key']:<16} {g['requests']:>3} req   ${g['cost_usd']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
