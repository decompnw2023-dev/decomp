"""Разбор поля «Пожелания, бюджет» (часто — выдержка из ТЗ заказчика) в требования к станции.

Нейросеть только переводит текст в JSON по схеме; что с этим делать — решает код (calc/search/answer).
Телефоны и e-mail вырезаются до отправки (152-ФЗ). Любой сбой — пустые требования и предупреждение.
"""
from __future__ import annotations

from .search import extract_json

SYSTEM = (
    "Ты разбираешь требования заказчика к компрессорной станции. Ответ — только JSON по схеме. "
    "Бери только то, что прямо написано; не додумывай. Числа — в указанных единицах. "
    "out_of_scope — всё оборудование и работы из текста, кроме компрессоров, ресиверов, осушителей, фильтров, "
    "циклонных сепараторов, маслоотделителей конденсата и контроллера (например: блок-контейнер, обогрев, "
    "пожаротушение, вентиляция, освещение, таль, автоматика здания, ПНР, обучение). "
    "contradictions — взаимоисключающие требования, коротко по-русски (например: класс 0 по маслу, но указан "
    "унос масла в г/ч — признак маслозаполненного компрессора)."
)
SCHEMA = """{"fad_range_m3min": null, "pressure_range_bar": null,
 "receivers": null, "separators_count": null, "dryers_count": null, "oil_free": null,
 "climate": null, "out_of_scope": [], "contradictions": [], "other": []}
Где: fad_range_m3min — [мин, макс] производительность КОМПРЕССОРА, если задана заказчиком;
pressure_range_bar — [мин, макс]; receivers — {"count": число, "total_l": суммарный объём или null};
separators_count / dryers_count — число штук, если указано; oil_free — true, если требуется класс 0 по маслу
или безмасляный компрессор, false — если прямо маслозаполненный; climate — исполнение и диапазон температур
одной строкой; other — прочие требования к самой станции одной строкой каждое."""


def parse_wishes(text: str, llm) -> tuple[dict, list[str]]:
    """Возвращает (требования, предупреждения)."""
    from .revision import scrub
    if not text or not text.strip():
        return {}, []
    try:
        res = llm.complete("podbor_main", [{"role": "system", "content": SYSTEM},
                                           {"role": "user", "content": f"Текст:\n{scrub(text)}\n\nСхема:\n{SCHEMA}"}],
                           max_tokens=1200, temperature=0)
        return normalize(extract_json(res.text)), []
    except Exception as e:  # noqa: BLE001
        return {}, [f"поле «Пожелания» не разобрано ({type(e).__name__}) — требования из него учтите вручную"]


def _num(x):
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _rng(v):
    if isinstance(v, (list, tuple)) and len(v) == 2:
        a, b = _num(v[0]), _num(v[1])
        if a is not None and b is not None and 0 < a <= b:
            return [a, b]
    return None


def _cnt(v):
    n = _num(v)
    return int(n) if n is not None and 0 < n <= 20 and n == int(n) else None


def normalize(d: dict) -> dict:
    """Проверка типов в коде: всё сомнительное — отбрасывается."""
    out = {}
    if (r := _rng(d.get("fad_range_m3min"))):
        out["fad_range_m3min"] = r
    if (r := _rng(d.get("pressure_range_bar"))):
        out["pressure_range_bar"] = r
    rc = d.get("receivers")
    if isinstance(rc, dict) and (c := _cnt(rc.get("count"))):
        tot = _num(rc.get("total_l"))
        out["receivers"] = {"count": c, "total_l": tot if tot and 0 < tot <= 100000 else None}
    for k in ("separators_count", "dryers_count"):
        if (c := _cnt(d.get(k))):
            out[k] = c
    if isinstance(d.get("oil_free"), bool):
        out["oil_free"] = d["oil_free"]
    if isinstance(d.get("climate"), str) and d["climate"].strip():
        out["climate"] = d["climate"].strip()[:200]
    for k in ("out_of_scope", "contradictions", "other"):
        v = [str(x).strip()[:200] for x in (d.get(k) or []) if str(x).strip()]
        if v:
            out[k] = v[:15]
    return out
