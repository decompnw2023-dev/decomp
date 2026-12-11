"""Требования из ТЗ заказчика (поле «Пожелания») и вариант «производительность задана заказчиком». Данные вымышленные."""
import json

from kross.podbor.calc import FLOW_PROFILE_FIXED, calculate
from kross.podbor.pipeline import run_podbor
from kross.podbor.search import SearchResult, build_prompt
from kross.podbor.wishes import normalize, parse_wishes
from test_podbor_answer import U, data, req
from test_podbor_revision import FakeLLM, R

TZ = {"fad_range_m3min": [5.2, 7.5], "receivers": {"count": 2, "total_l": 1800}, "separators_count": 2,
      "dryers_count": 1, "oil_free": True, "out_of_scope": ["блок-контейнер", "пожаротушение"],
      "contradictions": ["класс 0 по маслу, но указан унос масла 1,2 г/ч"], "climate": "УХЛ, -60…+40 °C"}


def tz_req(**kw):
    return req(flow=7.5, pressure_bar=9, flow_profile="Постоянный", application="Другое", room_temp_c=40,
               air_class="2.4.0", constraints=dict(TZ), **kw)


def run(r, d):
    return run_podbor(r, None, cached=[SearchResult(brand="TESTBRAND", data=d, step="test")])


def test_fixed_profile_no_margin():
    c = calculate(req(flow=10, flow_profile=FLOW_PROFILE_FIXED))
    assert c.q_req.value == 10 and c.reserve_pct == 0 and c.fad_range == (9.0, 11.0)


def test_range_from_tz_used_and_receivers_split():
    c = calculate(tz_req())
    assert c.q_req.value == 7.5 and c.fad_range == (5.2, 7.5)
    assert c.receivers_count == 2 and c.receiver_l.value == 1000 and c.separators_count == 2
    assert c.oil_free and c.warnings[0].startswith("ПРОТИВОРЕЧИЕ В ТЗ")


def test_prompt_follows_tz():
    r = tz_req()
    pr = build_prompt(r, calculate(r), "TESTBRAND")
    assert "от 5.2 до 7.5" in pr and "больше верхней границы не подходит" in pr
    assert "ресиверы: 2 шт" in pr and "2 шт по ТЗ" in pr and "oil_water_separator = null" in pr and "безмасляный" in pr


def test_answer_follows_tz():
    d = data(fad=9.7, at_bar=10, prices=[])          # модель больше верхней границы ТЗ
    d["separator"] = None
    d["compressor"]["builtin_separator"] = True
    t = run(tz_req(), d).text
    assert "вне диапазона заказчика 5,2–7,5" in t
    assert "Маслоотделитель конденсата: не нужен" in t and "- Маслоотделитель" not in t
    assert "- Ресивер TEST-R2000 — 2 шт" in t and "Циклонный сепаратор — модель подобрать производителю, 2 шт" in t
    assert "агент это НЕ подбирает" in t and "блок-контейнер" in t
    assert "ПРОТИВОРЕЧИЕ В ТЗ" in t and "масло и сепаратор" not in t


def test_dryer_temperature_applied_on_top_of_passport():
    d = data(fad=7.0, at_bar=10, dryer_flow=10, prices=[])
    d["dryer"]["k_total"] = 1.15                     # только на давление
    t = run(tz_req(), d).text                       # 10 × 1,15 × 0,7 = 8,05
    assert "→ 8,05 м³/мин" in t and "× 0,7 на температуру" in t


def test_parse_wishes_scrubs_and_normalizes():
    llm = FakeLLM({**TZ, "receivers": {"count": "2", "total_l": "1800"}, "separators_count": 99, "fad_range_m3min": [7.5, 5.2]})
    cons, warns = parse_wishes("Станция в контейнере, тел. +7 912 345-67-89, a@b.ru", llm)
    assert "345-67-89" not in llm.seen[0] and "a@b.ru" not in llm.seen[0]
    assert cons["receivers"] == {"count": 2, "total_l": 1800.0}
    assert "separators_count" not in cons and "fad_range_m3min" not in cons   # 99 шт и перевёрнутый диапазон отброшены
    assert not warns


def test_parse_wishes_failure_is_warning():
    class Bad:
        def complete(self, *a, **k):
            return R("не JSON")
    cons, warns = parse_wishes("что-то", Bad())
    assert cons == {} and "не разобрано" in warns[0]


def test_pipeline_parses_wishes_once():
    llm = FakeLLM(TZ)
    r = req(wishes="ТЗ: 2 ресивера, контейнер")
    run_podbor(r, None, llm=llm)
    assert r.constraints.get("receivers") and len(llm.seen) == 1
    assert normalize({"oil_free": "да"}) == {}


def test_texts_for_range_and_missing_models():
    d = data(fad=7.3, at_bar=10, prices=[])
    d["receiver"] = {"model": None, "volume_l": 1000, "max_bar": 13, "url": U + "r"}
    d["controller"] = {"model": None, "url": ""}
    t = run(tz_req(), d).text
    assert "Производительность компрессора: 5,2–7,5 м³/мин ✅ (задано заказчиком" in t and "запас 0 %" not in t
    assert "Ресивер: модель не найдена (нужно ≈ 1000 л × 2 шт) — в «Запрос цен»" in t
    assert "- Ресивер — модель подобрать производителю (≥ 1000 л), 2 шт" in t
    assert "Контроллер группы: модель не найдена — в «Запрос цен»" in t
