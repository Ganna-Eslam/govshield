"""LLM adapter: complete(system, user, schema) -> dict. Providers are swappable.

- MockLLM: scripted answers for tests; remembers everything it was sent.
- AnthropicProvider: external API through `requests`. Key from the environment, never from code.
Errors carry a code only: no key, no prompt, no response body.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Callable, Protocol


class LLMError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class LLMConfigError(LLMError):
    pass


class LLMProvider(Protocol):
    def complete(self, system: str, user: str, schema: dict) -> dict: ...


def extract_json_object(text: str) -> dict:
    """The model may wrap its answer in code fences or add a sentence; take the one JSON object."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    try:
        v = json.loads(t)
    except ValueError:
        i, j = t.find("{"), t.rfind("}")
        if i < 0 or j <= i:
            raise LLMError("BAD_RESPONSE") from None
        try:
            v = json.loads(t[i:j + 1])
        except ValueError:
            raise LLMError("BAD_RESPONSE") from None
    if not isinstance(v, dict):
        raise LLMError("BAD_RESPONSE")
    return v


class MockLLM:
    """responses: list of dicts/str/Exceptions returned in order (the last one repeats), or a callable
    (system, user, schema) -> dict. `calls` keeps what the 'LLM' was sent, so tests can check it."""

    def __init__(self, responses=None):
        self._responses = responses if callable(responses) else list(responses or [])
        self.calls: list[dict] = []

    def complete(self, system: str, user: str, schema: dict) -> dict:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if callable(self._responses):
            out = self._responses(system, user, schema)
        else:
            if not self._responses:
                raise LLMError("NO_MOCK_RESPONSE")
            i = min(len(self.calls) - 1, len(self._responses) - 1)
            out = self._responses[i]
        if isinstance(out, Exception):
            raise out
        return extract_json_object(out) if isinstance(out, str) else out

    @property
    def everything_sent(self) -> str:
        return "\n".join(c["system"] + "\n" + c["user"] + "\n" + json.dumps(c["schema"], ensure_ascii=False)
                         for c in self.calls)


