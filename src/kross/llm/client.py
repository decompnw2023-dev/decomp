"""Клиент нейросетей: несколько поставщиков с OpenAI-совместимым API и цепочки моделей.

Шаг цепочки — «поставщик/модель» из config/models.yaml. При ошибке, таймауте или пустом
ответе запрос уходит следующему шагу; шаги поставщиков без ключа в .env пропускаются.
Возвращает, кто ответил, токены и стоимость в рублях — для журнала agent_runs.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parents[3]


@dataclass
class LLMResult:
    step: str            # поставщик/модель, который ответил
    provider: str
    model: str
    text: str
    tokens_in: int
    tokens_out: int
    cost_rub: float | None
    attempts: list[dict] = field(default_factory=list)   # [{step, error}] неудачные попытки и пропуски


class AllModelsFailed(RuntimeError):
    def __init__(self, attempts: list[dict]):
        super().__init__("ни один шаг цепочки не ответил: " + "; ".join(f"{a['step']}: {a['error']}" for a in attempts))
        self.attempts = attempts


Transport = Callable[[str, dict, dict, float], dict]


def _http_transport(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class LLMClient:
    def __init__(self, config_path: Path | None = None, transport: Transport | None = None, env: dict | None = None):
        self.cfg = yaml.safe_load((config_path or ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
        self.env = env if env is not None else os.environ
        d = self.cfg.get("defaults", {})
        self.timeout = float(d.get("timeout_sec", 90))
        self.retries = int(d.get("max_retries_per_step", 1))
        self.transport = transport or _http_transport

    def chain(self, name: str) -> list[str]:
        return list(self.cfg["chains"][name])

    def _provider(self, name: str) -> tuple[str, dict] | None:
        """(base_url, headers) или None, если ключа нет."""
        p = self.cfg["providers"][name]
        key = self.env.get(p["api_key_env"]) or ""
        base = p.get("base_url") or self.env.get(p.get("base_url_env", ""), "")
        if not key or not base:
            return None
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if p.get("folder_env"):
            folder = self.env.get(p["folder_env"]) or ""
            if not folder:
                return None
            headers["OpenAI-Project"] = folder
        return base.rstrip("/"), headers

    def _model_id(self, provider: str, model: str) -> str:
        if provider == "yandex":
            return f"gpt://{self.env.get(self.cfg['providers']['yandex']['folder_env'], '')}/{model}"
        return model

    def cost(self, step: str, tokens_in: int, tokens_out: int) -> float | None:
        m = self.cfg["models"].get(step, {})
        if m.get("price_in") is None or m.get("price_out") is None:
            return None
        return round((tokens_in * m["price_in"] + tokens_out * m["price_out"]) / 1_000_000, 4)

    def complete(self, chain: str, messages: list[dict], max_tokens: int = 4000, temperature: float = 0.2) -> LLMResult:
        attempts: list[dict] = []
        for step in self.chain(chain):
            provider, model = step.split("/", 1)
            conn = self._provider(provider)
            if conn is None:
                attempts.append({"step": step, "error": "нет ключа в .env — пропущен"})
                continue
            base, headers = conn
            for _ in range(self.retries + 1):
                payload = {"model": self._model_id(provider, model), "messages": messages,
                           "max_tokens": max_tokens, "temperature": temperature}
                try:
                    data = self.transport(f"{base}/chat/completions", headers, payload, self.timeout)
                    text = data["choices"][0]["message"]["content"] or ""
                    if not text.strip():
                        raise ValueError("пустой ответ")
                    usage = data.get("usage") or {}
                    tin, tout = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
                    return LLMResult(step, provider, model, text, tin, tout, self.cost(step, tin, tout), attempts)
                except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, json.JSONDecodeError) as e:
                    attempts.append({"step": step, "error": type(e).__name__ + ": " + str(e)[:200]})
        raise AllModelsFailed(attempts)
