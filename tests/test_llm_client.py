import urllib.error

import pytest

from kross.llm.client import AllModelsFailed, LLMClient

ENV = {"ANTHROPIC_API_KEY": "a", "PROXYAPI_KEY": "p"}


def ok(text="ответ", tin=1000, tout=500):
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": tin, "completion_tokens": tout}}


def test_first_step_answers():
    calls = []
    def t(url, h, p, timeout):
        calls.append((url, p["model"])); return ok()
    r = LLMClient(transport=t, env=ENV).complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.provider == "anthropic" and r.model == "claude-sonnet-5-5"
    assert calls == [("https://api.anthropic.com/v1/chat/completions", "claude-sonnet-5-5")]
    assert r.cost_rub is None   # цена не внесена


def test_region_block_falls_to_proxyapi():
    def t(url, h, p, timeout):
        if "anthropic.com" in url:
            raise urllib.error.URLError("403 unsupported region")
        return ok("от ProxyAPI")
    r = LLMClient(transport=t, env=ENV).complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.provider == "proxyapi" and r.model == "anthropic/claude-sonnet-5-5" and r.text == "от ProxyAPI"
    assert len(r.attempts) == 2


def test_skip_providers_without_key():
    seen = []
    def t(url, h, p, timeout):
        seen.append(url); return ok()
    r = LLMClient(transport=t, env={"PROXYAPI_KEY": "p"}).complete("podbor_main", [{"role": "user", "content": "x"}])
    assert r.provider == "proxyapi" and all("proxyapi" in u for u in seen)
    assert r.attempts[0]["error"].startswith("нет ключа")


def test_yandex_model_id_and_project_header():
    got = {}
    def t(url, h, p, timeout):
        got.update(url=url, model=p["model"], project=h.get("OpenAI-Project")); return ok()
    LLMClient(transport=t, env={"YANDEX_API_KEY": "y", "YANDEX_FOLDER_ID": "b1g"}).complete("cheap", [{"role": "user", "content": "x"}])
    assert got == {"url": "https://ai.api.cloud.yandex.net/v1/chat/completions", "model": "gpt://b1g/yandexgpt/latest", "project": "b1g"}


def test_beget_cost():
    def t(url, h, p, timeout):
        return ok()
    env = {"BEGET_AI_BASE_URL": "https://gw.example/v1", "BEGET_AI_API_KEY": "b"}
    r = LLMClient(transport=t, env=env).complete("cheap", [{"role": "user", "content": "x"}])
    assert r.step == "beget/deepseek-v4-flash" and r.cost_rub == round((1000 * 9 + 500 * 17) / 1e6, 4)


def test_all_fail():
    def t(url, h, p, timeout):
        raise TimeoutError("нет ответа")
    with pytest.raises(AllModelsFailed):
        LLMClient(transport=t, env=ENV).complete("podbor_main", [{"role": "user", "content": "x"}])


def test_no_keys_at_all():
    with pytest.raises(AllModelsFailed):
        LLMClient(transport=lambda *a: ok(), env={}).complete("cheap", [])
