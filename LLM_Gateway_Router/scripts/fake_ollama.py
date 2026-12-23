"""Tiny stand-in for Ollama (``/api/chat`` + ``/api/tags``) for demos without a GPU.

Run:  uvicorn scripts.fake_ollama:app --port 11434
"""

import asyncio
import math
from typing import Any

from fastapi import FastAPI

app = FastAPI(title="Fake Ollama")

MODELS = ["qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:7b"]


@app.get("/api/tags")
async def tags() -> dict[str, Any]:
    return {"models": [{"name": m} for m in MODELS]}


@app.post("/api/chat")
async def chat(body: dict[str, Any]) -> dict[str, Any]:
    model = body.get("model", "")
    messages = body.get("messages", [])
    last = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    if body.get("format"):  # LLM-judge structured output
        hard = any(k in last.lower() for k in ("design", "prove", "debug", "compare"))
        content = '{"tier": "%s", "reason": "fake judge"}' % ("hard" if hard else "easy")
    else:
        content = f"[fake {model}] I received {len(last)} characters. This is a canned reply."
    # Bigger "models" are slower, to make routing visible in latency numbers.
    await asyncio.sleep(0.4 if "7b" in model else 0.1)
    prompt_chars = sum(len(m.get("content", "")) for m in messages)
    return {
        "model": model,
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": max(1, math.ceil(prompt_chars / 4)),
        "eval_count": max(1, math.ceil(len(content) / 4)),
    }
