"""Добавляет в workflow n8n «Кросс» ветку «Оборудование» (один workflow на оба модуля).

  py scripts\\add_podbor_branch.py legacy\\n8n\\kross-identification-v13.sanitized.json legacy\\n8n\\kross-v14.sanitized.json

Что меняется:
- после «Получить данные заявки» — развилка «Оборудование?» (поле «Тип заявки» = 1584);
  «нет» → дальше всё как было (запчасти), «да» → новая ветка;
- ветка: «Подбор оборудования» (HTTP к сервису http://podbor:8000/podbor, до 15 минут)
  → «Запись подбора в Bitrix24» (crm.item.update тем же вебхуком) → «Журнал подбора» → agent_runs;
- в «Настройки — API и вебхук» добавлен kross_api_token (заглушка __KROSS_API_TOKEN__);
- вебхук отвечает Битриксу сразу (подбор идёт минуты, робот не должен ждать);
- запросы ветки запчастей к Claude идут через адрес из настройки anthropic_url (по умолчанию ProxyAPI:
  с российского сервера api.anthropic.com не отвечает); ключ — ключ ProxyAPI в anthropic_api_key;
  модель — claude-sonnet-5-5 (проверена 10.12.2026 через ProxyAPI).
Существующие узлы запчастей не меняются. Секретов скрипт не добавляет — только заглушки.
"""
from __future__ import annotations

import copy
import json
import sys
import uuid

EQUIP_ID = "1584"          # «Тип заявки» = Оборудование (config/bitrix_fields.yaml)
F_TYPE = "ufCrm18TipZayavki"
SERVICE_URL = "http://podbor:8000/podbor"
ANTHROPIC_URL = "https://api.proxyapi.ru/anthropic/v1/messages"
CLAUDE_MODEL = "claude-sonnet-5-5"


def node(name, typ, ver, pos, params, **extra):
    return {"parameters": params, "id": str(uuid.uuid4()), "name": name, "type": typ,
            "typeVersion": ver, "position": pos, **extra}


