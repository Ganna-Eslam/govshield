"""OpenAICompatProvider (Groq and other OpenAI-style APIs): no network, a fake session."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from govshield_data import LLMConfigError, LLMError, OpenAICompatProvider  # noqa: E402

BASE = "https://api.groq.com/openai/v1"
PLAN = {"version": 1, "metrics": [{"op": "count", "as": "n"}]}


class Resp:
    def __init__(self, status=200, content=None, raw=None):
        self.status_code = status
        self._raw = raw if raw is not None else {"choices": [{"message": {"content": json.dumps(PLAN if content is None else content)}}]}

    def json(self):
        return self._raw


class Session:
    def __init__(self, *outcomes):
        self.outcomes, self.requests = list(outcomes), []

    def post(self, url, **kw):
        self.requests.append((url, kw))
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o


def make(*outcomes, **kw):
    s = Session(*outcomes)
    return OpenAICompatProvider("gsk_test_KEY", "some/model", BASE, session=s, sleep=lambda t: None, **kw), s


def test_request_shape_and_plan_comes_back():
    p, s = make(Resp())
    out = p.complete("rules", "the question", {"type": "object", "properties": {"version": {"type": "integer"}}})
    assert out == PLAN
    url, kw = s.requests[0]
    assert url == BASE + "/chat/completions"
    assert kw["headers"]["authorization"] == "Bearer gsk_test_KEY"
    body = kw["json"]
    assert body["response_format"] == {"type": "json_object"} and body["temperature"] == 0
    assert body["messages"][0]["role"] == "system" and "JSON" in body["messages"][0]["content"]
    assert '"version"' in body["messages"][0]["content"]          # the plan schema is in the prompt
    assert body["messages"][1] == {"role": "user", "content": "the question"}


def test_no_key_no_model_or_a_plain_http_host_means_no_call(monkeypatch):
    for k in ("GOVSHIELD_LLM_API_KEY", "GOVSHIELD_LLM_MODEL", "GOVSHIELD_LLM_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(LLMConfigError) as e:
        OpenAICompatProvider(None, "m", BASE, session=Session())
    assert e.value.code == "NO_API_KEY"
    with pytest.raises(LLMConfigError) as e:
        OpenAICompatProvider("k", None, BASE, session=Session())
    assert e.value.code == "NO_MODEL"
    with pytest.raises(LLMConfigError) as e:
        OpenAICompatProvider("k", "m", "http://example.com/v1", session=Session())
    assert e.value.code == "BAD_BASE_URL"
    OpenAICompatProvider("k", "m", "http://127.0.0.1:11434/v1", session=Session())      # local Ollama is fine


def test_key_never_in_repr():
    p, _ = make()
    assert "gsk_test_KEY" not in repr(p)


def test_fenced_json_and_bad_bodies():
    p, _ = make(Resp(raw={"choices": [{"message": {"content": "```json\n" + json.dumps(PLAN) + "\n```"}}]}))
    assert p.complete("s", "u", {}) == PLAN
    p, _ = make(Resp(raw={"choices": []}), Resp(raw={"x": 1}), Resp(raw={"choices": [{"message": {"content": "no json here"}}]}))
    with pytest.raises(LLMError) as e:
        p.complete("s", "u", {})
    assert e.value.code == "BAD_RESPONSE"


def test_retries_then_succeeds_and_gives_up():
    p, s = make(Resp(429), Resp(503), Resp())
    assert p.complete("s", "u", {}) == PLAN and len(s.requests) == 3
    p, _ = make(Resp(429), Resp(429), Resp(429))
    with pytest.raises(LLMError) as e:
        p.complete("s", "u", {})
    assert e.value.code == "RATE_LIMITED"


def test_auth_error_is_not_retried():
    p, s = make(Resp(401), Resp())
    with pytest.raises(LLMError) as e:
        p.complete("s", "u", {})
    assert e.value.code == "AUTH_FAILED" and len(s.requests) == 1


def test_network_errors_carry_no_prompt_or_key():
    p, _ = make(ConnectionError("boom gsk_test_KEY the question"), ConnectionError("x"), ConnectionError("y"))
    with pytest.raises(LLMError) as e:
        p.complete("s", "the question", {})
    assert "gsk_test_KEY" not in str(e.value) and "the question" not in str(e.value)