def inline_schema(schema: dict) -> dict:
    """Pydantic schemas use $defs/$ref and titles; send one flat, self-contained schema instead."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    return walk(schema)


PLAN_TOOL = "submit_plan"
DECLINE_TOOL = "cannot_answer"
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


class AnthropicProvider:
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str | None = None, model: str | None = None, *, timeout: float = 30.0,
                 max_retries: int = 2, max_tokens: int = 4096, session=None,
                 sleep: Callable[[float], None] = time.sleep):
        self._key = api_key or os.environ.get("GOVSHIELD_LLM_API_KEY", "")
        self._model = model or os.environ.get("GOVSHIELD_LLM_MODEL", "")
        if not self._key:
            raise LLMConfigError("NO_API_KEY")        # closed-fail: no key, no call
        if not self._model:
            raise LLMConfigError("NO_MODEL")
        self._timeout = float(os.environ.get("GOVSHIELD_LLM_TIMEOUT", timeout))
        self._retries, self._max_tokens, self._sleep = max_retries, max_tokens, sleep
        if session is None:
            import requests
            session = requests.Session()
        self._session = session

    def __repr__(self) -> str:
        return f"AnthropicProvider(model={self._model!r})"          # never prints the key

    def complete(self, system: str, user: str, schema: dict) -> dict:
        # tool_choice is "auto": newer models reject forced tool use ("any"/"tool") with a 400. The system
        # prompt asks for the tool and a plain-text JSON reply is still read below. This is a convenience, not the safety layer: parse_plan/validate_plan still decide.
        body = {"model": self._model, "max_tokens": self._max_tokens, "system": system,
                "messages": [{"role": "user", "content": user}],
                "tools": [{"name": PLAN_TOOL, "description": "Submit the compute plan for the question.",
                           "input_schema": inline_schema(schema)},
                          {"name": DECLINE_TOOL, "description": "Use when the question cannot be answered with the allowed operations.",
                           "input_schema": {"type": "object", "properties": {}}}],
                "tool_choice": {"type": "auto"}}
        headers = {"x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        last = "UNAVAILABLE"
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(min(8.0, 0.5 * 2 ** (attempt - 1)))
            try:
                r = self._session.post(self.URL, headers=headers, json=body, timeout=self._timeout)
            except Exception as e:                                   # timeouts, connection errors
                last = "TIMEOUT" if "timeout" in type(e).__name__.lower() else "NETWORK"
                continue
            if r.status_code in _RETRY_STATUS:
                last = "RATE_LIMITED" if r.status_code == 429 else "UNAVAILABLE"
                continue
            if r.status_code in (401, 403):
                raise LLMError("AUTH_FAILED")
            if r.status_code != 200:
                raise LLMError("REQUEST_REJECTED")
            try:
                blocks = r.json().get("content", [])
                for b in blocks:
                    if b.get("type") == "tool_use":
                        if b.get("name") == PLAN_TOOL and isinstance(b.get("input"), dict):
                            return b["input"]
                        if b.get("name") == DECLINE_TOOL:
                            return {"cannot_answer": True}
                text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                return extract_json_object(text)       # fallback if the API answered in plain text
            except (LLMError, ValueError, AttributeError):
                last = "BAD_RESPONSE"
                continue
        raise LLMError(last)


class OpenAICompatProvider:
    """Any OpenAI-style /chat/completions API (Groq, Ollama, ...). JSON mode: the plan schema is part of
    the system prompt and the reply must be ONE JSON object. Same closed-fail rules as AnthropicProvider:
    no key, no model or no base URL means no call; errors carry a code only."""

    def __init__(self, api_key: str | None = None, model: str | None = None, base_url: str | None = None, *,
                 timeout: float = 30.0, max_retries: int = 2, max_tokens: int = 4096, session=None,
                 sleep: Callable[[float], None] = time.sleep):
        self._key = api_key or os.environ.get("GOVSHIELD_LLM_API_KEY", "")
        self._model = model or os.environ.get("GOVSHIELD_LLM_MODEL", "")
        self._base = (base_url or os.environ.get("GOVSHIELD_LLM_BASE_URL", "")).rstrip("/")
        if not self._key:
            raise LLMConfigError("NO_API_KEY")
        if not self._model:
            raise LLMConfigError("NO_MODEL")
        local = self._base.startswith(("http://127.0.0.1", "http://localhost"))
        if not (self._base.startswith("https://") or local):
            raise LLMConfigError("BAD_BASE_URL")          # a key never travels over plain http to another host
        self._timeout = float(os.environ.get("GOVSHIELD_LLM_TIMEOUT", timeout))
        self._retries, self._max_tokens, self._sleep = max_retries, max_tokens, sleep
        if session is None:
            import requests
            session = requests.Session()
        self._session = session

    def __repr__(self) -> str:
        return f"OpenAICompatProvider(model={self._model!r})"          # never prints the key

    def complete(self, system: str, user: str, schema: dict) -> dict:
        system_full = (system + "\n\nThe plan JSON schema. Reply with ONE JSON object in this format and "
                       "nothing else:\n" + json.dumps(inline_schema(schema), ensure_ascii=False))
        body = {"model": self._model, "temperature": 0, "max_tokens": self._max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system_full}, {"role": "user", "content": user}]}
        headers = {"authorization": "Bearer " + self._key, "content-type": "application/json"}
        last = "UNAVAILABLE"
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(min(8.0, 0.5 * 2 ** (attempt - 1)))
            try:
                r = self._session.post(self._base + "/chat/completions", headers=headers, json=body,
                                       timeout=self._timeout)
            except Exception as e:
                last = "TIMEOUT" if "timeout" in type(e).__name__.lower() else "NETWORK"
                continue
            if r.status_code in _RETRY_STATUS:
                last = "RATE_LIMITED" if r.status_code == 429 else "UNAVAILABLE"
                continue
            if r.status_code in (401, 403):
                raise LLMError("AUTH_FAILED")
            if r.status_code == 400 and "json_validate_failed" in (getattr(r, "text", "") or ""):
                last = "BAD_RESPONSE"                   # the model's JSON was cut or malformed: ask again
                continue
            if r.status_code != 200:
                raise LLMError("REQUEST_REJECTED_%d" % r.status_code)     # the status number only, no body
            try:
                text = r.json()["choices"][0]["message"]["content"] or ""
                return extract_json_object(text)
            except (LLMError, ValueError, AttributeError, KeyError, IndexError, TypeError):
                last = "BAD_RESPONSE"
                continue
        raise LLMError(last)
