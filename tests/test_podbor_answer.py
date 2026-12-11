"""Сборка ответа «Подбор»: проверки из критериев приёмки промпта. Данные вымышленные (TEST-…, example.com)."""
from datetime import date

from kross.podbor.calc import EquipmentRequest, calculate
from kross.podbor.pipeline import run_podbor
from kross.podbor.search import SearchResult, WebSearcher, build_prompt, extract_json

U = "https://example.com/"


def req(**kw):
    base = dict(brands=["TESTBRAND"], flow=10, flow_unit="м³/мин", pressure_bar=7, flow_profile="Пиковый",
                application="Пневмоинструмент и сборка", duty="24/7")
    base.update(kw)
    return EquipmentRequest(**base)


def data(fad=12.5, at_bar=8, dryer_flow=17, prices=None, **over):
    d = {
        "brand": "TESTBRAND", "found": True,
        "compressor": {"model": "TEST-75V", "kw": 75, "fad_m3min": fad, "at_bar": at_bar, "max_bar": 10,
                       "regulation": "VSD", "cooling": "air", "url": U + "c"},
        "reserve_compressor": {"model": "TEST-75V", "kw": 75, "fad_m3min": fad, "at_bar": at_bar, "url": U + "c"},
        "receiver": {"model": "TEST-R2000", "volume_l": 2000, "max_bar": 11, "url": U + "r"},
        "separator": {"model": "TEST-S", "flow_m3min": 15, "url": U + "s"},
        "prefilter": {"model": "TEST-P", "flow_m3min": 15, "url": ""},
        "dryer": {"model": "TEST-D", "type": "refrigerated", "flow_m3min": dryer_flow, "k_total": None, "url": U + "d"},
        "coalescing_filter": {"model": "TEST-C", "flow_m3min": 15, "url": U + "f"},
        "carbon_filter": None,
        "oil_water_separator": {"model": "TEST-O", "flow_m3min": 20, "url": U + "o"},
        "controller": {"model": "TEST-CTRL", "url": U + "k"},
        "prices": prices if prices is not None else [
            {"item": "compressor", "market": "RF", "price": 3000000, "currency": "RUB", "vat": "с НДС", "url": U + "p1"},
            {"item": "compressor", "market": "RF", "price": 2800000, "currency": "RUB", "vat": "без НДС", "url": U + "p2"},
            {"item": "compressor", "market": "CN", "price": 15000, "currency": "USD", "terms": "FOB", "url": U + "p3"},
            {"item": "dryer", "market": "RF", "price": 400000, "currency": "RUB", "url": ""},          # без URL — не считать
            {"item": "receiver", "market": "RF", "price": None, "on_request": True, "url": U + "p4"},  # по запросу
        ],
        "notes": [],
    }
    d.update(over)
    return d


def run(r, d):
    return run_podbor(r, None, cached=[SearchResult(brand="TESTBRAND", data=d, step="test")])


def test_full_answer_structure():
    res = run(req(), data())
    t = res.text
    for block in ("ПОДБОР:", "Версия 1", "РАСЧЁТ", "ВАРИАНТ TESTBRAND", "ЦЕНЫ TESTBRAND", "ДОПРОДАЖА", "ВНИМАНИЕ"):
        assert block in t
    assert "**" not in t and "|---" not in t           # без markdown
    assert "Резерв: TEST-75V" in t                      # 24/7 → N+1


def test_totals_only_confirmed_rf_rub():
    res = run(req(), data())
    assert res.totals_rf["TESTBRAND"] == 2800000        # минимальная РФ цена со ссылкой; осушитель без URL не считается
    assert "по запросу" in res.text
    assert "400 000" not in res.text                     # цена без URL не показывается


def test_fad_below_required_warns():
    res = run(req(), data(fad=11.0))                     # Q_req = 12 при запасе 20 %
    assert "меньше требуемого" in res.text


def test_fad_at_lower_pressure_warns():
    res = run(req(), data(at_bar=7))                     # p_c = 8
    assert "указан при 7 бар" in res.text


def test_oversized_compressor_warns():
    res = run(req(), data(fad=20))
    assert "больше 40 %" in res.text


def test_dryer_with_correction_checked():
    res = run(req(), data(dryer_flow=14))                # 14 × 0,8 = 11,2 < 12,5
    assert "осушитель TEST-D" in res.text


def test_item_without_url_marked_approx():
    t = run(req(), data()).text
    assert "Предфильтр: TEST-P, 15 м³/мин ≈ без ссылки, проверить" in t


def test_missing_data_questions_no_search():
    res = run_podbor(req(brands=[], flow=None), None)
    assert res.parts[0].startswith("НЕ ХВАТАЕТ ДАННЫХ")
    assert res.searches == []


def test_stop_high_pressure():
    res = run_podbor(req(pressure_bar=20), None)
    assert res.text.startswith("Нужен инженер")


def test_no_brand_has_model_goes_to_engineer():
    res = run(req(), {"brand": "TESTBRAND", "found": False, "notes": ["нет модели на 10 м³/мин"]})
    assert res.text.startswith("Нужен инженер")


def test_long_answer_split():
    many = [{"item": "compressor", "market": "RF", "price": 1000 + i, "currency": "RUB", "seller": "x" * 300,
             "url": U + str(i)} for i in range(3)] * 1
    d = data(prices=many, notes=["примечание " + "y" * 200 for _ in range(15)])
    res = run(req(), d)
    assert len(res.parts) > 1 and all(len(p) <= 4000 for p in res.parts)


def test_prompt_has_no_client_data_and_key_numbers():
    r = req(wishes="Иванов, +7 900 000-00-00")
    c = calculate(r)
    pr = build_prompt(r, c, "TESTBRAND")
    assert "Иванов" not in pr and "+7" not in pr
    assert "12.0" in pr or "12 " in pr
    assert "8 бар" in pr


