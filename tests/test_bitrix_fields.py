from kross.bitrix.fields import request_type, split_brands, to_equipment_request


def test_parse_item():
    item = {
        "ufCrm18TipZayavki": 1584,
        "ufCrm18_1789567594004": "ELGi, Denair",
        "ufCrm18Rashod": "13",
        "ufCrm18EdRashoda": "1586",
        "ufCrm18_1790843888970": 7,
        "ufCrm18HarakterRashoda": None,
        "ufCrm18Primenenie": 1602,
        "ufCrm18RezhimRaboty": 1618,
        "ufCrm18NuzhenRezerv": "N",
    }
    assert request_type(item) == "Оборудование"
    r = to_equipment_request(item)
    assert r.brands == ["ELGi", "Denair"] and r.flow == 13 and r.flow_unit == "м³/мин"
    assert r.pressure_bar == 7 and r.application == "Покраска" and r.duty == "24/7" and not r.need_reserve


def test_empty_type_is_parts():
    assert request_type({}) == "Запчасти"


def test_split_brands():
    assert split_brands("ELGi; Denair / Atlas Copco") == ["ELGi", "Denair", "Atlas Copco"]
