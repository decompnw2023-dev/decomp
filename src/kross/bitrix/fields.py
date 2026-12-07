"""Разбор карточки смарт-процесса 1056 в запрос на подбор (коды — config/bitrix_fields.yaml)."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from kross.podbor.calc import EquipmentRequest

ROOT = Path(__file__).resolve().parents[3]
CFG = yaml.safe_load((ROOT / "config" / "bitrix_fields.yaml").read_text(encoding="utf-8"))


def _f(group: str, key: str) -> dict:
    return CFG[group][key]


def _enum(item: dict, group: str, key: str) -> str | None:
    f = _f(group, key)
    raw = item.get(f["code"])
    if raw in (None, "", 0, "0"):
        return None
    return f["enum"].get(int(raw))


def _num(item: dict, group: str, key: str) -> float | None:
    raw = item.get(_f(group, key)["code"])
    if raw in (None, ""):
        return None
    try:
        return float(str(raw).replace(",", "."))
    except ValueError:
        return None


def _str(item: dict, group: str, key: str) -> str:
    raw = item.get(_f(group, key)["code"])
    if isinstance(raw, list):
        raw = "\n".join(str(x) for x in raw if x)
    return (raw or "").strip()


def split_brands(text: str) -> list[str]:
    return [b.strip() for b in re.split(r"[,;/\n]+", text or "") if b.strip()]


def request_type(item: dict) -> str:
    """«Оборудование» или «Запчасти» (пусто = Запчасти)."""
    return _enum(item, "common", "tip_zayavki") or "Запчасти"


def to_equipment_request(item: dict) -> EquipmentRequest:
    reserve = item.get(_f("equipment", "need_reserve")["code"])
    return EquipmentRequest(
        brands=split_brands(_str(item, "common", "brand")),
        flow=_num(item, "equipment", "flow"),
        flow_unit=_enum(item, "equipment", "flow_unit"),
        pressure_bar=_num(item, "common", "pressure_bar"),
        flow_profile=_enum(item, "equipment", "flow_profile"),
        application=_enum(item, "equipment", "application"),
        duty=_enum(item, "equipment", "duty"),
        room_temp_c=_num(item, "equipment", "room_temp_c"),
        need_reserve=str(reserve).upper() in ("Y", "1", "TRUE"),
        air_class=_str(item, "equipment", "air_class") or None,
        brands_aux=split_brands(_str(item, "equipment", "brands_aux")),
        wishes=_str(item, "equipment", "wishes"),
        revision=_str(item, "equipment", "revision"),
    )
