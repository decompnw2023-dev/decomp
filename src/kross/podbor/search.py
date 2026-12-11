"""Поиск моделей и цен через встроенный веб-поиск Claude (модуль «Подбор», M3, M4, M6).

Нейросеть получает только технические параметры из расчёта (никаких данных клиента — 152-ФЗ)
и возвращает JSON по схеме ниже. Проверка цифр — в validate.py, а не здесь.
Поставщики пробуются по очереди из config/models.yaml → search.steps; без ключа шаг пропускается.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

from .calc import CalcResult, EquipmentRequest

ROOT = Path(__file__).resolve().parents[3]

SCHEMA = """{
  "brand": "бренд",
  "found": true,
  "compressor": {"model": "", "kw": 0, "fad_m3min": 0, "at_bar": 0, "max_bar": 0,
                 "regulation": "VSD|fixed", "cooling": "air|water", "builtin_separator": false, "url": "", "source_year": null},
  "reserve_compressor": null,
  "receiver": {"model": "", "volume_l": 0, "max_bar": 0, "url": ""},
  "separator": {"model": "", "flow_m3min": 0, "url": ""},
  "prefilter": {"model": "", "flow_m3min": 0, "url": ""},
  "dryer": {"model": "", "type": "refrigerated|adsorption", "flow_m3min": 0, "k_total": null, "k_includes_temperature": false, "url": ""},
  "coalescing_filter": {"model": "", "flow_m3min": 0, "url": ""},
  "carbon_filter": null,
  "oil_water_separator": {"model": "", "flow_m3min": 0, "url": ""},
  "controller": null,
  "prices": [{"item": "compressor", "market": "RF|CN", "price": 0, "currency": "RUB|USD|CNY",
              "vat": "с НДС|без НДС|не указано", "terms": "EXW|FOB|", "moq": "", "seller": "",
              "url": "", "on_request": false}],
  "notes": []
}"""

SYSTEM = (
    "Ты помощник инженера по компрессорным станциям. Ищи в интернете только реальные данные. "
    "Не выдумывай модели, цифры, цены и ссылки: не нашёл — ставь null и пиши в notes, что не найдено. "
    "Каждая модель и каждая цена — с полным URL страницы, где она есть. "
    "Цену с соседней мощности не подставляй. Аналог другого производителя — только с пометкой «аналог» в notes. "
    "Оборудование для России: сеть 50 Гц. Бери данные только из каталогов и таблиц для 50 Гц; "
    "каталог на 60 Гц не используй (FAD там другой). "
    "notes — не больше 5 пунктов, каждый короче 200 знаков, только то, что важно менеджеру. "
    "Ответ — только JSON по схеме, без пояснений до и после."
)


def build_prompt(req: EquipmentRequest, calc: CalcResult, brand: str) -> str:
    vsd = str(calc.regulation.value).startswith("VSD")
    n1 = str(calc.redundancy.value).startswith("N+1")
    oil_free = calc.oil_free or (calc.air_class and str(calc.air_class.value).endswith(".0"))
    carbon = calc.air_class and str(calc.air_class.value).endswith(".1")
    aux = ", ".join(req.brands_aux) if req.brands_aux else "тот же бренд, если есть, иначе распространённые в РФ"
    lines = [
        f"Бренд компрессора: {brand}.",
        f"Нужен {'безмасляный' if oil_free else 'маслозаполненный'} винтовой компрессор, "
        f"{'с частотным приводом (VSD)' if vsd else 'с фиксированной скоростью'}.",
        (f"Производительность FAD задана заказчиком: от {calc.fad_range[0]:g} до {calc.fad_range[1]:g} м³/мин при давлении "
         f"{calc.p_c.value:g} бар. Выбери модель, у которой FAD при этом давлении попадает в этот диапазон (ближе к верхней границе); "
         "модель с FAD больше верхней границы не подходит. "
         if calc.fad_range else
         f"Требуемая производительность FAD не меньше {calc.q_req.value} м³/мин при давлении {calc.p_c.value:g} бар; "
         "выбери модель минимальной мощности, у которой FAD при этом давлении ≥ требуемого, запас не больше 40 %. ")
        + "FAD бери из таблицы производителя именно для этого давления (или ближайшего большего).",
    ]
    if n1:
        lines.append("Нужен резерв N+1: в reserve_compressor — такой же или меньший компрессор того же бренда.")
    if not str(calc.redundancy.value).startswith("N+1"):
        lines.append("reserve_compressor = null.")
    lines += [
        f"Допоборудование (бренды: {aux}):",
        (f"- ресиверы: {calc.receivers_count} шт по ≈ {calc.receiver_l.value} л" if calc.receivers_count > 1
         else f"- ресивер ≈ {calc.receiver_l.value} л") + f", рабочее давление ≥ {calc.p_c.value + 2:g} бар;",
        (f"- отдельный циклонный сепаратор ({calc.separators_count} шт по ТЗ заказчика) с номиналом ≥ FAD компрессора — "
         "нужен даже если у компрессора есть встроенный; отметь compressor.builtin_separator, если встроенный есть;"
         if calc.separators_count else
         "- циклонный влагоотделитель — только если у компрессора нет встроенного; если встроенный есть, "
         "compressor.builtin_separator = true и separator = null;"),
        "- предфильтр и коалесцентный фильтр с номиналом ≥ FAD выбранного компрессора;",
    ]
    if calc.dryer_min_m3min:
        k = round(float(calc.q_req.value) / float(calc.dryer_min_m3min.value), 2)
        kind = 'адсорбционный' if calc.air_class and '.2.' in str(calc.air_class.value) else 'рефрижераторный'
        lines.append(f"- осушитель ({kind}; проверь по паспорту, что он действительно {kind}): номинал ≥ FAD выбранного компрессора / {k} "
                     f"(не меньше {calc.dryer_min_m3min.value} м³/мин); если в паспорте есть поправочные коэффициенты для наших условий — "
                     "запиши их произведение в k_total и в k_includes_temperature: true/false — учтена ли в нём поправка на температуру воздуха;")
    if carbon:
        lines.append("- угольный фильтр с номиналом ≥ FAD компрессора;")
    else:
        lines.append("- carbon_filter = null;")
    if oil_free:
        lines.append("- масло-водяной сепаратор конденсата НЕ нужен (безмасляный компрессор): oil_water_separator = null;")
    else:
        lines.append("- масло-водяной сепаратор конденсата по FAD компрессора(ов);")
    lines.append("- контроллер группы компрессоров, если компрессоров два и больше, иначе controller = null.")
    lines += [
        "Цены сейчас не ищи: prices = [] (цены ищутся отдельным запросом).",
        f"Если у бренда {brand} нет подходящей модели — found: false и причина в notes; другой бренд не подставляй.",
        "Схема ответа:",
        SCHEMA,
    ]
    return "\n".join(lines)


PRICE_SCHEMA = """{"prices": [{"item": "compressor", "market": "RF|CN", "price": 0, "currency": "RUB|USD|CNY",
  "vat": "с НДС|без НДС|не указано", "terms": "EXW|FOB|", "moq": "", "seller": "", "url": "", "on_request": false}],
 "notes": []}"""


def build_price_prompt(brand: str, items: dict[str, str]) -> str:
    lst = "\n".join(f"- {k}: {m}" for k, m in items.items())
    return "\n".join([
        f"Найди цены на оборудование (бренд компрессора {brand}). Позиции (ключ: модель):",
        lst,
        "Для каждой позиции — 1–3 цены в РФ (официальные дистрибьюторы, B2B-площадки; рубли, с НДС/без НДС/не указано) "
        "и 1–3 цены в Китае (Alibaba, Made-in-China, 1688, сайты заводов; валюта, EXW/FOB, MOQ). "
        "Только та же модель и то же исполнение (VSD/фикс., давление). "
        "Цена «по запросу» → on_request: true, price: null. Не нашёл — не добавляй запись. item — ключ позиции из списка.",
        "Схема ответа:",
        PRICE_SCHEMA,
    ])


def extract_json(text: str) -> dict:
    """Берёт JSON из ответа модели: от первой «{» до последней «}» (модель иногда добавляет текст)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("в ответе нет JSON")
    return json.loads(m.group(0))


