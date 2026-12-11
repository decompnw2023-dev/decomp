"""Модуль «Подбор» из командной строки (без Битрикс24).

Только расчёт (без интернета):
  $env:PYTHONPATH="src"; py -m kross.podbor --brands "ELGi" --flow 13 --pressure 7 --duty 24/7
Полный подбор с веб-поиском (нужен .env с ANTHROPIC_API_KEY или PROXYAPI_KEY; 1–3 минуты на бренд):
  $env:PYTHONPATH="src"; py -m kross.podbor --brands "ELGi" --flow 13 --pressure 7 --duty 24/7 --search --save out\\podbor.json
Правка к сохранённому подбору (версия +1; файл состояния обновляется):
  $env:PYTHONPATH="src"; py -m kross.podbor --state out\\podbor.json --revise "замени осушитель на адсорбционный"
Повторно собрать текст из сохранённого поиска (без затрат):
  $env:PYTHONPATH="src"; py -m kross.podbor --brands "ELGi" --flow 13 --pressure 7 --duty 24/7 --from out\\podbor.json
"""
import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from kross.podbor.calc import EquipmentRequest, calculate, render_calc_block
from kross.podbor.pipeline import run_podbor
from kross.podbor.search import SearchResult, WebSearcher

ROOT = Path(__file__).resolve().parents[3]


def load_env() -> None:
    """Читает .env в переменные окружения. Значения нигде не печатаются."""
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

p = argparse.ArgumentParser(description="Подбор компрессорной станции")
p.add_argument("--brands", default="")
p.add_argument("--brands-aux", default="", help="бренды допоборудования через запятую")
p.add_argument("--flow", type=float)
p.add_argument("--unit", default="м³/мин", choices=["м³/мин", "м³/ч", "л/мин", "л/с"])
p.add_argument("--pressure", type=float)
p.add_argument("--profile", choices=["Постоянный", "Пиковый", "Не знаю", "Задана заказчиком (без запаса)"])
p.add_argument("--application")
p.add_argument("--duty", choices=["1 смена", "2 смены", "24/7"])
p.add_argument("--temp", type=float)
p.add_argument("--reserve", action="store_true")
p.add_argument("--air-class")
p.add_argument("--wishes", default="", help="текст «Пожеланий» / выдержка из ТЗ (разбирается нейросетью)")
p.add_argument("--search", action="store_true", help="искать модели и цены в интернете (платно)")
p.add_argument("--prices", action="store_true", help="ещё и искать ориентир цен (дороже примерно вдвое)")
p.add_argument("--save", help="сохранить результат поиска в JSON")
p.add_argument("--state", help="файл состояния подбора (для правок)")
p.add_argument("--revise", help="текст правки менеджера к подбору из --state")
p.add_argument("--from", dest="from_json", help="собрать текст из сохранённого JSON поиска")
a = p.parse_args()

split = lambda s: [b.strip() for b in s.split(",") if b.strip()]  # noqa: E731
req = EquipmentRequest(brands=split(a.brands), brands_aux=split(a.brands_aux), flow=a.flow, flow_unit=a.unit,
                       pressure_bar=a.pressure, flow_profile=a.profile, application=a.application, duty=a.duty,
                       room_temp_c=a.temp, need_reserve=a.reserve, air_class=a.air_class, wishes=a.wishes)

import time
t0 = time.time()
prog = lambda m: print(f"[{int(time.time() - t0)} с] {m}", flush=True)  # noqa: E731

if a.revise:
    from kross.llm.client import LLMClient
    from kross.podbor.revision import revise
    if not a.state or not Path(a.state).exists():
        sys.exit("Нужен --state с файлом прошлого подбора (он создаётся при --search --save).")
    load_env()
    st = json.loads(Path(a.state).read_text(encoding="utf-8"))
    if isinstance(st, list):   # старый формат --save: только результаты поиска
        from kross.podbor.revision import new_state
        st = new_state(req, [SearchResult(**x) for x in st])
    prog("разбираю правку…")
    from kross.llm.client import AllModelsFailed
    try:
        st2, changes = revise(st, a.revise, LLMClient(), WebSearcher(progress=prog))
    except AllModelsFailed as e:
        sys.exit(f"ОШИБКА: нейросеть не ответила, правка не выполнена. Подробности: {e}")
    if st2 is st:
        print("\n".join(changes))
        sys.exit(0)
    print("\n\n".join(st2.pop("text_parts")))
    Path(a.state).write_text(json.dumps(st2, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n--- служебное ---\nверсия {st2['version']} сохранена: {a.state}")
    for x in st2["searches"]:
        print(f"{x['brand']}: всего поисков {x.get('searches', 0)}, токены {x.get('tokens_in', 0)}/{x.get('tokens_out', 0)} (с первой версии)")
    sys.exit(0)

if not a.search and not a.from_json:
    print(render_calc_block(calculate(req)))
    sys.exit(0)

cached = None
if a.from_json:
    raw = json.loads(Path(a.from_json).read_text(encoding="utf-8"))
    cached = [SearchResult(**x) for x in (raw["searches"] if isinstance(raw, dict) else raw)]
else:
    load_env()
llm = None
if a.wishes and cached is None:
    from kross.llm.client import LLMClient
    llm = LLMClient()
res = run_podbor(req, None if cached is not None else WebSearcher(progress=prog), cached=cached, prices=True if a.prices else None, llm=llm)
print(res.text)
print("\n--- служебное ---")
for s in res.searches:
    print(f"{s.brand}: ответил {s.step or '—'}, поисков {s.searches}, токены {s.tokens_in}/{s.tokens_out}"
          + (f", неудачи: {s.attempts}" if s.attempts else ""))
out_file = a.save or a.state
if out_file and res.searches:
    from kross.podbor.revision import new_state
    Path(out_file).parent.mkdir(parents=True, exist_ok=True)
    Path(out_file).write_text(json.dumps(new_state(req, res.searches), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"подбор сохранён (версия 1): {out_file}")
