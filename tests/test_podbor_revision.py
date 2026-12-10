"""Режим правок «Подбор» (M7). Нейросеть и поиск подменены заглушками; данные вымышленные."""
import json
from dataclasses import dataclass

from kross.podbor.revision import apply_revision, new_state, revise, scrub
from kross.podbor.search import SearchResult
from test_podbor_answer import data, req


@dataclass
class R:
    text: str


class FakeLLM:
    def __init__(self, ops):
        self.ops, self.seen = ops, []

    def complete(self, chain, messages, **kw):
        self.seen.append(messages[-1]["content"])
        return R(json.dumps(self.ops, ensure_ascii=False))


class FakeSearcher:
    """Полный поиск возвращает компрессор под нужный FAD; поиск позиции — адсорбционный осушитель."""
    def __init__(self):
        self.full, self.items = 0, 0

    def search(self, rq, calc, brand, prices=None):
        self.full += 1
        d = data(fad=round(float(calc.q_req.value) * 1.1, 2), at_bar=calc.p_c.value, dryer_flow=40, prices=[])
        d["compressor"]["model"] = f"TEST-NEW-{self.full}"
        return SearchResult(brand=brand, data=d, step="fake")

    def _ask(self, res, prompt, max_uses):
        self.items += 1
        return {"item": {"model": "TEST-ADS", "type": "adsorption", "flow_m3min": 20, "url": "https://example.com/ads"},
                "notes": []}


def state():
    return new_state(req(), [SearchResult(brand="TESTBRAND", data=data(prices=[]), step="fake")])


def test_replace_dryer_only_that_item():
    s0 = state()
    llm = FakeLLM({"params": {}, "replace": [{"item": "dryer", "requirement": "адсорбционный"}]})
    fs = FakeSearcher()
    s1, ch = revise(s0, "замени осушитель на адсорбционный", llm, fs)
    assert s1["version"] == 2 and fs.full == 0 and fs.items == 1
    t = "\n".join(s1["text_parts"])
    assert t.startswith("ИЗМЕНЕНО") and "TEST-D → TEST-ADS" in t and "Версия 2" in t
    assert s1["searches"][0]["data"]["compressor"]["model"] == "TEST-75V"   # остальное без изменений


def test_remove_reserve_literally_with_warning():
    llm = FakeLLM({"params": {"no_reserve": True}})
    s1, ch = revise(state(), "убери резерв", llm, FakeSearcher())
    t = "\n".join(s1["text_parts"])
    assert any("резервный компрессор убран" in c for c in ch)
    assert "Резерв: TEST-75V" not in t and "24/7 без резервного" in t


def test_pressure_change_researches_compressor_if_not_fits():
    fs = FakeSearcher()
    s1, ch = revise(state(), "давление 9 бар", FakeLLM({"params": {"pressure_bar": 9}}), fs)   # p_c 10 > at_bar 8
    assert fs.full == 1 and "TEST-NEW-1" in "\n".join(s1["text_parts"])


def test_small_flow_change_keeps_compressor_if_fits():
    fs = FakeSearcher()
    s1, ch = revise(state(), "расход 10,2", FakeLLM({"params": {"flow": 10.2}}), fs)   # Q_req 12,24 ≤ 12,5 ≤ ×1,4
    assert fs.full == 0 and s1["searches"][0]["data"]["compressor"]["model"] == "TEST-75V"


def test_add_brand_searches_only_new():
    fs = FakeSearcher()
    s1, ch = revise(state(), "добавь Denair", FakeLLM({"params": {}, "add_brands": ["Denair"]}), fs)
    assert fs.full == 1 and [x["brand"] for x in s1["searches"]] == ["TESTBRAND", "Denair"]
    assert "ВАРИАНТ Denair" in "\n".join(s1["text_parts"])


def test_remove_controller_warns():
    s1, ch = revise(state(), "убери контроллер", FakeLLM({"params": {}, "remove": [{"item": "controller"}]}), FakeSearcher())
    assert "резерв не включится автоматически" in s1["text_parts"][0]


def test_unclear_asks_back_and_keeps_version():
    s0 = state()
    s1, ch = revise(s0, "сделай получше", FakeLLM({"params": {}, "unclear": "Что именно поменять?"}), FakeSearcher())
    assert s1["version"] == 1 and ch[0].startswith("НЕ ПОНЯЛ ПРАВКУ")


def test_pii_scrubbed_before_llm():
    llm = FakeLLM({"params": {"pressure_bar": 7}})
    revise(state(), "клиент просил, тел +7 (900) 123-45-67, mail a@b.ru", llm, FakeSearcher())
    assert "123-45-67" not in llm.seen[0] and "a@b.ru" not in llm.seen[0]
    assert scrub("x@y.com 89001234567") == "[удалено] [удалено]"


def test_replacement_drops_stale_notes_and_puts_new_first():
    s0 = state()
    s0["searches"][0]["data"]["notes"] = ["Осушитель TEST-D маловат", "другое примечание"]
    s1, _ = revise(s0, "замени осушитель", FakeLLM({"params": {}, "replace": [{"item": "dryer", "requirement": "больше"}]}), FakeSearcher())
    notes = s1["searches"][0]["data"]["notes"]
    assert "Осушитель TEST-D маловат" not in notes and notes[-1] == "другое примечание"


def test_dryer_line_shows_requirement():
    from test_podbor_answer import run
    t = run(req(), data(prices=[])).text
    assert "(нужно ≥ 12,5)" in t
