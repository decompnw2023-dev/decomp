r"""Проверка распознавания картинки через ProxyAPI (как в узле n8n «Распознать шильду»). Ключи не печатаются.

  py scripts\check_vision.py
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsjHBYWICwgIyYnKSopGR8tMC0oMCUoKSj/2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCj/wAARCAA8AKADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD6pooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKxdX8UaRpF2be/unjkVVeRlgkdIVY4UyOqlYwSDguR0PpW1Xm/jDTPEkEPi+LQLCW6m1cC5tZka2MayC3WIwTLPnKHyweFOd5BK9aAO4k1mwj12LRnuANSlgNykO1uYwcZ3YwOc4GcnBIHBxXj8SabJfXdojXRe1LCaT7HN5KFV3MPN2bMgeje3WuZv/DurT+Jn8RJJcC4g1KBYLIND5b2qr5TsWI3Z2zXDhdw6jjNVZ/D2rtq2oRWVtqEEFzLeNcyy6irW1zFLE4RY0GTG/mNGdxj4CsNzDGQDt9E1m01q3M9it2IsKQ1xZzW+4EZBXzFXcPpmqUvi7RIrbUZzdu0en3SWNwI7eR2WZ3VFRVVSXy7quVBGcjscZfg201XTo9SeSz1GKyFvCLWxvrxLiYzKH8whw7KqN+7AG4AFWOFBrlbjwNr9ra2kVvdXd1NfGxmv5t1uv2WaG/inZowVG7iS5b5g5+RQc5AoA7xPGWhMG3XrRMkc0rxzQSRuixGMPuVlBUjzosKRk7wQDTbzxroFloM+sXt+bexgkaKUywSJIjqNxUxFd+4KC2NudvPTmuR8WeA7ybUbebTnu7xmjluLy6eaNJpphdafIqDAVVLRWjICAFG0ZxnJvXGhatc/Drxnp4tbgXGow3Safa3dwss6h7YRqsku5gSXDYJc4UqCeOADqdR8S6dp2ow2N59uSaaaOCNhYTtEzvgKPNCFO/rxznGDUVr4t0e7Sd7Wa5nESeZiOzmYypu274gEzKuSPmTcOQc4NLdWFzfeLbOe4j26bp0JlgJYHzbmTchOM5GyPcOevnH0rj/AAvoOuaTcpeixu86TpM9jZ2M11C0Ujs8bKkJXkRjyFAMp34YA/doA6hPHGhPGWSW9ZxLJF5I06587dGFLny/L37V8xMtjALAZzxXQWdzDe2kF1aSpNbzossUiHKurDIIPcEHNeda74Puo7TQYhb3+pR21vdrdtp12LO5kuZtjGXzN6HYW80su7GWQ7Tt47fwtZz6d4Y0ixvBAt1bWcMMogXbGHVAG2DsuQcD0oA06KKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooA/9k="   # тестовая картинка 160×60 с надписью «GA 55 API617978»
URL = "https://api.proxyapi.ru/anthropic/v1/messages"


def env(name):
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get(name, "")


def send(title, body, key):
    h = {"x-api-key": key, "Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01",
         "content-type": "application/json"}
    rq = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(rq, timeout=90) as r:
            d = json.loads(r.read().decode())
            txt = " ".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
            print(f"[{title}] статус {r.status}, ответ: {txt[:150]}")
    except urllib.error.HTTPError as e:
        print(f"[{title}] статус {e.code}, ошибка: {e.read().decode()[:300]}")


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
key = env("PROXYAPI_KEY")
if not key:
    sys.exit("В .env нет PROXYAPI_KEY")
img = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": IMG}}
q = {"type": "text", "text": "Что написано на картинке? Ответь одной строкой."}
send("1 картинка, модель claude-sonnet-5-5", {"model": "claude-sonnet-5-5", "max_tokens": 200,
     "messages": [{"role": "user", "content": [img, q]}]}, key)
send("2 картинки, модель claude-sonnet-5-5", {"model": "claude-sonnet-5-5", "max_tokens": 200,
     "messages": [{"role": "user", "content": [img, img, q]}]}, key)
send("без модели (как если поле пустое)", {"max_tokens": 200,
     "messages": [{"role": "user", "content": [img, q]}]}, key)
send("модель claude-sonnet-5 (старое значение v13)", {"model": "claude-sonnet-5", "max_tokens": 200,
     "messages": [{"role": "user", "content": [img, q]}]}, key)
