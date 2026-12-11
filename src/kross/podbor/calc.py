"""Инженерный расчёт станции (модуль «Подбор», M1–M2 и M5 промпта).

Всё считается в коде, нейросеть получает готовые цифры. Каждое значение
помечено: ≈ оценка (с формулой) — подтверждённых данных здесь нет, они
появляются только после подбора моделей по каталогам производителей.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

STANDARD_PRESSURES_BAR = [7.5, 8.0, 10.0, 13.0]
RECEIVER_SIZES_L = [500, 900, 1000, 1500, 2000, 3000, 5000]
FLOW_PROFILE_FIXED = "Задана заказчиком (без запаса)"   # значение поля «Характер расхода»
NETWORK_LOSS_BAR = 1.0
DEFAULT_ROOM_TEMP_C = 35.0

FLOW_TO_M3MIN = {"м³/мин": 1.0, "м³/ч": 1 / 60, "л/мин": 1 / 1000, "л/с": 0.06}

# M5: класс ISO 8573-1 по применению и что он добавляет к станции
AIR_CLASS = {
    "Пневмоинструмент и сборка": ("2.4.2", "рефрижераторный осушитель + 2 фильтра"),
    "Покраска": ("1.4.1", "рефрижераторный осушитель + 2 фильтра + угольный фильтр"),
    "Пищевое": ("1.2.1", "адсорбционный осушитель или безмасляный компрессор; нужна проверка человеком"),
    "Электроника": ("1.2.1", "адсорбционный осушитель"),
    "Лазерная резка": ("1.4.1", "13–16 бар, угольный фильтр"),
    "Пескоструй": ("3.4.3", "рефрижераторный осушитель, циклонный сепаратор"),
    "Другое": ("2.4.2", "рефрижераторный осушитель + 2 фильтра (по умолчанию)"),
}


@dataclass
class EquipmentRequest:
    brands: list[str]
    flow: float | None
    flow_unit: str | None
    pressure_bar: float | None
    flow_profile: str | None = None      # Постоянный / Пиковый / Не знаю
    application: str | None = None
    duty: str | None = None              # 1 смена / 2 смены / 24/7
    room_temp_c: float | None = None
    need_reserve: bool = False
    no_reserve: bool = False              # менеджер явно убрал резерв (режим правок, M7)
    air_class: str | None = None
    brands_aux: list[str] = field(default_factory=list)
    wishes: str = ""
    revision: str = ""
    constraints: dict = field(default_factory=dict)   # требования из «Пожеланий» (wishes.py), применяет код


@dataclass
class Value:
    value: object
    label: str           # "≈" оценка, "✅" подтверждено, "—" нет данных
    basis: str           # формула или основание

    def fmt(self, unit: str = "") -> str:
        v = self.value
        if isinstance(v, float):
            v = f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        u = f" {unit}" if unit else ""
        return f"{v}{u} {self.label} ({self.basis})"


@dataclass
class CalcResult:
    ok: bool
    questions: list[str] = field(default_factory=list)   # критичные пробелы (M1)
    stop_reason: str | None = None                        # «Нужен инженер» (п.6)
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    q_m3min: float | None = None
    reserve_pct: int | None = None
    q_req: Value | None = None
    p_c: Value | None = None
    regulation: Value | None = None
    redundancy: Value | None = None
    receiver_l: Value | None = None
    dryer_min_m3min: Value | None = None
    air_class: Value | None = None
    fad_range: tuple[float, float] | None = None   # производительность компрессора задана заказчиком
    receivers_count: int = 1
    separators_count: int = 0      # >0 — отдельные циклонные сепараторы по ТЗ, даже если есть встроенный
    dryers_count: int = 1
    oil_free: bool = False
    out_of_scope: list[str] = field(default_factory=list)


def _n(x: float) -> str:
    """Число по-русски: 13 → «13», 16.25 → «16,25»."""
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def to_m3min(flow: float, unit: str) -> float:
    if unit not in FLOW_TO_M3MIN:
        raise ValueError(f"неизвестная единица расхода: {unit}")
    return flow * FLOW_TO_M3MIN[unit]


def compressor_pressure(p_tool: float, loss: float = NETWORK_LOSS_BAR) -> tuple[float, bool]:
    """p_c = p_tool + Δp, вверх до стандартного ряда. Второе значение — попал ли в ряд."""
    need = p_tool + loss
    for p in STANDARD_PRESSURES_BAR:
        if p >= need - 1e-9:
            return p, True
    return math.ceil(need * 2) / 2, False


def receiver_volume_l(q_lps: float, vsd: bool) -> tuple[int, float]:
    """V = 0,25·q_c·p1·T0/(f_max·Δp·T1); p1=1 бар(а), T0/T1≈1, f_max=1/30 Гц, Δp=0,5 бар.
    Для VSD — 45 % (середина 40–50 %). Вверх до стандартного ряда."""
    v = 0.25 * q_lps * 1.0 / ((1 / 30) * 0.5)
    if vsd:
        v *= 0.45
    for size in RECEIVER_SIZES_L:
        if size >= v:
            return size, v
    return int(math.ceil(v / 1000) * 1000), v


def dryer_k_total(room_temp_c: float) -> float | None:
    if room_temp_c <= 35:
        return 0.8
    if room_temp_c <= 40:
        return 0.7
    return None


def calculate(req: EquipmentRequest) -> CalcResult:
    r = CalcResult(ok=False)

    # M1 — критичные данные
    if not req.brands:
        r.questions.append("Какие бренды компрессоров подбирать? (заполните «Бренд компрессора», можно несколько через запятую)")
    if not req.flow or req.flow <= 0:
        r.questions.append("Какой расход воздуха нужен? (поле «Расход» и «Единица расхода»)")
    elif not req.flow_unit:
        r.questions.append(f"В каких единицах расход {req.flow}: м³/мин, м³/ч, л/мин или л/с?")
    if not req.pressure_bar or req.pressure_bar <= 0:
        r.questions.append("Какое давление нужно у потребителя, бар? (поле «Давление (бар)»)")
    if r.questions:
        return r

    q = to_m3min(req.flow, req.flow_unit)
    r.q_m3min = q

    # п.6 — остановка и передача инженеру
    if req.pressure_bar > 16:
        r.stop_reason = f"давление у потребителя {req.pressure_bar} бар — выше 16 бар (дожимные системы)"
        return r
    if q > 100:
        r.stop_reason = f"расход {q:.1f} м³/мин — больше 100 м³/мин"
        return r

    # M1 — допущения
    cons = req.constraints or {}
    fixed = req.flow_profile == FLOW_PROFILE_FIXED or bool(cons.get("fad_range_m3min"))
    profile = req.flow_profile if req.flow_profile in ("Постоянный", "Пиковый") else None
    if profile is None and not fixed:
        r.assumptions.append("характер расхода не указан — считаем как пиковый одновременный, запас 25 %")
    temp = req.room_temp_c
    if temp is None:
        temp = DEFAULT_ROOM_TEMP_C
        r.assumptions.append("температура в помещении не указана — 35 °C")
    if q < 0.5 and req.duty == "24/7":
        r.warnings.append(f"расход {q:.2f} м³/мин при работе 24/7 выглядит слишком малым — проверьте единицы")

    # M2 — требуемый FAD
    if fixed:
        r.reserve_pct = 0
        rng = cons.get("fad_range_m3min")
        if rng:
            lo, hi = rng
            r.fad_range = (lo, hi)
            q_req = hi
            r.q_req = Value(round(q_req, 2), "✅", f"задано заказчиком: {_n(lo)}–{_n(hi)} м³/мин, без запаса")
            if abs(hi - q) > 0.01:
                r.warnings.append(f"в поле «Расход» {_n(q)} м³/мин, а в ТЗ производительность {_n(lo)}–{_n(hi)} м³/мин — взято из ТЗ")
        else:
            q_req = q
            r.fad_range = (round(q * 0.9, 2), round(q * 1.1, 2))
            r.q_req = Value(round(q_req, 2), "✅", "задано заказчиком, без запаса (допуск ±10 %)")
    else:
        r.reserve_pct = 20 if profile else 25
        q_req = q * (1 + r.reserve_pct / 100)
        r.q_req = Value(round(q_req, 2), "≈", f"{_n(q)} × (1 + {r.reserve_pct} %)")

    # давление компрессора
    p_c, in_row = compressor_pressure(req.pressure_bar)
    r.p_c = Value(p_c, "≈", f"{_n(req.pressure_bar)} + {_n(NETWORK_LOSS_BAR)} бар потерь сети, вверх до ряда 7,5/8/10/13")
    if not in_row:
        r.warnings.append(f"давление компрессора {p_c:g} бар выше стандартного ряда — нужна модель на 15–16 бар")

    # регулирование
    vsd = profile != "Постоянный"
    r.regulation = Value("VSD (частотный привод)" if vsd else "фиксированная скорость", "≈",
                         "нагрузка переменная или неизвестна" if vsd else "расход постоянный")

    # резервирование
    if req.no_reserve:
        r.redundancy = Value("N", "≈", "резерв убран по просьбе менеджера")
        if req.duty == "24/7":
            r.warnings.append("работа 24/7 без резервного компрессора — при поломке или ТО станция остановит производство")
    elif req.duty == "24/7" or req.need_reserve:
        r.redundancy = Value("N+1 обязательно", "≈", "работа 24/7" if req.duty == "24/7" else "менеджер просит резерв")
    elif req.duty == "2 смены":
        r.redundancy = Value("N, вариант N+1 — опция", "≈", "работа в 2 смены")
    else:
        r.redundancy = Value("N", "≈", "резерв не требуется")

    # ресивер (по требуемому FAD, до выбора модели)
    q_lps = q_req * 1000 / 60
    vol, raw = receiver_volume_l(q_lps, vsd)
    rc = cons.get("receivers")
    if rc:
        n = rc["count"]
        r.receivers_count = n
        total = rc.get("total_l")
        need_total = max(total or 0, vol)
        per = next((s_ for s_ in RECEIVER_SIZES_L if s_ * n >= need_total - 1e-9), int(math.ceil(need_total / n / 100) * 100))
        basis = f"по ТЗ: {n} шт" + (f", суммарно не менее {total:g} л" if total else "") + f"; по формуле нужно {raw:.0f} л"
        if total and vol > total:
            r.warnings.append(f"по расчёту ресиверов нужно {vol} л, больше, чем в ТЗ ({total:g} л) — взят больший объём")
        r.receiver_l = Value(per, "✅", f"{basis}; рабочее давление ≥ {p_c + 2:g} бар")
    else:
        r.receiver_l = Value(vol, "≈", f"по формуле {raw:.0f} л{' × 45 % для VSD' if vsd else ''}, вверх до ряда; рабочее давление ≥ {p_c + 2:g} бар")
    r.warnings += list(cons.get("parse_warnings", []))
    r.separators_count = cons.get("separators_count", 0)
    r.dryers_count = cons.get("dryers_count", 1)
    r.out_of_scope = list(cons.get("out_of_scope", []))
    for c in cons.get("contradictions", []):
        r.warnings.insert(0, f"ПРОТИВОРЕЧИЕ В ТЗ: {c} — уточнить у заказчика до КП")
    if cons.get("climate"):
        r.warnings.append(f"исполнение по ТЗ: {cons['climate']} — проверить у производителя (температура, обогрев)")
    if cons.get("pressure_range_bar"):
        lo, hi = cons["pressure_range_bar"]
        if not (lo - 1e-9 <= p_c <= hi + 1e-9):
            r.warnings.append(f"давление компрессора {p_c:g} бар вне диапазона ТЗ {_n(lo)}–{_n(hi)} бар")

    # осушитель
    k = dryer_k_total(temp)
    if k is None:
        r.warnings.append(f"температура в помещении {temp:g} °C — выше 40 °C, поправки осушителя только по паспорту")
    else:
        r.dryer_min_m3min = Value(round(q_req / k, 2), "≈", f"{_n(q_req)} / K={_n(k)} при {temp:g} °C, уточнить по паспорту осушителя")

    # M5 — класс воздуха
    if req.air_class:
        r.air_class = Value(req.air_class, "✅", "указан менеджером")
    else:
        cls, what = AIR_CLASS.get(req.application or "", ("2.4.2", "по умолчанию"))
        if not req.application:
            r.assumptions.append("применение не указано — класс воздуха 2.4.2")
        r.air_class = Value(cls, "≈", f"{req.application or 'применение не указано'}: {what}")
    r.oil_free = str(r.air_class.value).endswith(".0") or cons.get("oil_free") is True
    if r.oil_free and not str(r.air_class.value).endswith(".0"):
        r.warnings.append(f"в ТЗ требуется безмасляный воздух, а класс воздуха {r.air_class.value} — подбор безмасляного компрессора")
    if req.application == "Пищевое":
        r.warnings.append("пищевое производство: класс 0 по маслу — подбор проверяет инженер")

    r.ok = True
    return r


def render_calc_block(r: CalcResult) -> str:
    """Блок РАСЧЁТ для комментария в карточке (простой текст, формат п.5 промпта)."""
    if r.questions:
        return "НЕ ХВАТАЕТ ДАННЫХ\n" + "\n".join(f"- {q}" for q in r.questions)
    if r.stop_reason:
        return f"Нужен инженер: {r.stop_reason}"
    lines = [
        "РАСЧЁТ",
        f"Требуемый FAD: {r.q_req.fmt('м³/мин')}",
        f"Давление компрессора: {r.p_c.fmt('бар')}",
        f"Регулирование: {r.regulation.value} — {r.regulation.basis}",
        f"Резерв: {r.redundancy.value} — {r.redundancy.basis}",
        f"Ресивер: {r.receiver_l.fmt('л')}",
    ]
    if r.dryer_min_m3min:
        lines.append(f"Осушитель не меньше: {r.dryer_min_m3min.fmt('м³/мин')}")
    lines.append(f"Класс воздуха: {r.air_class.value} ({r.air_class.basis})")
    if r.assumptions:
        lines.append("Допущения: " + "; ".join(r.assumptions))
    if r.warnings:
        lines.append("ВНИМАНИЕ\n" + "\n".join(f"- {w}" for w in r.warnings))
    return "\n".join(lines)
