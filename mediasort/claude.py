"""Thin wrapper around the Claude API: JSON-schema requests with refusal fallback."""
from __future__ import annotations

import json
import os

import anthropic

DEFAULT_MODEL = os.environ.get("MEDIASORT_MODEL", "claude-opus-5-5")
# Models that support the server-side refusal fallback.
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")


class ClaudeError(RuntimeError):
    pass


class Claude:
    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "low", client: anthropic.Anthropic | None = None):
        self.model = model
        self.effort = effort
        self.client = client or anthropic.Anthropic(max_retries=6)

    def json(self, content: list[dict] | str, schema: dict, system: str, max_tokens: int = 8000) -> dict:
        kwargs = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if self.model.startswith(_FALLBACK_MODELS):
            resp = self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            resp = self.client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise ClaudeError("model declined this item")
        if resp.stop_reason == "max_tokens":
            raise ClaudeError("response was cut off (max_tokens)")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise ClaudeError("no text in response")
        return json.loads(text)
