"""Режим правок «Подбор» (M7 промпта): правка менеджера → версия N+1.

1. Нейросеть разбирает текст правки в действия (JSON) — без персональных данных (телефоны и e-mail вырезаются).
2. Код применяет действия буквально: параметры, замена/удаление позиций, бренды.
3. Пересчитывается только затронутое: при смене расхода/давления/режима — новый поиск компрессора бренда;
   при замене позиции — поиск только этой позиции; остальное переносится без изменений.
4. Ответ начинается с блока ИЗМЕНЕНО, дальше полный подбор (render).
Состояние подбора — словарь (в CLI — JSON-файл, на сервере — таблица в Postgres).
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, fields

from .answer import ITEMS, PRICE_NAMES, render
from .calc import CalcResult, EquipmentRequest, calculate
from .search import SearchResult, WebSearcher, extract_json

ITEM_KEYS = ["compressor", "reserve_compressor"] + [k for k, *_ in ITEMS]
PARAM_KEYS = ["flow", "flow_unit", "pressure_bar", "flow_profile", "application", "duty",
              "room_temp_c", "air_class", "need_reserve", "no_reserve"]
RECALC_KEYS = {"flow", "flow_unit", "pressure_bar", "flow_profile", "duty", "application", "air_class",
               "need_reserve", "no_reserve", "room_temp_c"}

PARSE_SYSTEM = (
    "Ты разбираешь правку менеджера к подбору компрессорной станции в действия. "
    "Ответ — только JSON по схеме, без пояснений. Ничего не додумывай: только то, что написано в правке. "
    "Ключи позиций: " + ", ".join(f"{k} ({PRICE_NAMES[k]})" for k in ITEM_KEYS) + ". "
    "Единицы расхода: м³/мин, м³/ч, л/мин, л/с. Режим: «1 смена», «2 смены», «24/7». "
    "Характер расхода: «Постоянный», «Пиковый». «Убери резерв» → params.no_reserve = true; "
    "«добавь резерв» → params.need_reserve = true, params.no_reserve = false. "
    "Если правка непонятна — заполни unclear коротким вопросом менеджеру."
)
PARSE_SCHEMA = """{"params": {"flow": null, "flow_unit": null, "pressure_bar": null, "flow_profile": null,
  "application": null, "duty": null, "room_temp_c": null, "air_class": null, "need_reserve": null, "no_reserve": null},
 "add_brands": [], "remove_brands": [],
 "replace": [{"brand": null, "item": "dryer", "requirement": "что именно нужно, словами менеджера"}],
 "remove": [{"brand": null, "item": "controller"}],
 "unclear": ""}"""

_PII = [re.compile(r"\+?\d[\d\s\-()]{9,}\d"), re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")]


def scrub(text: str) -> str:
    """Вырезает телефоны и e-mail (152-ФЗ) перед отправкой во внешнюю нейросеть."""
    for rx in _PII:
        text = rx.sub("[удалено]", text)
    return text


def parse_revision(text: str, llm, state: dict) -> dict:
    """Текст правки → действия. llm — LLMClient (цепочка podbor_main)."""
    brands = [s["brand"] for s in state["searches"]]
    msg = (f"Текущий подбор: бренды {', '.join(brands)}; параметры: "
           + json.dumps({k: state["request"].get(k) for k in PARAM_KEYS}, ensure_ascii=False)
           + f"\nПравка менеджера: {scrub(text)}\nСхема ответа:\n{PARSE_SCHEMA}")
    res = llm.complete("podbor_main", [{"role": "system", "content": PARSE_SYSTEM},
                                        {"role": "user", "content": msg}], max_tokens=1500, temperature=0)
    ops = extract_json(res.text)
    ops.setdefault("params", {})
    for k in ("add_brands", "remove_brands", "replace", "remove"):
        ops.setdefault(k, [])
    ops.setdefault("unclear", "")
    return ops


def _item_prompt(req: EquipmentRequest, calc: CalcResult, brand: str, item: str, requirement: str, comp: dict) -> str:
    return "\n".join([
        f"Станция: компрессор {comp.get('model')} бренда {brand}, FAD {comp.get('fad_m3min')} м³/мин при {calc.p_c.value:g} бар.",
        f"Найди замену позиции «{PRICE_NAMES[item]}». Требование менеджера: {requirement}.",
        f"Номинал по воздуху — не меньше FAD компрессора (для осушителя — FAD / поправочный коэффициент). "
        f"Бренды допоборудования: {', '.join(req.brands_aux) or brand + ' или распространённые в РФ'}.",
        'Ответ — JSON: {"item": {"model": "", "type": "", "flow_m3min": 0, "volume_l": 0, "max_bar": 0, '
        '"k_total": null, "url": ""}, "notes": []}. Не нашёл — "item": null и причина в notes.',
    ])


def _fits(comp: dict | None, calc: CalcResult) -> bool:
    """Подходит ли уже выбранный компрессор под новый расчёт (FAD ≥ Q_req, запас ≤ 40 %, давление)."""
    if not comp:
        return False
    try:
        fad, at = float(comp.get("fad_m3min")), float(comp.get("at_bar") or calc.p_c.value)
    except (TypeError, ValueError):
        return False
    q = float(calc.q_req.value)
    return at + 1e-9 >= float(calc.p_c.value) and q - 1e-9 <= fad <= q * 1.4


def apply_revision(state: dict, ops: dict, searcher: WebSearcher | None) -> tuple[dict, list[str]]:
    """Применяет действия к состоянию. Возвращает новое состояние и список изменений для блока ИЗМЕНЕНО."""
    new = copy.deepcopy(state)
    changes: list[str] = []
    rq = new["request"]

    # 1. параметры
    for k, v in (ops.get("params") or {}).items():
        if k in PARAM_KEYS and v is not None and rq.get(k) != v:
            changes.append(f"{k}: {rq.get(k)} → {v}")
            rq[k] = v
    if rq.get("need_reserve") and rq.get("no_reserve") and (ops.get("params") or {}).get("need_reserve"):
        rq["no_reserve"] = False
    req = request_from_state(new)
    calc = calculate(req)
    recalc = any(c.split(":")[0] in RECALC_KEYS for c in changes)

    # 2. бренды
    for b in ops.get("remove_brands") or []:
        before = len(new["searches"])
        new["searches"] = [s for s in new["searches"] if s["brand"].lower() != str(b).lower()]
        if len(new["searches"]) < before:
            req.brands = [x for x in req.brands if x.lower() != str(b).lower()]
            changes.append(f"убран бренд {b}")
    for b in ops.get("add_brands") or []:
        if any(s["brand"].lower() == str(b).lower() for s in new["searches"]):
            continue
        req.brands.append(b)
        if calc.ok and searcher:
            new["searches"].append(asdict(searcher.search(req, calc, b)))
        changes.append(f"добавлен бренд {b}")
    rq["brands"] = req.brands

    if not calc.ok:
        new["version"] = state["version"] + 1
        return new, changes

    # 3. пересчёт: компрессор ищется заново, только если прежний не подходит под новый расчёт
    for s in new["searches"]:
        d = s.get("data") or {}
        need_reserve = str(calc.redundancy.value).startswith("N+1")
        if recalc and not _fits(d.get("compressor"), calc) and searcher:
            fresh = searcher.search(req, calc, s["brand"])
            s.update(asdict(fresh))
            changes.append(f"{s['brand']}: подбор заново — прежний компрессор не подходит под новые параметры")
            continue
        if not need_reserve and d.get("reserve_compressor"):
            d["reserve_compressor"] = None
            changes.append(f"{s['brand']}: резервный компрессор убран")
        elif need_reserve and not d.get("reserve_compressor") and d.get("compressor"):
            d["reserve_compressor"] = copy.deepcopy(d["compressor"])
            changes.append(f"{s['brand']}: добавлен резервный компрессор {d['compressor'].get('model')}")

    # 4. удаление позиций — буквально
    for r in ops.get("remove") or []:
        item = r.get("item")
        if item not in ITEM_KEYS:
            continue
        for s in new["searches"]:
            if r.get("brand") and s["brand"].lower() != str(r["brand"]).lower():
                continue
            d = s.get("data") or {}
            if d.get(item):
                d[item] = None
                d.setdefault("removed", []).append(item)
                changes.append(f"{s['brand']}: убрано «{PRICE_NAMES[item]}» по просьбе менеджера")

    # 5. замена позиций — поиск только этой позиции
    for r in ops.get("replace") or []:
        item = r.get("item")
        if item not in ITEM_KEYS or item in ("compressor", "reserve_compressor"):
            if item in ("compressor", "reserve_compressor"):
                for s in new["searches"]:
                    if (not r.get("brand") or s["brand"].lower() == str(r["brand"]).lower()) and searcher:
                        s.update(asdict(searcher.search(req, calc, s["brand"])))
                        changes.append(f"{s['brand']}: компрессор подобран заново ({r.get('requirement')})")
            continue
        for s in new["searches"]:
            if r.get("brand") and s["brand"].lower() != str(r["brand"]).lower():
                continue
            d = s.get("data") or {}
            old = (d.get(item) or {}).get("model")
            found = None
            if searcher:
                tmp = SearchResult(brand=s["brand"], data=None)
                ans = searcher._ask(tmp, _item_prompt(req, calc, s["brand"], item, r.get("requirement") or "", d.get("compressor") or {}), 6)
                s["tokens_in"] = s.get("tokens_in", 0) + tmp.tokens_in
                s["tokens_out"] = s.get("tokens_out", 0) + tmp.tokens_out
                s["searches"] = s.get("searches", 0) + tmp.searches
                found = (ans or {}).get("item")
                d.setdefault("notes", [])
                d["notes"] = [f"замена: {n}" for n in (ans or {}).get("notes") or []] + d["notes"]   # свежие — первыми
            if found and found.get("model"):
                if old:   # примечания про заменённую модель устарели
                    d["notes"] = [n for n in d.get("notes", []) if old not in n or n.startswith("замена:")]
                d[item] = found
                changes.append(f"{s['brand']}: «{PRICE_NAMES[item]}» {old or '—'} → {found['model']} ({r.get('requirement')})")
            else:
                changes.append(f"{s['brand']}: замену «{PRICE_NAMES[item]}» ({r.get('requirement')}) найти не удалось — оставлено {old or '—'}")

    new["version"] = state["version"] + 1
    return new, changes


def revise(state: dict, text: str, llm, searcher: WebSearcher | None) -> tuple[dict, list[str]]:
    """Полный цикл правки: разбор → применение → текст версии N+1 (с блоком ИЗМЕНЕНО)."""
    ops = parse_revision(text, llm, state)
    if ops.get("unclear") and not any(ops.get(k) for k in ("add_brands", "remove_brands", "replace", "remove")) \
            and not any(v is not None for v in ops["params"].values()):
        return state, [f"НЕ ПОНЯЛ ПРАВКУ: {ops['unclear']}"]
    new, changes = apply_revision(state, ops, searcher)
    new.setdefault("history", []).append({"version": new["version"], "revision": scrub(text), "changes": changes})
    req = request_from_state(new)
    calc = calculate(req)
    searches = [SearchResult(**s) for s in new["searches"]]
    parts, totals = render(req, calc, searches, version=new["version"])
    head = "ИЗМЕНЕНО\n" + ("\n".join(f"- {c}" for c in changes) if changes else "- ничего не изменилось: правка не затронула подбор")
    # «буквально, но с предупреждением»: удалённые позиции, ломающие схему
    warn = []
    for s in new["searches"]:
        for item in (s.get("data") or {}).get("removed", []):
            if item in ("dryer", "prefilter", "coalescing_filter"):
                warn.append(f"{s['brand']}: без «{PRICE_NAMES[item]}» класс воздуха {calc.air_class.value} не обеспечивается")
            if item == "controller" and str(calc.redundancy.value).startswith("N+1"):
                warn.append(f"{s['brand']}: без контроллера группы резерв не включится автоматически")
    if warn:
        head += "\nВНИМАНИЕ ПО ПРАВКЕ\n" + "\n".join(f"- {w}" for w in warn)
    new["text_parts"] = [head + "\n\n" + parts[0]] + parts[1:]
    new["totals_rf"] = totals
    return new, changes


def request_from_state(state: dict) -> EquipmentRequest:
    rq = state["request"]
    return EquipmentRequest(**{f.name: rq[f.name] for f in fields(EquipmentRequest) if f.name in rq})


def new_state(req: EquipmentRequest, searches: list[SearchResult], version: int = 1) -> dict:
    return {"version": version, "request": asdict(req), "searches": [asdict(s) for s in searches], "history": []}
