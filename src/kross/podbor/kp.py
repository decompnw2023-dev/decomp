"""Черновик КП по подбору оборудования (для генератора документов Битрикс24, шаблон «КП DECOMP_оборудование (агент)»).

Из результата подбора собирает:
- rows — строки вкладки «Товары» карточки (название с характеристиками, количество, «шт», цена 0 — цены ставит менеджер);
- tech — текст раздела «Техническое решение» (для клиента: без ссылок и служебных предупреждений);
- upsell — текст раздела «Рекомендуем дополнительно».
Несколько брендов — все варианты в одном КП, у каждой строки пометка «Вариант <бренд>» (решение владельца 16.12.2026).
Позиции без найденной модели попадают в «Товары» с пометкой «модель уточняется» — менеджер видит, что дозапросить.
"""
from __future__ import annotations

from .answer import ITEMS, BrandCheck, _num, check_brand, dryer_k, upsell
from .calc import CalcResult, EquipmentRequest, _n
from .search import SearchResult

MEASURE = "шт"
NAMES = {  # как позиция называется в КП
    "receiver": "Ресивер воздушный",
    "separator": "Циклонный сепаратор влаги",
    "prefilter": "Фильтр магистральный (предварительной очистки)",
    "dryer": "Осушитель",
    "coalescing_filter": "Фильтр магистральный коалесцентный (тонкой очистки)",
    "carbon_filter": "Фильтр угольный (от паров масла)",
    "oil_water_separator": "Сепаратор масло/вода для конденсата",
    "controller": "Контроллер группового управления",
}


def _comp_name(brand: str, c: dict, calc: CalcResult) -> str:
    kind = "безмасляный винтовой" if calc.oil_free else "винтовой маслозаполненный"
    reg = " с частотным приводом" if str(c.get("regulation")) == "VSD" else ""
    bits = [f"Компрессор {kind}{reg} {brand} {c.get('model')}".replace(f"{brand} {brand}", brand)]
    if _num(c.get("kw")):
        bits.append(f"{_n(_num(c['kw']))} кВт")
    if _num(c.get("fad_m3min")) is not None:
        bits.append(f"{_n(_num(c['fad_m3min']))} м³/мин при {_n(_num(c.get('at_bar')) or float(calc.p_c.value))} бар")
    return ", ".join(bits)


def _item_name(key: str, it: dict | None, calc: CalcResult, room_temp: float | None, comp_fad: float | None) -> str | None:
    base = NAMES[key]
    if key == "dryer":
        kind = "адсорбционный" if (it or {}).get("type") == "adsorption" or ".2." in str(calc.air_class.value) else "рефрижераторный"
        base = f"Осушитель {kind}"
    if it and it.get("model"):
        if key == "dryer" and comp_fad and _num(it.get("flow_m3min")) is not None:
            k, _ = dryer_k(it, room_temp)
            if k and _num(it["flow_m3min"]) * k + 1e-9 < comp_fad:
                return f"{base} (модель уточняется), номинал не менее {_n(round(comp_fad / k, 1))} м³/мин"
        parts = [f"{base} {it['model']}"]
        if key == "receiver" and _num(it.get("volume_l")):
            parts.append(f"{_n(_num(it['volume_l']))} л")
            if _num(it.get("max_bar")):
                parts.append(f"{_n(_num(it['max_bar']))} бар")
        elif _num(it.get("flow_m3min")):
            parts.append(f"{_n(_num(it['flow_m3min']))} м³/мин")
        return ", ".join(parts)
    # модель не найдена
    if key == "receiver":
        return f"{base} {calc.receiver_l.value} л, не менее {calc.p_c.value + 2:g} бар (модель уточняется)"
    if key == "separator":
        return f"{base} (модель уточняется), не менее {_n(comp_fad or float(calc.q_req.value))} м³/мин"
    if key == "dryer" and calc.dryer_min_m3min:
        return f"{base} (модель уточняется), номинал не менее {_n(float(calc.dryer_min_m3min.value))} м³/мин"
    if key in ("prefilter", "coalescing_filter"):
        return f"{base} (модель уточняется), не менее {_n(comp_fad or float(calc.q_req.value))} м³/мин"
    return None


