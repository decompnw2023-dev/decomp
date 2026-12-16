"""«Калькулятор подбора» — внутренний HTTP-сервис для n8n (один workflow «Кросс» на оба модуля).

n8n уже получил карточку смарт-процесса 1056 (crm.item.get) и при «Тип заявки = Оборудование»
отправляет её сюда. Сервис НЕ ходит в Битрикс и не знает его вебхук: он возвращает готовые
значения полей, а записывает их в карточку n8n (как и для запчастей).

  GET  /health                          → {"ok": true}
  POST /podbor  {"item_id": 42, "item": {...поля карточки...}}
       → {"action": "podbor|revision|questions|error", "version": N, "text": "...",
          "fields": {код_поля: значение, ...}, "log": {...для agent_runs...}}

Правка: если поле «Правка для агента» заполнено и для заявки есть прошлый подбор — версия +1;
в ответе поле правки очищается, чтобы повторный запуск робота не применил её второй раз.
Доступ: заголовок X-Kross-Token = KROSS_API_TOKEN из .env; порт наружу не публикуется.
Состояние подбора — JSON-файлы в папке STATE_DIR (том Docker), по одному на заявку.
"""
from __future__ import annotations

import hmac
import json
import os
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kross.bitrix.fields import CFG, request_type, to_equipment_request
from kross.llm.client import AllModelsFailed, LLMClient
from kross.podbor.pipeline import run_podbor
from kross.podbor.calc import calculate
from kross.podbor.kp import build_kp
from kross.podbor.revision import new_state, request_from_state, revise
from kross.podbor.search import SearchResult
from kross.podbor.search import WebSearcher

F_COMMENT = CFG["common"]["agent_comment"]["code"]
F_VERSION = CFG["equipment"]["version"]["code"]
F_TOTAL = CFG["equipment"]["total_rf"]["code"]
F_REVISION = CFG["equipment"]["revision"]["code"]
F_KP_TECH = CFG["equipment"]["kp_tech"]["code"]
F_KP_UPSELL = CFG["equipment"]["kp_upsell"]["code"]


class StateStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, item_id: int) -> Path:
        return self.root / f"{int(item_id)}.json"

    def get(self, item_id: int) -> dict | None:
        p = self._p(item_id)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def put(self, item_id: int, state: dict) -> None:
        tmp = self._p(item_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._p(item_id))


def _fields(parts: list[str], version: int | None, totals: dict[str, float], clear_revision: bool) -> dict:
    f = {F_COMMENT: parts}
    if version is not None:
        f[F_VERSION] = version
    # «Итого» — по первому бренду с подтверждённой суммой (у каждого бренда итог есть и в тексте)
    total = next((v for v in totals.values() if v), None)
    f[F_TOTAL] = f"{round(total)}|RUB" if total else ""
    if clear_revision:
        f[F_REVISION] = ""
    return f


def handle_podbor(body: dict, store: StateStore, searcher, llm) -> dict:
    item_id = int(body["item_id"])
    item = body.get("item") or {}
    t0 = time.time()
    if request_type(item) != "Оборудование":
        return {"action": "error", "text": "Заявка не «Оборудование» — сервис подбора её не обрабатывает", "fields": {}}
    req = to_equipment_request(item)
    prev = store.get(item_id)
    log = {"item_id": item_id, "module": "podbor"}
    try:
        if req.revision and prev:
            new, changes = revise(prev, req.revision, llm, searcher)
            if new is prev:   # правка непонятна — вопрос менеджеру, версия не меняется
                text = "\n".join(changes)
                return {"action": "questions", "version": prev["version"], "text": text,
                        "fields": {F_COMMENT: [text]}, "log": {**log, "sec": round(time.time() - t0)}}
            parts = new.pop("text_parts")
            totals = new.pop("totals_rf", {})
            store.put(item_id, new)
            action, version = "revision", new["version"]
        else:
            res = run_podbor(req, searcher, llm=llm)
            parts, totals, version = res.parts, res.totals_rf, 1
            if res.searches:
                store.put(item_id, new_state(req, res.searches))
                action = "podbor"
            else:   # не хватает данных или «Нужен инженер» — без поиска и без версии
                action, version = "questions", None
        st = store.get(item_id) or {}
        searches = st.get("searches", [])
        kp = None
        if action in ("podbor", "revision") and st:
            r_ = request_from_state(st)
            kp = build_kp(r_, calculate(r_), [SearchResult(**x) for x in searches])
        log.update({"sec": round(time.time() - t0), "action": action, "version": version,
                    "searches": sum(s.get("searches", 0) for s in searches),
                    "tokens_in": sum(s.get("tokens_in", 0) for s in searches),
                    "tokens_out": sum(s.get("tokens_out", 0) for s in searches),
                    "answered_by": ", ".join(sorted({s.get("step") or "—" for s in searches}))})
        fields = _fields(parts, version, totals, clear_revision=bool(req.revision))
        if kp:
            fields[F_KP_TECH] = kp["tech"]
            fields[F_KP_UPSELL] = kp["upsell"]
        return {"action": action, "version": version, "text": "\n\n".join(parts), "fields": fields,
                "kp": {"rows": kp["rows"]} if kp else None, "log": log}
    except AllModelsFailed as e:
        text = f"ОШИБКА: нейросеть не ответила, подбор не выполнен. Повторите позже. ({e})"
        return {"action": "error", "text": text, "fields": {F_COMMENT: [text]}, "log": {**log, "error": str(e)[:500]}}


def make_handler(store: StateStore, searcher, llm, token: str):
    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, obj: dict):
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):   # без тел запросов в журнале (там данные карточки)
            print(f"{self.address_string()} {self.command} {self.path} {args[1] if len(args) > 1 else ''}", flush=True)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not token or not hmac.compare_digest(self.headers.get("X-Kross-Token", ""), token):
                return self._send(401, {"error": "нет доступа"})
            if self.path != "/podbor":
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                self._send(200, handle_podbor(body, store, searcher, llm))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                text = f"ОШИБКА СЕРВИСА ПОДБОРА: {type(e).__name__}. Сообщите администратору."
                self._send(500, {"action": "error", "text": text, "fields": {F_COMMENT: [text]}})
    return H


def main():
    token = os.environ.get("KROSS_API_TOKEN", "")
    if not token:
        raise SystemExit("Не задан KROSS_API_TOKEN — сервис без пароля не запускается")
    store = StateStore(Path(os.environ.get("STATE_DIR", "/data/state")))
    port = int(os.environ.get("PORT", "8000"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(store, WebSearcher(), LLMClient(), token))
    print(f"калькулятор подбора слушает порт {port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
