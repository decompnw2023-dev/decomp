"""Клиент нейросетей: OpenAI-совместимый API (ИИ-шлюз Beget) с цепочкой моделей.

При ошибке или таймауте запрос уходит следующей модели цепочки из config/models.yaml.
Возвращает, какая модель ответила, токены и стоимость в рублях — для журнала agent_runs.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parents[3]


@dataclass
class LLMResult:
    model: str
    text: str
    tokens_in: int
    tokens_out: int
    cost_rub: float
    attempts: list[dict] = field(default_factory=list)   # [{model, error}] неудачные попытки


class AllModelsFailed(RuntimeError):
    def __init__(self, attempts: list[dict]):
        super().__init__("ни одна модель цепочки не ответила: " + "; ".join(f"{a['model']}: {a['error']}" for a in attempts))
        self.attempts = attempts


Transport = Callable[[str, dict, dict, float], dict]


def _http_transport(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class LLMClient:
    def __init__(self, config_path: Path | None = None, transport: Transport | None = None, env: dict | None = None):
        cfg = yaml.safe_load((config_path or ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
        self.cfg = cfg
        env = env if env is not None else os.environ
        gw = cfg["gateway"]
        self.base_url = (env.get(gw["base_url_env"]) or "").rstrip("/")
        self.api_key = env.get(gw["api_key_env"]) or ""
        self.timeout = float(gw.get("timeout_sec", 90))
        self.retries = int(gw.get("max_retries_per_model", 1))
        self.transport = transport or _http_transport

    def chain(self, name: str) -> list[str]:
        return list(self.cfg["chains"][name])

    def cost(self, model: str, tokens_in: int, tokens_out: int) -> float:
        m = self.cfg["models"].get(model, {})
        return round((tokens_in * m.get("price_in", 0) + tokens_out * m.get("price_out", 0)) / 1_000_000, 4)

    def complete(self, chain: str, messages: list[dict], max_tokens: int = 4000, temperature: float = 0.2) -> LLMResult:
        if not self.base_url or not self.api_key:
            raise RuntimeError("не заданы адрес и ключ ИИ-шлюза (см. .env.example)")
        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        attempts: list[dict] = []
        for model in self.chain(chain):
            for _ in range(self.retries + 1):
                payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
                try:
                    data = self.transport(url, headers, payload, self.timeout)
                    text = data["choices"][0]["message"]["content"] or ""
                    if not text.strip():
                        raise ValueError("пустой ответ")
                    usage = data.get("usage") or {}
                    tin, tout = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
                    return LLMResult(model, text, tin, tout, self.cost(model, tin, tout), attempts)
                except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, json.JSONDecodeError) as e:
                    attempts.append({"model": model, "error": type(e).__name__ + ": " + str(e)[:200]})
                    time.sleep(0)  # точка для паузы между попытками, если понадобится
        raise AllModelsFailed(attempts)
