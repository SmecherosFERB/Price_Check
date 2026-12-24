"""The price per piece / kg / litre."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from units import add_unit_prices, pack_size


@pytest.mark.parametrize("title,size", [
    ("Scutece Pampers Active Baby, marimea 4, 9 - 14 kg, 62 bucati", (62, "pc")),
    ("Scutece Pampers Premium Care Nr 4 52buc 7-14kg", (52, "pc")),
    ("Scutece Pampers Active Baby Nr 4, 9-14 kg, 132 de bucăți", (132, "pc")),
    ("Servetele umede Pampers Fresh & Clean, 4 x 80 bucati", (320, "pc")),
    ("Capsule cafea Tassimo Jacobs, 16 capsule", (16, "pc")),
    ("Cafea boabe Lavazza Crema e Gusto 1 kg", (1, "kg")),
    ("Cafea boabe Lavazza Qualita Oro 2 x 500 g", (1, "kg")),
    ("Detergent lichid Ariel 2,2 L", (2.2, "l")),
    ("Masina de spalat Samsung 9 kg", None),
    ("Espressor cafea Philips 1.8 l", None),
    ("Detergent Ariel 40 spalari, 2 buc", None),  # two different sizes: not certain
    ("Detergent de rufe capsule Persil 4in1 Discs Color, 2x42 buc, 84 spalari", (84, "wash")),
    ("Detergent Capsule Ariel All in 1 PODS, 12 buc", (12, "wash")),
    ("Hartie igienica Zewa Deluxe, 3 straturi, 8 role", (8, "roll")),
    ("Hartie igienica umeda Zewa, 42 bucati", (42, "pc")),
    ("Apple iPhone 16 128GB", None),
    ("Folie iPhone 16, 1 buc", None),
])
def test_pack_size(title, size):
    assert pack_size(title) == size


def test_shown_only_when_it_compares_packs():
    offers = [{"title": f"Scutece Pampers 4, {n} buc", "price": p} for n, p in ((52, 85), (62, 90), (180, 259))] + [{"title": "Pampers marimea 4", "price": 85}]
    add_unit_prices(offers)
    assert [o.get("unit", {}).get("price") for o in offers] == [1.63, 1.45, 1.44, None]
    phones = [{"title": "Husa iPhone 16, set 2 buc", "price": 50}] + [{"title": f"Husa iPhone 16 model {n}", "price": 40} for n in range(9)]
    add_unit_prices(phones)
    assert not any("unit" in o for o in phones)


def test_the_big_pack_is_not_lost_to_the_per_store_limit(monkeypatch, tmp_path):
    import app as appmod
    items = [{"title": f"Scutece Pampers Premium marimea 4, {n} bucati", "price": p, "url": f"https://a.ro/{n}", "store": "A", "store_id": "a"}
             for n, p in ((20, 40), (25, 48), (30, 56), (180, 200))]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "limit": 30, "sh_ids": set()}
    shown = lambda per: [o["price"] for o in appmod.aggregate("pampers 4", {"a": {"items": items}}, {**opts, "per_store": per}, appmod.db.DEFAULT_SETTINGS, {})["offers"]]
    assert shown(2) == [40, 200] and shown(1) == [40] and shown(0) == [40, 48, 56, 200]
