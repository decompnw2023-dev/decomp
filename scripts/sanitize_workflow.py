r"""Экспорт workflow n8n → версия без секретов для Git (legacy/n8n/).

  py scripts\sanitize_workflow.py <экспорт.json> legacy\n8n\kross-v14-live.sanitized.json

Заменяет заглушками: вебхук Битрикса, ключ ProxyAPI/Anthropic, пароль калькулятора; убирает id учёток.
Секреты не печатает. Если после замены в файле осталось что-то похожее на секрет — файл не пишется.
"""
import json
import re
import sys

PLACEHOLDERS = {"bitrix_webhook_url": "__BITRIX_WEBHOOK_URL__/", "anthropic_api_key": "__PROXYAPI_KEY__",
                "kross_api_token": "__KROSS_API_TOKEN__"}
SECRET_RX = re.compile(r"sk-[A-Za-z0-9_-]{16,}|bitrix24\.ru/rest/\d+/[A-Za-z0-9]{6,}|AGE-SECRET-KEY-1")


def main(src: str, dst: str) -> None:
    data = json.load(open(src, encoding="utf-8"))
    wfs = data if isinstance(data, list) else [data]
    if len(wfs) != 1:
        sys.exit(f"В экспорте {len(wfs)} workflow — нужен один (Кросс).")
    w = wfs[0]
    replaced = 0
    for n in w.get("nodes", []):
        for a in (n.get("parameters", {}).get("assignments", {}) or {}).get("assignments", []):
            if a.get("name") in PLACEHOLDERS:
                a["value"] = PLACEHOLDERS[a["name"]]
                replaced += 1
        if "credentials" in n:
            for c in n["credentials"].values():
                c["id"] = "__CREDENTIAL_ID__"
    for k in ("id", "versionId", "shared", "activeVersion", "pinData"):
        w.pop(k, None)
    text = json.dumps(w, ensure_ascii=False, indent=2)
    left = SECRET_RX.findall(text)
    if left:
        sys.exit(f"Остались похожие на секреты строки ({len(left)} шт.) — файл НЕ записан. Проверьте вручную.")
    open(dst, "w", encoding="utf-8").write(text)
    print(f"Готово: {dst}. Заменено полей: {replaced}, узлов: {len(w.get('nodes', []))}.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
