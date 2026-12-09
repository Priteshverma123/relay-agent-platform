"""Per-run LLM metering: every gateway call becomes one ``llm_call`` event.

That event is the single source of truth for a run's tokens and cost (``runs.spent`` is derived
from it), so agents that are pipelines rather than tool loops (review, support, meetings,
workflows) are metered exactly like the coding agent's loop.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from relay.core.events import Event, EventSink, EventType
from relay.llm.client import LLM, LLMResponse


class MeteredLLM:
    def __init__(self, inner: LLM, events: EventSink, run_id: uuid.UUID) -> None:
        self.inner, self.events, self.run_id = inner, events, run_id
        self.calls = 0

    async def chat(self, route: str, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None,
                   max_tokens: int | None = None, response_format: dict[str, Any] | None = None,
                   tenant_id: str | None = None) -> LLMResponse:
        purpose = ((response_format or {}).get("json_schema") or {}).get("name") or ("agent_step" if tools else "chat")
        t0 = time.perf_counter()
        try:
            resp = await self.inner.chat(route, messages, tools=tools, max_tokens=max_tokens,
                                         response_format=response_format, tenant_id=tenant_id)
        except Exception as exc:
            await self.events.append(self.run_id, Event(EventType.LLM_CALL, {
                "route": route, "purpose": purpose, "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}))
            raise
        self.calls += 1
        await self.events.append(self.run_id, Event(EventType.LLM_CALL, {
            "route": route, "purpose": purpose, "model": resp.model, "provider": resp.provider,
            "prompt_tokens": int(resp.usage.get("prompt_tokens", 0)),
            "completion_tokens": int(resp.usage.get("completion_tokens", 0)),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "finish_reason": resp.finish_reason,
            "tool_calls": [tc.get("function", {}).get("name") for tc in resp.tool_calls],
            "messages": len(messages)}, tokens=resp.tokens, cost_usd=resp.cost_usd))
        return resp

    async def aclose(self) -> None:  # the wrapped client is shared; the runtime closes it
        return None