def _rows_for_brand(c: BrandCheck, calc: CalcResult, req: EquipmentRequest, prefix: str) -> list[dict]:
    d = c.data or {}
    comp = d.get("compressor") or {}
    if not comp.get("model"):
        return []
    rows = []
    res = d.get("reserve_compressor") or {}
    same = res.get("model") and res.get("model") == comp.get("model")
    rows.append({"name": prefix + _comp_name(c.brand, comp, calc), "qty": 2 if same else 1})
    if res.get("model") and not same:
        rows.append({"name": prefix + _comp_name(c.brand, res, calc) + " (резервный)", "qty": 1})
    comp_fad = _num(comp.get("fad_m3min"))
    for key, *_ in ITEMS:
        it = d.get(key)
        if key == "oil_water_separator" and calc.oil_free:
            continue
        if key == "separator" and not calc.separators_count and not it:
            continue                       # встроенный — отдельный не нужен
        if key in ("carbon_filter", "controller") and not (it and it.get("model")):
            continue
        if key == "controller" and "встро" in str(it.get("model", "")).lower():
            continue
        name = _item_name(key, it, calc, req.room_temp_c, comp_fad)
        if not name:
            continue
        qty = {"receiver": calc.receivers_count, "separator": max(calc.separators_count, 1),
               "dryer": calc.dryers_count}.get(key, 1)
        rows.append({"name": prefix + name, "qty": qty})
    n_drains = 1 + (1 if res.get("model") else 0) + calc.receivers_count + 1 + \
        sum(1 for k in ("prefilter", "coalescing_filter") if d.get(k))
    rows.append({"name": prefix + "Конденсатоотводчик электронный (количество уточняется по схеме)", "qty": n_drains})
    return rows


def _tech_text(req: EquipmentRequest, calc: CalcResult, checks: list[BrandCheck], brands_ok: list[str]) -> str:
    lines = []
    src = (f"производительность компрессора {_n(calc.fad_range[0])}–{_n(calc.fad_range[1])} м³/мин (по техническому заданию)"
           if calc.fad_range else f"потребность в сжатом воздухе {_n(calc.q_m3min)} м³/мин")
    lines.append(f"Исходные данные: {src}, давление у потребителя {_n(req.pressure_bar)} бар"
                 + (f", режим работы {req.duty}" if req.duty else "")
                 + (f", применение — {req.application.lower()}" if req.application and req.application != "Другое" else "") + ".")
    calc_bits = []
    if not calc.fad_range:
        calc_bits.append(f"производительность компрессора не менее {_n(float(calc.q_req.value))} м³/мин (с запасом {calc.reserve_pct} %)")
    calc_bits.append(f"рабочее давление компрессора {calc.p_c.value:g} бар с учётом потерь в сети")
    red = str(calc.redundancy.value)
    if red.startswith("N+1"):
        calc_bits.append("резервирование N+1 — рабочий и резервный компрессор, станция не останавливается при обслуживании")
    calc_bits.append(f"ресивер{'ы' if calc.receivers_count > 1 else ''} {calc.receivers_count} × {calc.receiver_l.value} л для стабильного давления")
    if calc.air_class:
        calc_bits.append(f"класс качества воздуха по ISO 8573-1: {calc.air_class.value}"
                         + (" — безмасляный воздух" if calc.oil_free else ""))
    lines.append("Решение: " + "; ".join(calc_bits) + ".")
    if len(brands_ok) > 1:
        lines.append(f"Предлагаем варианты на оборудовании {', '.join(brands_ok)} — в таблице ниже позиции сгруппированы по вариантам.")
    lines.append("Монтаж, трубопроводы, электрическое подключение, вентиляция помещения и пусконаладочные работы рассчитываются отдельно.")
    if calc.out_of_scope:
        lines.append("По отдельному запросу: " + "; ".join(calc.out_of_scope) + ".")
    return "\n".join(lines)


def build_kp(req: EquipmentRequest, calc: CalcResult, searches: list[SearchResult]) -> dict | None:
    """Черновик КП или None, если ни у одного бренда нет подобранного компрессора."""
    checks = [check_brand(req, calc, s) for s in searches]
    ok = [c for c in checks if (c.data or {}).get("compressor", {}) and (c.data or {}).get("compressor", {}).get("model")]
    if not ok:
        return None
    multi = len(ok) > 1
    rows = []
    for c in ok:
        rows += _rows_for_brand(c, calc, req, f"Вариант {c.brand}: " if multi else "")
    up = upsell(req, calc, checks)
    return {
        "rows": [{"name": r["name"][:250], "qty": r["qty"], "measure": MEASURE, "price": 0} for r in rows],
        "tech": _tech_text(req, calc, checks, [c.brand for c in ok]),
        "upsell": "\n".join(f"— {u.split(' (')[0]}" for u in up),   # без служебных пометок в скобках
    }
