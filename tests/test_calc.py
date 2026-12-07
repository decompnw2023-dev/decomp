from kross.podbor.calc import EquipmentRequest, calculate, compressor_pressure, receiver_volume_l, to_m3min, render_calc_block


def base(**kw):
    d = dict(brands=["ELGi"], flow=13, flow_unit="м³/мин", pressure_bar=7)
    d.update(kw)
    return EquipmentRequest(**d)


def test_units():
    assert to_m3min(780, "м³/ч") == 13
    assert to_m3min(1000, "л/мин") == 1
    assert round(to_m3min(100, "л/с"), 6) == 6


def test_pressure_row():
    assert compressor_pressure(7) == (8.0, True)
    assert compressor_pressure(6.5) == (7.5, True)
    assert compressor_pressure(8.5) == (10.0, True)
    assert compressor_pressure(12) == (13.0, True)
    assert compressor_pressure(14) == (15.0, False)


def test_example_13_7_unknown_profile():
    # пример из презентации: 13 м³/мин, 7 бар, характер расхода не указан
    r = calculate(base())
    assert r.ok
    assert r.reserve_pct == 25
    assert r.q_req.value == 16.25
    assert r.p_c.value == 8.0
    assert r.regulation.value.startswith("VSD")
    assert r.receiver_l.value == 2000          # 4062 л × 0,45 = 1828 → 2000
    assert r.dryer_min_m3min.value == 20.31    # 16,25 / 0,8
    assert r.air_class.value == "2.4.2"
    assert any("35 °C" in a for a in r.assumptions)


def test_constant_profile_fixed_speed():
    r = calculate(base(flow_profile="Постоянный"))
    assert r.reserve_pct == 20
    assert r.q_req.value == 15.6
    assert r.regulation.value == "фиксированная скорость"
    assert r.receiver_l.value == 5000          # 0,25·260·60 = 3900 → 5000


def test_receiver_formula():
    vol, raw = receiver_volume_l(100, vsd=False)
    assert round(raw) == 1500 and vol == 1500


def test_redundancy():
    assert calculate(base(duty="24/7")).redundancy.value == "N+1 обязательно"
    assert calculate(base(need_reserve=True)).redundancy.value == "N+1 обязательно"
    assert "опция" in calculate(base(duty="2 смены")).redundancy.value


def test_missing_critical_asks_once():
    r = calculate(EquipmentRequest(brands=[], flow=None, flow_unit=None, pressure_bar=None))
    assert not r.ok and len(r.questions) == 3
    assert render_calc_block(r).startswith("НЕ ХВАТАЕТ ДАННЫХ")


def test_stop_conditions():
    assert "16 бар" in calculate(base(pressure_bar=20)).stop_reason
    assert "100" in calculate(base(flow=150)).stop_reason


def test_air_class_and_food_warning():
    assert calculate(base(application="Покраска")).air_class.value == "1.4.1"
    assert calculate(base(air_class="1.2.1", application="Покраска")).air_class.label == "✅"
    r = calculate(base(application="Пищевое"))
    assert any("инженер" in w for w in r.warnings)


def test_hot_room():
    r = calculate(base(room_temp_c=38))
    assert r.dryer_min_m3min.value == 23.21
    r = calculate(base(room_temp_c=45))
    assert r.dryer_min_m3min is None and any("40 °C" in w for w in r.warnings)


def test_render_block():
    text = render_calc_block(calculate(base()))
    assert "Требуемый FAD: 16,25 м³/мин ≈" in text and "Ресивер: 2000 л ≈" in text