Transport = Callable[[str, dict, dict, float], dict]


def _http(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


@dataclass
class SearchResult:
    brand: str
    data: dict | None
    step: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    searches: int = 0
    attempts: list[dict] = field(default_factory=list)


class WebSearcher:
    def __init__(self, config_path: Path | None = None, transport: Transport | None = None, env: dict | None = None,
                 progress: Callable[[str], None] | None = None):
        self.progress = progress or (lambda msg: None)
        cfg = yaml.safe_load((config_path or ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
        self.cfg = cfg["search"]
        self.env = env if env is not None else os.environ
        self.transport = transport or _http

    def search(self, req: EquipmentRequest, calc: CalcResult, brand: str, prices: bool | None = None) -> SearchResult:
        """Заход 1 — модели оборудования; заход 2 — цены на найденные модели."""
        res = SearchResult(brand=brand, data=None)
        self.progress(f"{brand}: заход 1 — ищу модели оборудования…")
        data = self._ask(res, build_prompt(req, calc, brand), int(self.cfg.get("max_searches_equipment", 12)))
        if data is None:
            return res
        data.setdefault("prices", [])
        res.data = data
        if not data.get("found", True) or not data.get("compressor"):
            return res
        items = {k: v["model"] for k, v in data.items()
                 if isinstance(v, dict) and v.get("model") and k not in ("prices",)}
        if prices is None:
            prices = bool(self.cfg.get("prices_enabled", False))
        if items and prices:
            self.progress(f"{brand}: заход 2 — ищу цены на {len(items)} поз.…")
            pr = self._ask(res, build_price_prompt(brand, items), int(self.cfg.get("max_searches_prices", 10)))
            if pr:
                data["prices"] = (data.get("prices") or []) + (pr.get("prices") or [])
                data["notes"] = (data.get("notes") or []) + [f"цены: {n}" for n in (pr.get("notes") or [])]
        return res

    def _ask(self, res: SearchResult, prompt: str, max_uses: int) -> dict | None:
        payload_base = {
            "max_tokens": int(self.cfg.get("max_tokens", 8000)),
            "system": SYSTEM,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": max_uses}],
        }
        for step in self.cfg["steps"]:
            key = self.env.get(step["api_key_env"]) or ""
            if not key:
                res.attempts.append({"step": step["name"], "error": "нет ключа"})
                continue
            headers = {"x-api-key": key, "Authorization": f"Bearer {key}",
                       "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
            self.progress(f"  запрос к {step['name']} (до {int(self.cfg.get('timeout_sec', 240))} с)")
            try:
                out = self.transport(step["url"], headers, {**payload_base, "model": step["model"]},
                                     float(self.cfg.get("timeout_sec", 240)))
                text = "\n".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
                data = extract_json(text)
                u = out.get("usage", {})
                res.tokens_in += u.get("input_tokens", 0)
                res.tokens_out += u.get("output_tokens", 0)
                res.searches += (u.get("server_tool_use") or {}).get("web_search_requests", 0)
                res.step = step["name"]
                return data
            except Exception as e:  # noqa: BLE001 — любой сбой → следующий шаг
                res.attempts.append({"step": step["name"], "error": f"{type(e).__name__}: {str(e)[:200]}"})
                self.progress(f"  не получилось: {type(e).__name__} — пробую следующего поставщика")
        return None
