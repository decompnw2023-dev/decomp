"""Проверка поставщиков нейросетей и веб-поиска. Ключи берутся из .env и НИКОГДА не выводятся.

Запуск из корня проекта (ноутбук, PowerShell):  python scripts/check_providers.py
Что делает для каждого поставщика с ключом:
  1) GET /models — доступен ли сервис, сколько моделей, какие Claude/GPT/Gemini/DeepSeek есть;
  2) короткий запрос «ответь одним словом»;
  3) Claude (напрямую и через ProxyAPI) — пробует встроенный веб-поиск на тестовом вопросе.
Печатает только статусы, ID моделей и начало ответов.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env():
    p = ROOT / ".env"
    if not p.exists():
        sys.exit("Нет файла .env в корне проекта. Создайте его из .env.example и вставьте ключи сами.")
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def call(method, url, headers, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={**headers, "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        txt = e.read().decode(errors="replace")[:300]
        return e.code, {"error": re.sub(r"(sk-|Bearer )[A-Za-z0-9_\-]+", r"\1***", txt)}
    except Exception as e:  # сеть, таймаут, регион
        return None, {"error": f"{type(e).__name__}: {str(e)[:200]}"}


def pick(ids, *words):
    return [i for i in ids if any(w in i.lower() for w in words)]


SEARCH_Q = ("Найди на официальном сайте производителя винтовой компрессор ELGi мощностью 90 кВт: "
            "модель и производительность (FAD) при 8 бар. Ответь в 2-3 строках и дай полный URL страницы.")


def openai_compat(name, base, key, model_hint, extra_headers=None):
    print(f"\n=== {name} ({base}) ===")
    h = {"Authorization": f"Bearer {key}", **(extra_headers or {})}
    st, d = call("GET", f"{base}/models", h)
    ids = [m.get("id", "") for m in d.get("data", [])] if isinstance(d, dict) else []
    print(f"/models: статус {st}, моделей {len(ids)}" + (f", ошибка: {d.get('error')}" if st != 200 else ""))
    for label, words in [("Claude", ("claude",)), ("GPT", ("gpt",)), ("Gemini", ("gemini",)), ("DeepSeek", ("deepseek",)), ("Yandex", ("yandex",))]:
        found = pick(ids, *words)
        if found:
            print(f"  {label}: {', '.join(sorted(found)[:8])}{' …' if len(found) > 8 else ''}")
    models = pick(ids, model_hint) or ids
    if not models:
        return
    m = sorted(models)[-1]
    st, d = call("POST", f"{base}/chat/completions", h, {"model": m, "max_tokens": 20,
                 "messages": [{"role": "user", "content": "Ответь одним словом: столица России?"}]})
    txt = (d.get("choices") or [{}])[0].get("message", {}).get("content") if st == 200 else d.get("error")
    print(f"запрос к {m}: статус {st}, ответ: {str(txt)[:120]}")


def anthropic_search(name, url, key):
    print(f"\n=== {name}: веб-поиск Claude ({url}) ===")
    h = {"x-api-key": key, "Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"}
    body = {"model": os.environ.get("CHECK_CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 800,
            "messages": [{"role": "user", "content": SEARCH_Q}],
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]}
    st, d = call("POST", url, h, body, timeout=120)
    if st != 200:
        print(f"статус {st}, ошибка: {d.get('error')}")
        return
    blocks = d.get("content", [])
    searches = sum(1 for b in blocks if b.get("type") == "server_tool_use")
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    urls = sorted(set(re.findall(r"https?://[^\s)\]»]+", json.dumps(blocks, ensure_ascii=False))))
    u = d.get("usage", {})
    print(f"статус 200, поисков: {searches}, ссылок найдено: {len(urls)}, токены вход/выход: {u.get('input_tokens')}/{u.get('output_tokens')}")
    print("ответ:", text.strip()[:600])
    for x in urls[:5]:
        print("  ", x)


def main():
    load_env()
    have = {k: bool(os.environ.get(k)) for k in ["ANTHROPIC_API_KEY", "PROXYAPI_KEY", "YANDEX_API_KEY", "BEGET_AI_API_KEY"]}
    print("Ключи в .env (только наличие):", ", ".join(f"{k}={'есть' if v else 'нет'}" for k, v in have.items()))
    if have["ANTHROPIC_API_KEY"]:
        k = os.environ["ANTHROPIC_API_KEY"]
        openai_compat("Claude API напрямую", "https://api.anthropic.com/v1", k, "sonnet", {"x-api-key": k, "anthropic-version": "2023-06-01"})
        anthropic_search("Claude API напрямую", "https://api.anthropic.com/v1/messages", k)
    if have["PROXYAPI_KEY"]:
        k = os.environ["PROXYAPI_KEY"]
        openai_compat("ProxyAPI", "https://openai.api.proxyapi.ru/v1", k, "sonnet")
        anthropic_search("ProxyAPI", "https://api.proxyapi.ru/anthropic/v1/messages", k)
    if have["YANDEX_API_KEY"] and os.environ.get("YANDEX_FOLDER_ID"):
        openai_compat("Yandex AI Studio", "https://ai.api.cloud.yandex.net/v1", os.environ["YANDEX_API_KEY"], "yandexgpt",
                      {"OpenAI-Project": os.environ["YANDEX_FOLDER_ID"]})
    if have["BEGET_AI_API_KEY"] and os.environ.get("BEGET_AI_BASE_URL"):
        openai_compat("ИИ-шлюз Beget", os.environ["BEGET_AI_BASE_URL"].rstrip("/"), os.environ["BEGET_AI_API_KEY"], "sonnet")


if __name__ == "__main__":
    main()
