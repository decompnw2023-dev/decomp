"""«Калькулятор подбора»: обработка карточки, версии, правки, доступ. Поиск и нейросеть — заглушки."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from kross.service.app import F_COMMENT, F_REVISION, F_TOTAL, F_VERSION, StateStore, handle_podbor, make_handler
from test_podbor_revision import FakeLLM, FakeSearcher


def card(**over):
    item = {"ufCrm18TipZayavki": 1584, "ufCrm18_1789567594004": "TESTBRAND", "ufCrm18Rashod": 10,
            "ufCrm18EdRashoda": 1586, "ufCrm18_1790843888970": 7, "ufCrm18Primenenie": 1600,
            "ufCrm18RezhimRaboty": 1618, "ufCrm18PravkaAgentu": ""}
    item.update(over)
    return item


def test_first_podbor_then_revision(tmp_path):
    store = StateStore(tmp_path)
    r1 = handle_podbor({"item_id": 42, "item": card()}, store, FakeSearcher(), FakeLLM({}))
    assert r1["action"] == "podbor" and r1["version"] == 1
    assert r1["fields"][F_VERSION] == 1 and isinstance(r1["fields"][F_COMMENT], list)
    assert F_REVISION not in r1["fields"]
    assert (tmp_path / "42.json").exists()

    llm = FakeLLM({"params": {"no_reserve": True}})
    r2 = handle_podbor({"item_id": 42, "item": card(ufCrm18PravkaAgentu="убери резерв")}, store, FakeSearcher(), llm)
    assert r2["action"] == "revision" and r2["version"] == 2
    assert r2["text"].startswith("ИЗМЕНЕНО") and r2["fields"][F_REVISION] == ""   # правка очищена


def test_revision_without_previous_runs_new_podbor(tmp_path):
    r = handle_podbor({"item_id": 7, "item": card(ufCrm18PravkaAgentu="давление 9")}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r["action"] == "podbor" and r["version"] == 1


def test_missing_data_questions_no_state(tmp_path):
    r = handle_podbor({"item_id": 8, "item": card(ufCrm18Rashod=None)}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r["action"] == "questions" and "НЕ ХВАТАЕТ ДАННЫХ" in r["text"] and not (tmp_path / "8.json").exists()
    assert F_VERSION not in r["fields"]


def test_parts_request_rejected(tmp_path):
    r = handle_podbor({"item_id": 9, "item": card(ufCrm18TipZayavki=1582)}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r["action"] == "error" and r["fields"] == {}


def test_total_money_format(tmp_path):
    r = handle_podbor({"item_id": 10, "item": card()}, StateStore(tmp_path), FakeSearcher(), FakeLLM({}))
    assert r["fields"][F_TOTAL] == ""          # цен нет → поле пустое, не «0»


@pytest.fixture
def server(tmp_path):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(StateStore(tmp_path), FakeSearcher(), FakeLLM({}), "secret"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post(url, body, token):
    rq = urllib.request.Request(url + "/podbor", data=json.dumps(body).encode(), method="POST",
                                headers={"Content-Type": "application/json", "X-Kross-Token": token})
    return urllib.request.urlopen(rq, timeout=10)


def test_http_requires_token(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(server, {"item_id": 1, "item": card()}, "wrong")
    assert e.value.code == 401


def test_http_ok(server):
    assert json.loads(urllib.request.urlopen(server + "/health").read())["ok"] is True
    out = json.loads(_post(server, {"item_id": 1, "item": card()}, "secret").read())
    assert out["action"] == "podbor"
