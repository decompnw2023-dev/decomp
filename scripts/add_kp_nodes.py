r"""Workflow v15: к рабочему v14 (экспорт из n8n) добавляет черновик КП по подбору оборудования.

  py scripts\add_kp_nodes.py legacy\n8n\kross-v14-live.sanitized.json legacy\n8n\kross-v15.sanitized.json

После «Запись подбора в Bitrix24»:
  «Есть КП?» (в ответе калькулятора есть kp.rows) → «Товары в карточку» (crm.item.productrow.set, цены 0)
  → «Создать документ КП» (crm.documentgenerator.document.add по шаблону kp_template_id) → «Журнал подбора».
  Если КП нет (вопросы, «Нужен инженер», ошибка) — сразу «Журнал подбора».
Ошибки этих шагов не останавливают workflow (журнал пишется всегда).
Заодно: модель Claude по умолчанию claude-sonnet-5-5, если поле claude_model пустое (случай 10.12.2026).
В настройки добавляется kp_template_id = заглушка __KP_TEMPLATE_ID__ (id шаблона «КП DECOMP_оборудование (агент)»).
"""
import json
import sys
import uuid

SPA = 1056
OWNER_TYPE = "T" + format(SPA, "x").upper()          # тип владельца товаров смарт-процесса: T420
S = "$('Настройки — API и вебхук').item.json"
ITEM_ID = "$('Получить данные заявки').first().json.result.item.id"
KP = "$('Подбор оборудования').first().json.kp"
MODEL = "claude-sonnet-5-5"


def node(name, typ, ver, pos, params, **extra):
    return {"parameters": params, "id": str(uuid.uuid4()), "name": name, "type": typ, "typeVersion": ver,
            "position": pos, **extra}


def main(src, dst):
    w = json.load(open(src, encoding="utf-8"))
    N = {n["name"]: n for n in w["nodes"]}
    if "Есть КП?" in N:
        sys.exit("Узлы КП уже есть — ничего не меняю.")
    st = N["Настройки — API и вебхук"]["parameters"]["assignments"]["assignments"]
    if not any(a["name"] == "kp_template_id" for a in st):
        st.append({"id": str(uuid.uuid4()), "name": "kp_template_id", "type": "string", "value": "__KP_TEMPLATE_ID__"})
    # модель по умолчанию
    prep = N.get("Подготовка запроса по шильде")
    if prep and "s.claude_model ||" not in prep["parameters"]["jsCode"]:
        prep["parameters"]["jsCode"] = prep["parameters"]["jsCode"].replace("model: s.claude_model,", f"model: s.claude_model || '{MODEL}',")
    ask = N.get("Запрос к Claude (идентификация)")
    if ask and "claude_model ||" not in ask["parameters"].get("jsonBody", ""):
        ask["parameters"]["jsonBody"] = ask["parameters"]["jsonBody"].replace(
            f"model: {S}.claude_model,", f"model: {S}.claude_model || '{MODEL}',")

    x, y = N["Запись подбора в Bitrix24"]["position"]
    jx, jy = N["Журнал подбора"]["position"]
    N["Журнал подбора"]["position"] = [jx + 700, jy]
    N.get("Запись журнала подбора", {}).get("position") and N["Запись журнала подбора"].__setitem__(
        "position", [N["Запись журнала подбора"]["position"][0] + 700, N["Запись журнала подбора"]["position"][1]])
    cont = {"onError": "continueRegularOutput"}
    new = [
        node("Есть КП?", "n8n-nodes-base.if", 2.2, [x + 230, y], {
            "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                           "conditions": [{"id": str(uuid.uuid4()), "leftValue": f"={{{{ ({KP}?.rows || []).length }}}}",
                                           "rightValue": 0, "operator": {"type": "number", "operation": "gt"}}],
                           "combinator": "and"}, "options": {}}),
        node("Товары в карточку", "n8n-nodes-base.httpRequest", 4.2, [x + 460, y - 120], {
            "method": "POST", "url": f"={{{{ {S}.bitrix_webhook_url }}}}crm.item.productrow.set",
            "sendBody": True, "specifyBody": "json",
            "jsonBody": (f"={{{{ JSON.stringify({{ ownerType: '{OWNER_TYPE}', ownerId: {ITEM_ID}, "
                         f"productRows: ({KP}.rows || []).map(r => ({{ productName: r.name, price: 0, quantity: r.qty, "
                         "measureCode: 796, measureName: r.measure || 'шт' })) }) }}"),
            "options": {}}, **cont),
        node("Создать документ КП", "n8n-nodes-base.httpRequest", 4.2, [x + 690, y - 120], {
            "method": "POST", "url": f"={{{{ {S}.bitrix_webhook_url }}}}crm.documentgenerator.document.add",
            "sendBody": True, "specifyBody": "json",
            "jsonBody": (f"={{{{ JSON.stringify({{ templateId: Number({S}.kp_template_id), entityTypeId: {SPA}, "
                         f"entityId: {ITEM_ID}, values: {{}} }}) }}}}"),
            "options": {}}, **cont),
    ]
    w["nodes"] += new
    c = w["connections"]
    c["Запись подбора в Bitrix24"] = {"main": [[{"node": "Есть КП?", "type": "main", "index": 0}]]}
    c["Есть КП?"] = {"main": [[{"node": "Товары в карточку", "type": "main", "index": 0}],
                              [{"node": "Журнал подбора", "type": "main", "index": 0}]]}
    c["Товары в карточку"] = {"main": [[{"node": "Создать документ КП", "type": "main", "index": 0}]]}
    c["Создать документ КП"] = {"main": [[{"node": "Журнал подбора", "type": "main", "index": 0}]]}
    w["name"] = w.get("name", "Кросс").replace("(v14)", "(v15)")
    if "(v15)" not in w["name"]:
        w["name"] += " (v15)"
    for k in ("id", "versionId", "activeVersion"):
        w.pop(k, None)
    json.dump(w, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Готово: {dst}. Узлов: {len(w['nodes'])} (+{len(new)}).")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