def test_extract_json_with_text_around():
    assert extract_json('Вот:\n{"a": 1}\nготово') == {"a": 1}


def test_searcher_falls_back_and_skips_missing_key(tmp_path):
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append(url)
        if "anthropic.com" in url:
            raise TimeoutError("таймаут")
        return {"content": [{"type": "text", "text": '{"brand":"TESTBRAND","found":false}'}],
                "usage": {"input_tokens": 10, "output_tokens": 5, "server_tool_use": {"web_search_requests": 2}}}

    s = WebSearcher(transport=transport, env={"ANTHROPIC_API_KEY": "k1", "PROXYAPI_KEY": "k2"})
    r = req()
    out = s.search(r, calculate(r), "TESTBRAND")
    assert out.step.startswith("proxyapi") and out.searches == 2 and len(calls) == 2

    s2 = WebSearcher(transport=transport, env={"PROXYAPI_KEY": "k2"})
    out2 = s2.search(r, calculate(r), "TESTBRAND")
    assert out2.attempts[0]["error"] == "нет ключа"


def test_60hz_catalog_warns():
    d = data()
    d["compressor"]["url"] = "https://example.com/eg-series-11-75-60hz.pdf"
    assert "60 Гц" in run(req(), d).text


def test_item_without_model_not_confirmed():
    d = data()
    d["controller"] = {"model": None, "url": U + "k"}
    assert "Контроллер группы: модель не найдена — в «Запрос цен»" in run(req(), d).text


def test_zero_total_not_shown_as_confirmed():
    only_request = [{"item": "receiver", "market": "RF", "price": None, "on_request": True, "url": U + "p4"}]
    t = run(req(), data(prices=only_request)).text
    assert "Итого подтверждённое РФ: — нет подтверждённых цен" in t


def test_notes_limited():
    t = run(req(), data(notes=[f"примечание {i}" for i in range(12)])).text
    assert "примечание 5" in t and "примечание 6" not in t and "ещё 6 примеч." in t


def test_two_passes_equipment_then_prices():
    import json as _j
    prompts = []

    def transport(url, headers, payload, timeout):
        prompts.append(payload["messages"][0]["content"])
        if len(prompts) == 1:
            body = data(prices=[])
        else:
            body = {"prices": [{"item": "compressor", "market": "RF", "price": 2500000, "currency": "RUB", "url": U + "x"}],
                    "notes": ["нашёл одну цену"]}
        return {"content": [{"type": "text", "text": _j.dumps(body)}],
                "usage": {"input_tokens": 100, "output_tokens": 10, "server_tool_use": {"web_search_requests": 3}}}

    s = WebSearcher(transport=transport, env={"ANTHROPIC_API_KEY": "k"})
    r = req()
    res = run_podbor(r, s, prices=True)
    assert len(prompts) == 2 and "TEST-75V" in prompts[1] and "Цены сейчас не ищи" in prompts[0]
    assert res.totals_rf["TESTBRAND"] == 2500000
    assert res.searches[0].searches == 6 and res.searches[0].tokens_in == 200


def test_request_list_for_manufacturer():
    d = data()
    d["dryer"] = None
    t = run(req(), d).text
    assert "ЗАПРОС ЦЕН TESTBRAND" in t
    assert "- Компрессор TEST-75V — 2 шт" in t
    assert "- Осушитель — модель подобрать производителю" in t
    assert "ориентир рынка" in t


def test_search_failure_is_technical_not_engineer():
    res = run_podbor(req(), None, cached=[SearchResult(brand="TESTBRAND", data=None, attempts=[{"step": "x", "error": "нет ключа"}])])
    assert res.text.startswith("ОШИБКА ПОИСКА") and "Нужен инженер" not in res.text


def test_dryer_prompt_uses_compressor_fad():
    r = req()
    pr = build_prompt(r, calculate(r), "TESTBRAND")
    assert "FAD выбранного компрессора / 0.8" in pr


def test_prices_off_by_default_one_pass():
    import json as _j
    prompts = []

    def transport(url, headers, payload, timeout):
        prompts.append(1)
        return {"content": [{"type": "text", "text": _j.dumps(data(prices=[]))}], "usage": {}}

    res = run_podbor(req(), WebSearcher(transport=transport, env={"ANTHROPIC_API_KEY": "k"}))
    assert len(prompts) == 1
    assert "цены по запросу производителю" in res.text and "ЗАПРОС ЦЕН TESTBRAND" in res.text


def test_small_dryer_not_in_request_list():
    t = run(req(), data(dryer_flow=14, prices=[])).text   # 14 × 0,8 = 11,2 < 12,5
    assert "- Осушитель — подобрать производителю на ≥ 15,6 м³/мин номинала (TEST-D маловат)" in t
    assert "- Осушитель TEST-D — 1 шт" not in t


def test_builtin_separator_skips_cyclone():
    d = data(prices=[])
    d["compressor"]["builtin_separator"] = True
    d["separator"] = None
    t = run(req(), d).text
    assert "Влагоотделитель: встроен в компрессор, отдельный не нужен" in t
    assert "- Влагоотделитель" not in t
    r = req()
    assert "builtin_separator = true" in build_prompt(r, calculate(r), "TESTBRAND")


def test_builtin_controller_not_in_request_list():
    d = data(prices=[])
    d["controller"] = {"model": "TEST Neuron (встроен в компрессор)", "url": U + "k"}
    t = run(req(), d).text
    assert "Контроллер группы: TEST Neuron" in t and "- Контроллер группы TEST Neuron" not in t
