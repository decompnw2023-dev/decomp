"""Черновик КП для генератора документов Битрикса. Данные вымышленные (TEST-…, example.com)."""
from kross.podbor.calc import calculate
from kross.podbor.kp import build_kp
from kross.podbor.search import SearchResult
from kross.service.app import F_KP_TECH, F_KP_UPSELL, StateStore, handle_podbor
from test_podbor_answer import U, data, req
from test_podbor_revision import FakeLLM, FakeSearcher
from test_podbor_tz import tz_req
from test_service import card


def kp_for(r, *datas):
    return build_kp(r, calculate(r), [SearchResult(brand=f"B{i}", data=d, step="t") for i, d in enumerate(datas)])


def test_rows_single_brand():
    kp = kp_for(req(), data(prices=[]))
    names = [x["name"] for x in kp["rows"]]
    assert names[0].startswith("Компрессор винтовой маслозаполненный с частотным приводом B0 TEST-75V, 75 кВт, 12,5 м³/мин при 8 бар")
    assert kp["rows"][0]["qty"] == 2 and all(x["price"] == 0 and x["measure"] == "шт" for x in kp["rows"])
    assert any(n.startswith("Ресивер воздушный TEST-R2000, 2000 л") for n in names)
    assert any("Контроллер группового управления TEST-CTRL" in n for n in names)
    assert not any("Вариант" in n for n in names)


def test_two_brands_marked_variants():
    kp = kp_for(req(), data(prices=[]), data(prices=[]))
    assert all(x["name"].startswith(("Вариант B0:", "Вариант B1:")) for x in kp["rows"])
    assert "варианты на оборудовании B0, B1" in kp["tech"]


def test_tz_oil_free_rows_and_texts():
    d = data(fad=7.3, at_bar=10, prices=[])
    d["separator"] = None
    d["receiver"] = {"model": None}
    kp = kp_for(tz_req(), d)
    names = [x["name"] for x in kp["rows"]]
    assert names[0].startswith("Компрессор безмасляный винтовой")
    assert not any("масло/вода" in n for n in names)
    rec = [x for x in kp["rows"] if x["name"].startswith("Ресивер")][0]
    assert rec["qty"] == 2 and "1000 л" in rec["name"] and "уточняется" in rec["name"]
    sep = [x for x in kp["rows"] if x["name"].startswith("Циклонный")][0]
    assert sep["qty"] == 2
    t = kp["tech"]
    assert "5,2–7,5 м³/мин (по техническому заданию)" in t and "безмасляный воздух" in t and "блок-контейнер" in t
    assert "http" not in t and "ПРОТИВОРЕЧИЕ" not in t           # для клиента — без ссылок и служебного
    assert "(долю уточнить" not in kp["upsell"] and kp["upsell"].startswith("— ")


def test_undersized_dryer_goes_as_requirement():
    kp = kp_for(req(), data(dryer_flow=14, prices=[]))
    dr = [x["name"] for x in kp["rows"] if x["name"].startswith("Осушитель")][0]
    assert "модель уточняется" in dr and "не менее 15,6" in dr


def test_no_compressor_no_kp():
    assert kp_for(req(), {"brand": "B0", "found": False}) is None


def test_service_returns_kp(tmp_path):
    r = handle_podbor({"item_id": 5, "item": card()}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r["kp"]["rows"] and r["fields"][F_KP_TECH].startswith("Исходные данные") and r["fields"][F_KP_UPSELL]
    r2 = handle_podbor({"item_id": 6, "item": card(ufCrm18Rashod=None)}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r2["kp"] is None and F_KP_TECH not in r2["fields"]
