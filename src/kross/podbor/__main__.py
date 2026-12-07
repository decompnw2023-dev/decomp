"""Проверка расчёта из командной строки (без нейросети и Битрикс24).

Пример (PowerShell, из D:\\decomp):
  $env:PYTHONPATH="src"; python -m kross.podbor --brands "ELGi" --flow 13 --unit "м³/мин" --pressure 7 --duty 24/7
"""
import argparse

from kross.podbor.calc import EquipmentRequest, calculate, render_calc_block

p = argparse.ArgumentParser(description="Расчёт компрессорной станции (модуль «Подбор»)")
p.add_argument("--brands", default="")
p.add_argument("--flow", type=float)
p.add_argument("--unit", default="м³/мин", choices=["м³/мин", "м³/ч", "л/мин", "л/с"])
p.add_argument("--pressure", type=float)
p.add_argument("--profile", choices=["Постоянный", "Пиковый", "Не знаю"])
p.add_argument("--application")
p.add_argument("--duty", choices=["1 смена", "2 смены", "24/7"])
p.add_argument("--temp", type=float)
p.add_argument("--reserve", action="store_true")
p.add_argument("--air-class")
a = p.parse_args()
req = EquipmentRequest(brands=[b.strip() for b in a.brands.split(",") if b.strip()], flow=a.flow, flow_unit=a.unit,
                       pressure_bar=a.pressure, flow_profile=a.profile, application=a.application, duty=a.duty,
                       room_temp_c=a.temp, need_reserve=a.reserve, air_class=a.air_class)
print(render_calc_block(calculate(req)))
