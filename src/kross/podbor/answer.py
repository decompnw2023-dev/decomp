"""Проверка найденного и сборка ответа «Подбор» в формате п.5 промпта (простой текст).

Правила данных: ✅ — есть полный URL источника (дата обращения = дата подбора);
≈ — оценка по формуле или позиция без ссылки; — нет данных. Цена без URL не показывается.
Итог считается только по ценам РФ в рублях со ссылкой.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .calc import CalcResult, EquipmentRequest, _n, dryer_k_total, DEFAULT_ROOM_TEMP_C
from .search import SearchResult

MAX_PART = 4000
MAX_NOTES = 6

# позиции станции: ключ JSON → (название в ответе, параметр, единица)
ITEMS = [
    ("receiver", "Ресивер", "volume_l", "л"),
    ("separator", "Влагоотделитель", "flow_m3min", "м³/мин"),
    ("prefilter", "Предфильтр", "flow_m3min", "м³/мин"),
    ("dryer", "Осушитель", "flow_m3min", "м³/мин"),
    ("coalescing_filter", "Коалесцентный фильтр", "flow_m3min", "м³/мин"),
    ("carbon_filter", "Угольный фильтр", "flow_m3min", "м³/мин"),
    ("oil_water_separator", "Маслоотделитель", "flow_m3min", "м³/мин"),
    ("controller", "Контроллер группы", None, ""),
]
PRICE_NAMES = {"compressor": "Компрессор", "reserve_compressor": "Резервный компрессор",
               **{k: name for k, name, _, _ in ITEMS}}


def _url_ok(u) -> bool:
    return isinstance(u, str) and u.startswith(("http://", "https://")) and len(u) > 12


def _num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def dryer_k(dryer: dict, temp: float | None) -> tuple[float | None, str]:
    """Итоговый коэффициент осушителя: паспортный (давление и пр.) × поправка на температуру, если паспортный её не учёл."""
    tk = dryer_k_total(temp if temp is not None else DEFAULT_ROOM_TEMP_C)
    kt = _num(dryer.get("k_total"))
    if kt and dryer.get("k_includes_temperature"):
        return kt, f"K={_n(kt)} по паспорту"
    if kt and tk:
        return kt * tk, f"K={_n(kt)} по паспорту × {_n(tk)} на температуру"
    if kt:
        return kt, f"K={_n(kt)} по паспорту, без поправки на температуру — уточнить"
    return tk, "K ≈ оценка по температуре, уточнить по паспорту"


def _label(item: dict | None) -> str:
    """✅ только если есть и модель, и ссылка на источник."""
    return "✅" if item and item.get("model") and _url_ok(item.get("url")) else "≈"


def _is_60hz(url) -> bool:
    u = (url or "").lower().replace("_", "-")
    return "60hz" in u or "60-hz" in u


@dataclass
class BrandCheck:
    brand: str
    data: dict | None
    warnings: list[str] = field(default_factory=list)
    prices_rf: dict[str, list[dict]] = field(default_factory=dict)
    prices_cn: dict[str, list[dict]] = field(default_factory=dict)
    total_rf: float = 0.0
    no_price: list[str] = field(default_factory=list)


def check_brand(req: EquipmentRequest, calc: CalcResult, sr: SearchResult) -> BrandCheck:
    """Инженерная проверка найденного (критерии приёмки 1, 3, 5 промпта)."""
    bc = BrandCheck(sr.brand, sr.data)
    d = sr.data
    if not d:
        bc.warnings.append(f"{sr.brand}: поиск не дал результата ({'; '.join(a['error'] for a in sr.attempts) or 'нет ответа'})")
        return bc
    if not d.get("found", True) or not d.get("compressor"):
        bc.warnings.append(f"{sr.brand}: подходящей модели не найдено. " + " ".join(d.get("notes") or []))
        return bc

    q_req, p_c = float(calc.q_req.value), float(calc.p_c.value)
    comp = d["compressor"]
    fad, at_bar = _num(comp.get("fad_m3min")), _num(comp.get("at_bar"))
    if fad is None:
        bc.warnings.append(f"{sr.brand}: у компрессора {comp.get('model')} не найден FAD — проверить по каталогу")
    else:
        if at_bar is not None and at_bar + 1e-9 < p_c:
            bc.warnings.append(f"{sr.brand}: FAD {comp.get('model')} указан при {_n(at_bar)} бар, а нужно {_n(p_c)} бар — при {_n(p_c)} бар он будет меньше")
        if calc.fad_range:
            lo, hi = calc.fad_range
            if not (lo - 1e-9 <= fad <= hi + 1e-9):
                bc.warnings.append(f"{sr.brand}: FAD {comp.get('model')} {_n(fad)} м³/мин вне диапазона заказчика {_n(lo)}–{_n(hi)} м³/мин — модель не подходит под ТЗ")
        elif fad + 1e-9 < q_req:
            bc.warnings.append(f"{sr.brand}: FAD {comp.get('model')} {_n(fad)} м³/мин меньше требуемого {_n(q_req)} м³/мин — модель не подходит")
        elif fad > q_req * 1.4:
            bc.warnings.append(f"{sr.brand}: запас по FAD {round((fad / q_req - 1) * 100)} % больше 40 % — проверить модель меньше")
        mx = _num(comp.get("max_bar"))
        if mx is not None and mx + 1e-9 < p_c:
            bc.warnings.append(f"{sr.brand}: макс. давление {comp.get('model')} {_n(mx)} бар ниже нужных {_n(p_c)} бар")
    for key in ("compressor", "reserve_compressor"):
        if d.get(key) and _is_60hz(d[key].get("url")):
            bc.warnings.append(f"{sr.brand}: данные {d[key].get('model')} взяты из каталога на 60 Гц — в РФ сеть 50 Гц, FAD проверить по каталогу 50 Гц")
            break
    if not _url_ok(comp.get("url")):
        bc.warnings.append(f"{sr.brand}: у компрессора нет ссылки на источник — данные ≈, проверить")
    if comp.get("source_year") and int(comp["source_year"]) < date.today().year - 2:
        bc.warnings.append(f"{sr.brand}: данные компрессора из источника {comp['source_year']} года — уточнить актуальность")
    if str(calc.redundancy.value).startswith("N+1") and not d.get("reserve_compressor"):
        bc.warnings.append(f"{sr.brand}: нужен резерв N+1, но резервный компрессор не найден")

    base_fad = fad or q_req
    temp = req.room_temp_c if req.room_temp_c is not None else DEFAULT_ROOM_TEMP_C
    dryer = d.get("dryer")
    if dryer:
        k, _ = dryer_k(dryer, temp)
        flow = _num(dryer.get("flow_m3min"))
        if k and flow is not None and flow * k + 1e-9 < base_fad:
            bc.warnings.append(f"{sr.brand}: осушитель {dryer.get('model')} с поправкой {_n(flow)} × {_n(k)} = {_n(flow * k)} м³/мин меньше FAD компрессора {_n(base_fad)}")
    for key in ("separator", "prefilter", "coalescing_filter", "carbon_filter"):
        it = d.get(key)
        flow = _num(it.get("flow_m3min")) if it else None
        if flow is not None and flow + 1e-9 < base_fad:
            bc.warnings.append(f"{sr.brand}: {PRICE_NAMES[key].lower()} {it.get('model')} {_n(flow)} м³/мин меньше FAD {_n(base_fad)}")
    rec = d.get("receiver")
    if rec and _num(rec.get("max_bar")) is not None and _num(rec["max_bar"]) + 1e-9 < p_c + 2:
        bc.warnings.append(f"{sr.brand}: рабочее давление ресивера {_n(_num(rec['max_bar']))} бар меньше {_n(p_c + 2)} бар")

    # цены: без URL — не показываем; итог — только РФ, рубли, со ссылкой, не «по запросу»
    for p in d.get("prices") or []:
        if not _url_ok(p.get("url")):
            continue
        bucket = bc.prices_rf if p.get("market") == "RF" else bc.prices_cn
        bucket.setdefault(p.get("item"), []).append(p)
    station = ["compressor"] + (["reserve_compressor"] if d.get("reserve_compressor") else []) + \
              [k for k, *_ in ITEMS if d.get(k)]
    for key in station:
        rub = [_num(p.get("price")) for p in bc.prices_rf.get(key, [])
               if not p.get("on_request") and (p.get("currency") or "RUB") == "RUB" and _num(p.get("price"))]
        if rub:
            bc.total_rf += min(rub)
        else:
            bc.no_price.append(PRICE_NAMES[key])
    return bc


def _item_line(name: str, it: dict | None, param: str | None, unit: str, extra: str = "") -> str:
    if not it:
        return f"{name}: — нет данных"
    val = _num(it.get(param)) if param else None
    if not it.get("model"):
        val = _num(it.get(param)) if param else None
        return f"{name}: модель не найдена" + (f" (нужно ≈ {_n(val)} {unit}{extra})" if val is not None else (f" ({extra.strip()})" if extra.strip() else "")) + " — в «Запрос цен»"
    parts = [str(it.get("model") or "модель не указана")]
    if val is not None:
        parts.append(f"{_n(val)} {unit}")
    if it.get("max_bar"):
        parts.append(f"{_n(_num(it['max_bar']))} бар")
    url = it.get("url") if _url_ok(it.get("url")) else "без ссылки, проверить"
    return f"{name}: {', '.join(parts)}{extra} {_label(it)} {url}"


def _comp_line(name: str, c: dict, p_c: float) -> str:
    fad = _num(c.get("fad_m3min"))
    at = _num(c.get("at_bar")) or p_c
    bits = [str(c.get("model")), f"{_n(_num(c['kw']))} кВт" if _num(c.get("kw")) else "кВт — нет данных",
            f"FAD {_n(fad)} м³/мин при {_n(at)} бар" if fad is not None else "FAD — нет данных"]
    if c.get("regulation"):
        bits.append("VSD" if c["regulation"] == "VSD" else "фикс. скорость")
    if c.get("cooling"):
        bits.append("воздушное охл." if c["cooling"] == "air" else "водяное охл.")
    url = c.get("url") if _url_ok(c.get("url")) else "без ссылки, проверить"
    return f"{name}: {', '.join(bits)} {_label(c)} {url}"


def _price(p: dict, cn: bool) -> str:
    if p.get("on_request"):
        val = "по запросу"
    else:
        v = _num(p.get("price"))
        val = f"{v:,.0f}".replace(",", " ") + (" ₽" if (p.get("currency") or "RUB") == "RUB" else f" {p.get('currency')}") if v else "— нет данных"
    if cn:
        extra = ", ".join(x for x in (p.get("terms"), f"MOQ {p['moq']}" if p.get("moq") else "") if x)
    else:
        extra = ", ".join(x for x in (p.get("vat") or "не указано", p.get("seller")) if x)
    return f"{val}{', ' + extra if extra else ''}, {p['url']}"


def request_list(d: dict, room_temp_c: float | None = None, calc: CalcResult | None = None) -> list[str]:
    """Позиции станции для запроса цены у производителя: модель и количество (без данных клиента).
    Осушитель, который с поправкой меньше FAD компрессора, не предлагается — вместо него требование к номиналу."""
    out = []
    small_dryer_need = None
    comp_fad = _num((d.get("compressor") or {}).get("fad_m3min"))
    dr = d.get("dryer") or {}
    if comp_fad and _num(dr.get("flow_m3min")) is not None:
        k, _ = dryer_k(dr, room_temp_c)
        if k and _num(dr["flow_m3min"]) * k + 1e-9 < comp_fad:
            small_dryer_need = comp_fad / k
    comp = d.get("compressor") or {}
    if comp.get("model"):
        n = 2 if (d.get("reserve_compressor") or {}).get("model") == comp.get("model") else 1
        out.append(f"- Компрессор {comp['model']} — {n} шт")
        res = d.get("reserve_compressor") or {}
        if res.get("model") and n == 1:
            out.append(f"- Компрессор {res['model']} (резерв) — 1 шт")
    for key, name, param, unit in ITEMS:
        it = d.get(key)
        if key == "dryer" and small_dryer_need:
            out.append(f"- Осушитель — подобрать производителю на ≥ {_n(round(small_dryer_need, 1))} м³/мин номинала "
                       f"({it.get('model')} маловат)")
            continue
        if it and it.get("model") and re.search(r"встро", str(it.get("model")) + " " + str(it.get("note") or ""), re.I):
            continue   # встроенное в компрессор отдельно не заказывается (например, контроллер Neuron)
        qty = 1
        if calc is not None:
            if key == "receiver":
                qty = calc.receivers_count
            elif key == "separator" and calc.separators_count:
                qty = calc.separators_count
            elif key == "dryer":
                qty = calc.dryers_count
            elif key == "oil_water_separator" and calc.oil_free:
                continue
        if it and it.get("model"):
            out.append(f"- {name} {it['model']} — {qty} шт")
        elif key == "separator" and calc is not None and calc.separators_count:
            out.append(f"- Циклонный сепаратор — модель подобрать производителю, {qty} шт (по ТЗ)")
        elif key == "separator" and comp.get("builtin_separator"):
            continue
        elif it is not None or key in ("receiver", "dryer", "prefilter", "coalescing_filter"):
            if key in ("carbon_filter", "controller") and not it:
                continue
            out.append(f"- {name} — модель подобрать производителю" + (f" (≥ {_n(_num(it.get(param)))} {unit})" if it and param and _num(it.get(param)) else "")
                       + (f", {qty} шт" if qty > 1 else ""))
    return out


def upsell(req: EquipmentRequest, calc: CalcResult, checks: list[BrandCheck]) -> list[str]:
    n1 = str(calc.redundancy.value).startswith("N+1")
    kw = max((_num((c.data or {}).get("compressor", {}).get("kw")) or 0) for c in checks) if checks else 0
    out = []
    if n1:
        out.append("Контроллер группы — равномерная наработка компрессоров и автоматический ввод резерва, меньше расход энергии")
    if req.duty == "24/7" and kw >= 37:
        out.append("Рекуперация тепла — большую часть тепла компрессора можно направить в отопление или горячую воду (долю уточнить по паспорту модели)")
    out.append("Система мониторинга — давление, температура и аварии видны удалённо, меньше простоев")
    out.append("Комплект ТО на первый год — фильтры и расходники под рукой, плановое обслуживание без ожидания поставки"
               if calc.oil_free else
               "Комплект ТО на первый год — фильтры, масло и сепаратор под рукой, плановое обслуживание без ожидания поставки")
    if str(calc.redundancy.value).startswith("N, вариант"):
        out.append("Резервный компрессор — при работе в 2 смены страхует от остановки производства при поломке")
    return out[:5]


def render(req: EquipmentRequest, calc: CalcResult, searches: list[SearchResult], version: int = 1,
           today: date | None = None) -> tuple[list[str], dict[str, float]]:
    """Текст ответа (одна или несколько частей ≤ 4000 знаков) и итог РФ по подтверждённым ценам для каждого бренда."""
    today = today or date.today()
    if calc.questions:
        return ["НЕ ХВАТАЕТ ДАННЫХ ДЛЯ ПОДБОРА\n" + "\n".join(f"- {q}" for q in calc.questions[:4])], {}
    if calc.stop_reason:
        return [f"Нужен инженер: {calc.stop_reason}"], {}

    checks = [check_brand(req, calc, s) for s in searches]
    if searches and all(s.data is None for s in searches):
        errs = "; ".join(f"{s.brand}: " + ", ".join(a["error"] for a in s.attempts) for s in searches)
        return [f"ОШИБКА ПОИСКА: подбор не выполнен по техническим причинам ({errs}). Повторите позже; если повторяется — сообщите администратору."], {}
    if checks and all(not c.data or not c.data.get("found", True) or not c.data.get("compressor") for c in checks):
        reasons = "; ".join(c.warnings[0] for c in checks if c.warnings)
        return [f"Нужен инженер: ни у одного из названных брендов нет подходящей модели ({reasons})"], {}

    p_c = float(calc.p_c.value)
    head = [f"ПОДБОР: {req.application or 'применение не указано'}, {_n(calc.q_m3min)} м³/мин, "
            f"{_n(req.pressure_bar)} бар у потребителя, {req.duty or 'режим не указан'}",
            f"Версия {version}", "",
            "РАСЧЁТ",
            (f"Производительность компрессора: {_n(calc.fad_range[0])}–{_n(calc.fad_range[1])} м³/мин ✅ ({calc.q_req.basis})"
             if calc.fad_range else
             f"Требуемый FAD: {_n(float(calc.q_req.value))} м³/мин ≈ (запас {calc.reserve_pct} %)"),
            f"Давление компрессора: {_n(p_c)} бар ≈ ({calc.p_c.basis})",
            f"Регулирование: {calc.regulation.value} — {calc.regulation.basis}",
            f"Резерв: {calc.redundancy.value} — {calc.redundancy.basis}",
            f"Ресивер: {calc.receiver_l.value} л ≈ ({calc.receiver_l.basis})"]
    if calc.dryer_min_m3min:
        head.append(f"Осушитель не меньше: {_n(float(calc.dryer_min_m3min.value))} м³/мин ≈ ({calc.dryer_min_m3min.basis})")
    head.append(f"Класс воздуха: {calc.air_class.value} {calc.air_class.label} ({calc.air_class.basis})")
    head.append("Допущения: " + ("; ".join(calc.assumptions) if calc.assumptions else "нет"))

    variants, prices = [], []
    for c in checks:
        d = c.data
        if not d or not d.get("found", True) or not d.get("compressor"):
            variants.append(f"\nВАРИАНТ {c.brand}\nПодходящей модели не найдено — см. ВНИМАНИЕ")
            continue
        v = [f"\nВАРИАНТ {c.brand}", _comp_line("Компрессор", d["compressor"], p_c)]
        if d.get("reserve_compressor"):
            v.append(_comp_line("Резерв", d["reserve_compressor"], p_c))
        for key, name, param, unit in ITEMS:
            if key == "carbon_filter" and not d.get(key):
                continue
            if key == "controller" and not d.get(key):
                continue
            if key == "oil_water_separator" and calc.oil_free:
                v.append("Маслоотделитель конденсата: не нужен — компрессор безмасляный")
                continue
            if key == "separator" and calc.separators_count and not d.get(key):
                v.append(f"Циклонный сепаратор: {calc.separators_count} шт по ТЗ — модель не найдена, в «Запрос цен»")
                continue
            if key == "separator" and not d.get(key) and (d.get("compressor") or {}).get("builtin_separator"):
                v.append("Влагоотделитель: встроен в компрессор, отдельный не нужен")
                continue
            extra = ""
            if key == "dryer" and d.get(key):
                flow = _num(d[key].get("flow_m3min"))
                kk, klabel = dryer_k(d[key], req.room_temp_c)
                if flow is not None and kk:
                    need = _num(d["compressor"].get("fad_m3min"))
                    extra = f" с поправками → {_n(flow * kk)} м³/мин" + (f" (нужно ≥ {_n(need)})" if need else "") + f", {klabel}"
            if key == "receiver" and calc.receivers_count > 1:
                extra += f" × {calc.receivers_count} шт"
            elif key == "separator" and calc.separators_count > 1 and d.get(key):
                extra += f" × {calc.separators_count} шт"
            v.append(_item_line(name, d.get(key), param, unit, extra))
        conds = 1 + (1 if d.get("reserve_compressor") else 0) + 1 + 1 + sum(1 for k in ("prefilter", "coalescing_filter", "carbon_filter") if d.get(k))
        v.append(f"Конденсатоотводчики: {conds} шт ≈ (компрессоры, если нет встроенных, ресивер, осушитель, фильтры)")
        variants.append("\n".join(v))

        if not (d.get("prices") or []):
            pr = [f"\nЦЕНЫ {c.brand}: поиск цен в интернете выключен или ничего не нашёл — цены по запросу производителю"]
            pr.append(f"\nЗАПРОС ЦЕН {c.brand} (скопировать в запрос производителю)")
            pr += request_list(d, req.room_temp_c, calc)
            prices.append("\n".join(pr))
            continue
        pr = [f"\nЦЕНЫ {c.brand} — ориентир рынка из интернета, дата обращения {today:%d.%m.%Y}; точная цена — по запросу производителю"]
        keys = ["compressor"] + (["reserve_compressor"] if d.get("reserve_compressor") else []) + [k for k, *_ in ITEMS if d.get(k)]
        for key in keys:
            rf = c.prices_rf.get(key, [])
            cn = c.prices_cn.get(key, [])
            rf_s = " ; ".join(_price(p, False) for p in rf[:3]) or "— нет данных"
            cn_s = " ; ".join(_price(p, True) for p in cn[:3]) or "— нет данных"
            pr.append(f"{PRICE_NAMES[key]}: РФ {rf_s} | Китай {cn_s}")
        total = (f"{c.total_rf:,.0f}".replace(",", " ") + " ₽ ✅ (по минимальной цене со ссылкой)") if c.total_rf else "— нет подтверждённых цен"
        pr.append(f"Итого подтверждённое РФ: {total}. Без цены: {len(c.no_price)} поз."
                  f"{' (' + ', '.join(c.no_price) + ')' if c.no_price else ''}. Монтаж, обвязка, вентиляция не учтены.")
        pr.append(f"\nЗАПРОС ЦЕН {c.brand} (скопировать в запрос производителю)")
        pr += request_list(d, req.room_temp_c, calc)
        prices.append("\n".join(pr))

    up = upsell(req, calc, checks)
    tail = ["\nДОПРОДАЖА"] + [f"- {u}" for u in up]
    warn = list(calc.warnings)
    for c in checks:
        warn += c.warnings
        notes = (c.data or {}).get("notes") or []
        warn += [f"{c.brand}: {n if len(n) <= 250 else n[:247] + '…'}" for n in notes[:MAX_NOTES]]
        if len(notes) > MAX_NOTES:
            warn.append(f"{c.brand}: ещё {len(notes) - MAX_NOTES} примеч. поиска — в сохранённом JSON")
    if calc.out_of_scope:
        warn.append("по ТЗ нужно ещё — агент это НЕ подбирает, учесть отдельно: " + "; ".join(calc.out_of_scope))
    warn.append("монтаж, трубопроводы, электрику и вентиляцию нужно учесть отдельно — агент их не оценивает")
    warn.append("цифры моделей и цены взяты из интернета на дату подбора — перед КП проверить по ссылкам")
    tail += ["\nВНИМАНИЕ"] + [f"- {w}" for w in warn]

    full = "\n".join(head + variants + prices + tail)
    total_all = {c.brand: c.total_rf for c in checks if c.data and c.data.get("compressor")}
    if len(full) <= MAX_PART:
        return [full], total_all
    parts = []
    for block in ("\n".join(head + variants), "\n".join(prices).lstrip("\n"), "\n".join(tail).lstrip("\n")):
        parts += _chunks(block, MAX_PART - 20)
    return [f"Часть {i}/{len(parts)}\n{p}" for i, p in enumerate(parts, 1)], total_all


def _chunks(text: str, limit: int) -> list[str]:
    """Режет текст по строкам на куски не длиннее limit (строку длиннее limit — по символам)."""
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + 1 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return [c for c in out if c.strip()]