def main(src: str, dst: str) -> None:
    w = json.load(open(src, encoding="utf-8"))
    names = {n["name"] for n in w["nodes"]}
    if "Оборудование?" in names:
        sys.exit("Ветка уже есть в этом файле — ничего не меняю.")
    N = {n["name"]: n for n in w["nodes"]}
    get = N["Получить данные заявки"]
    x, y = get["position"]

    # 1. токен в настройках
    st = N["Настройки — API и вебхук"]["parameters"]["assignments"]["assignments"]
    if not any(a["name"] == "kross_api_token" for a in st):
        st.append({"id": str(uuid.uuid4()), "name": "kross_api_token", "type": "string", "value": "__KROSS_API_TOKEN__"})

    if not any(a["name"] == "anthropic_url" for a in st):
        st.append({"id": str(uuid.uuid4()), "name": "anthropic_url", "type": "string", "value": ANTHROPIC_URL})
    for a in st:
        if a["name"] == "claude_model":
            a["value"] = CLAUDE_MODEL
        if a["name"] == "anthropic_api_key":
            a["value"] = "__PROXYAPI_KEY__"
    # модель по умолчанию, если поле claude_model пустое или удалено (случай 10.12.2026: ProxyAPI отвечал 400)
    prep = N.get("Подготовка запроса по шильде")
    if prep and "s.claude_model ||" not in prep["parameters"]["jsCode"]:
        prep["parameters"]["jsCode"] = prep["parameters"]["jsCode"].replace(
            "model: s.claude_model,", f"model: s.claude_model || '{CLAUDE_MODEL}',")
    ask = N.get("Запрос к Claude (идентификация)")
    if ask and "claude_model ||" not in ask["parameters"].get("jsonBody", ""):
        ask["parameters"]["jsonBody"] = ask["parameters"]["jsonBody"].replace(
            "model: $('Настройки — API и вебхук').item.json.claude_model,",
            f"model: $('Настройки — API и вебхук').item.json.claude_model || '{CLAUDE_MODEL}',")
    for nm in ("Запрос к Claude (идентификация)", "Распознать шильду"):
        if nm in N:
            prm = N[nm]["parameters"]
            prm["url"] = "={{ $('Настройки — API и вебхук').item.json.anthropic_url }}"
            hs = prm.setdefault("headerParameters", {"parameters": []})["parameters"]
            if not any(h["name"].lower() == "authorization" for h in hs):
                hs.append({"name": "Authorization",
                           "value": "=Bearer {{ $('Настройки — API и вебхук').item.json.anthropic_api_key }}"})

    # 2. вебхук отвечает сразу
    N["Webhook: новая заявка"]["parameters"]["responseMode"] = "onReceived"

    S = "$('Настройки — API и вебхук').item.json"
    item = "$('Получить данные заявки').first().json.result.item"
    new = [
        node("Оборудование?", "n8n-nodes-base.if", 2.2, [x + 112, y - 224], {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                "conditions": [{"id": str(uuid.uuid4()),
                                "leftValue": f"={{{{ String({item}.{F_TYPE} ?? '') }}}}",
                                "rightValue": EQUIP_ID,
                                "operator": {"type": "string", "operation": "equals"}}],
                "combinator": "and"},
            "options": {}}),
        node("Подбор оборудования", "n8n-nodes-base.httpRequest", 4.2, [x + 336, y - 448], {
            "method": "POST", "url": SERVICE_URL,
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "X-Kross-Token", "value": f"={{{{ {S}.kross_api_token }}}}"}]},
            "sendBody": True, "specifyBody": "json",
            "jsonBody": f"={{{{ JSON.stringify({{ item_id: {item}.id, item: {item} }}) }}}}",
            "options": {"timeout": 900000, "response": {"response": {"neverError": True}}}}),
        node("Запись подбора в Bitrix24", "n8n-nodes-base.httpRequest", 4.2, [x + 560, y - 448], {
            "method": "POST", "url": f"={{{{ {S}.bitrix_webhook_url }}}}crm.item.update",
            "sendBody": True, "specifyBody": "json",
            "jsonBody": f"={{{{ JSON.stringify({{ entityTypeId: Number({S}.entity_type_id), id: {item}.id, "
                        f"fields: $json.fields || {{}} }}) }}}}",
            "options": {}}),
        node("Журнал подбора", "n8n-nodes-base.code", 2, [x + 784, y - 448], {
            "jsCode": (
                "const src = " + item + ";\n"
                "const r = $('Подбор оборудования').first().json || {};\n"
                "const log = r.log || {};\n"
                "const val = v => Array.isArray(v) ? v.join(', ') : (v ?? null);\n"
                "return [{ json: {\n"
                "  item_id: src.id,\n"
                "  execution_id: String($execution.id),\n"
                f"  brand: val(src['ufCrm18_1789567594004']),\n"
                "  has_photo: false,\n"
                "  path: 'podbor',\n"
                "  status: r.action || 'error',\n"
                "  comment: [r.version ? `версия ${r.version}` : '', `ответил: ${log.answered_by || '—'}`, `поисков: ${log.searches ?? 0}`,\n"
                "            `токены: ${log.tokens_in ?? 0}/${log.tokens_out ?? 0}`, `сек: ${log.sec ?? '—'}`,\n"
                "            log.error ? `ошибка: ${log.error}` : ''].filter(Boolean).join('; ')\n"
                "} }];")}),
    ]
    journal = copy.deepcopy(N["Insert rows in a table"])
    journal.update({"id": str(uuid.uuid4()), "name": "Запись журнала подбора", "position": [x + 1008, y - 448]})
    new.append(journal)
    w["nodes"] += new

    # 3. связи: Получить → Оборудование? → (да) ветка / (нет) прежний путь
    c = w["connections"]
    old_next = c["Получить данные заявки"]["main"]
    c["Получить данные заявки"]["main"] = [[{"node": "Оборудование?", "type": "main", "index": 0}]]
    c["Оборудование?"] = {"main": [[{"node": "Подбор оборудования", "type": "main", "index": 0}], old_next[0]]}
    chain = ["Подбор оборудования", "Запись подбора в Bitrix24", "Журнал подбора", "Запись журнала подбора"]
    for a, b in zip(chain, chain[1:]):
        c[a] = {"main": [[{"node": b, "type": "main", "index": 0}]]}

    w["name"] = w.get("name", "Кросс") + " + подбор оборудования (v14)"
    w.pop("id", None)
    w.pop("versionId", None)
    json.dump(w, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Готово: {dst}. Узлов: {len(w['nodes'])} (+{len(new)}).")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
