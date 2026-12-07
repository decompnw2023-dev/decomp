import urllib.error
from pathlib import Path

import pytest

from kross.llm.client import AllModelsFailed, LLMClient

ENV = {"BEGET_AI_BASE_URL": "https://gw.example/v1", "BEGET_AI_API_KEY": "test"}


def ok(text="ответ", tin=1000, tout=500):
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": tin, "completion_tokens": tout}}


def test_first_model_answers():
    calls = []
    def t(url, h, p, timeout):
        calls.append(p["model"]); return ok()
    c = LLMClient(transport=t, env=ENV)
    r = c.complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.model == "claude-sonnet-5.5" and calls == ["claude-sonnet-5.5"]
    assert r.cost_rub == round((1000 * 244 + 500 * 1220) / 1e6, 4)


def test_fallback_on_error():
    def t(url, h, p, timeout):
        if p["model"] == "claude-sonnet-5.5":
            raise urllib.error.URLError("timeout")
        return ok("от запасной")
    r = LLMClient(transport=t, env=ENV).complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.model == "gpt-6.1-sol" and r.text == "от запасной"
    assert len(r.attempts) == 2   # основная модель: попытка + повтор


def test_empty_answer_is_failure():
    def t(url, h, p, timeout):
        return ok("") if p["model"] != "gemini-3.8-flash" else ok("ок")
    r = LLMClient(transport=t, env=ENV).complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.model == "gemini-3.8-flash"


def test_all_fail():
    def t(url, h, p, timeout):
        raise TimeoutError("нет ответа")
    with pytest.raises(AllModelsFailed):
        LLMClient(transport=t, env=ENV).complete("cheap", [{"role": "user", "content": "x"}])


def test_no_key():
    with pytest.raises(RuntimeError):
        LLMClient(transport=lambda *a: ok(), env={}).complete("cheap", [])
