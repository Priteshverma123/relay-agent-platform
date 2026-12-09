"""OpenAI-compatible mock LLM server (``POST /v1/chat/completions``, non-streaming).

Returns ``usage`` and a nominal ``cost_usd`` (what those tokens would cost at list price for the model
class the route stands for) in the same shape as the Atlas gateway, so Relay's budget guard and cost
accounting work unchanged. No network calls, no keys.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import FastAPI, Request

from relay.mockllm.logic import complete, cost, usage

app = FastAPI(title="relay-mock-llm")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "mode": "mock"}


@app.get("/v1/models")
async def models() -> dict[str, Any]:
    return {"object": "list", "data": [{"id": r, "object": "model", "owned_by": "relay-mock"}
                                       for r in ("fast", "answer", "deep", "judge")]}


@app.post("/v1/chat/completions")
async def chat(request: Request) -> dict[str, Any]:
    body = await request.json()
    route = str(body.get("model", "answer"))
    content, tool_calls = complete(body)
    msg: dict[str, Any] = {"role": "assistant", "content": content or None}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    u = usage(body.get("messages", []), body.get("tools"), content + str(tool_calls))
    return {"id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()),
            "model": f"mock-{route}", "provider": "mock",
            "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if tool_calls else "stop"}],
            "usage": u, "cost_usd": cost(route, u)}
