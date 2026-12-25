import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def _item(title, price, sid, n, stock=None):
    return {"title": title, "price": price, "url": f"https://{sid}.ro/p{n}", "store": sid, "store_id": sid,
            "stock": stock}


def test_aggregate_caps_dedupes_and_prefers_credible_prices(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    settings = db.settings()
    results = {
        "a": {"items": [_item("Canon EOS R50 Body Black", 300, "a", 1),  # suspect: far below the median
                        _item("Canon EOS R50 Body", 3000, "a", 2),
                        _item("Canon EOS R50 Kit 18-45", 3400, "a", 3),
                        _item("Canon EOS R50 Body", 3000, "a", 2),       # same link: duplicate
                        _item("Cage pentru Canon EOS R50", 150, "a", 4),
                        _item("Canon EOS R50 V Body", 3600, "a", 5)]},
        "b": {"items": [_item("Canon EOS R50 Body", 2950, "b", 1)]},
    }
    opts = {"limit": 30, "per_store": 2, "accessories": False, "refurb": False, "in_stock": False}
    d = appmod.aggregate("canon eos r50", results, opts, settings, {"a": "A", "b": "B"})
    shown = [(o["store_id"], o["price"]) for o in d["offers"]]
    assert shown == [("b", 2950), ("a", 3000), ("a", 3400)]        # the suspect does not take a slot
    reasons = {h["reason"] for h in d["hidden"]["items"]}
    assert {"duplicate", "accessory", "other model", "over per-store limit"} <= reasons
    assert d["best_url"] == "https://b.ro/p1"
    assert not d["did_you_mean"] and d["broader"] is None


def test_duplicate_title_keeps_the_credible_price(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    results = {"a": {"items": [_item("Canon EOS R50 Body", 300, "a", 1), _item("Canon EOS R50 Body", 3000, "a", 2)]},
               "b": {"items": [_item("Canon EOS R50 Body", 2950, "b", 1), _item("Canon EOS R50 Kit", 3300, "b", 2)]}}
    opts = {"limit": 30, "per_store": 3, "accessories": False, "refurb": False, "in_stock": False}
    d = appmod.aggregate("canon eos r50", results, opts, db.settings(), {"a": "A", "b": "B"})
    assert ("a", 3000) in [(o["store_id"], o["price"]) for o in d["offers"]]
    assert all(o["price"] != 300 for o in d["offers"])


def test_same_offer_in_other_colours_is_merged(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    items = [_item(f"iPhone 16 128GB {c}", 4499.99, "a", i) for i, c in enumerate(["Negru", "Roz", "Turcoaz"])]
    opts = {"limit": 30, "per_store": 3, "accessories": False, "refurb": False, "in_stock": False}
    d = appmod.aggregate("iphone 16", {"a": {"items": items}}, opts, db.settings(), {"a": "A"})
    assert len(d["offers"]) == 1 and d["offers"][0]["colors"] == 3
    d = appmod.aggregate("iphone 16 roz", {"a": {"items": items}}, opts, db.settings(), {"a": "A"})
    assert [o["title"] for o in d["offers"]] == ["iPhone 16 128GB Roz"]   # the searched color stays exact


def test_cheap_products_are_not_suspicious_in_a_general_search(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    opts = {"limit": 30, "per_store": 0, "accessories": False, "refurb": False, "in_stock": False}

    def suspects(q, titles_prices):
        items = [_item(t, p, "a", n) for n, (t, p) in enumerate(titles_prices)]
        d = appmod.aggregate(q, {"a": {"items": items}}, opts, db.settings(), {"a": "A"})
        return [o["price"] for o in d["offers"] if o["suspect"]]
    lego = [("LEGO Technic Buldoexcavator", 38), ("LEGO Technic Porsche", 550), ("LEGO Technic Ferrari", 300), ("LEGO Technic Volvo", 2400)]
    assert suspects("lego technic", lego) == []  # median 425: only what is under 5% of it
    pods = [("AirPods Pro", 90), ("Apple AirPods Pro", 1100), ("AirPods Pro Apple", 1150), ("Casti AirPods Pro", 1200)]
    assert suspects("airpods pro", pods) == [90]


def test_new_and_second_hand_have_their_own_best_price(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    ads = [_item(f"iPhone 13 ad {n}", 900 + n, "olx", n) for n in range(6)]
    new = [_item("Apple iPhone 13 128GB", 2500, "a", 1), _item("Apple iPhone 13 256GB", 2900, "a", 2)]
    opts = {"limit": 4, "per_store": 0, "accessories": False, "refurb": False, "in_stock": False, "sh_ids": {"olx"}}
    d = appmod.aggregate("iphone 13", {"olx": {"items": ads}, "a": {"items": new}}, opts, db.settings(), {})
    assert d["best"]["sh"]["price"] == 900 and d["best"]["shop"] == {"url": "https://a.ro/p1", "price": 2500, "median": 2700, "offers": 2}
    assert len(d["offers"]) == 4 and "https://a.ro/p1" in [o["url"] for o in d["offers"]]  # not pushed out by cheaper ads
    only = appmod.aggregate("iphone 13", {"a": {"items": new}}, {**opts, "sh_ids": set()}, db.settings(), {})
    assert set(only["best"]) == {"shop"}


def test_sealed_ads_far_below_the_new_price_are_suspect(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    shop = [_item(f"Apple AirPods Pro 2 varianta {n}", p, "shop", n) for n, p in enumerate((950, 1000, 1050))]
    ads = [_item("AirPods Pro 2 sigilate", 99, "olx", 1), _item("AirPods Pro 2 noi", 120, "olx", 2),
           _item("AirPods Pro 2 folosite", 150, "olx", 3), _item("AirPods Pro 2 sigilate, factura", 700, "olx", 4),
           _item("AirPods Pro 2 stare buna", 320, "olx", 5)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx"}}
    d = appmod.aggregate("airpods pro 2", {"shop": {"items": shop}, "olx": {"items": ads}}, opts, appmod.db.DEFAULT_SETTINGS, {})
    assert {o["price"] for o in d["offers"] if o["suspect"]} == {99, 120, 150}
    assert d["best"]["sh"]["price"] == 320 and d["best"]["sh"]["median"] == 510  # the copies do not count as the usual price


def test_a_used_product_may_be_much_cheaper_than_a_new_one(monkeypatch, tmp_path):
    """With one store asking a lot for an old model, a cheap used one is still believable."""
    import app as appmod
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx"}}
    d = appmod.aggregate("iphone 11", {"shop": {"items": [_item("Apple iPhone 11 64GB", 2500, "shop", 1)]},
                                       "olx": {"items": [_item("iPhone 11 64GB", 400, "olx", 1)]}}, opts, appmod.db.DEFAULT_SETTINGS, {})
    assert not any(o["suspect"] for o in d["offers"])


def test_copies_are_not_original_but_a_copy_of_the_invoice_is_fine():
    import app as appmod
    assert appmod.SH_FAKE.search("Vand Boxa portabila JBL Flip 7 copie")
    assert not appmod.SH_FAKE.search("JBL Flip 7 cu copie factura")


def test_old_generations_of_a_laptop_are_not_copies(monkeypatch, tmp_path):
    """Seen live: stores have the ThinkPad T14 Gen 7, people sell the Gen 1 for a tenth of its price."""
    import app as appmod
    shop = [_item(f"Laptop Lenovo ThinkPad T14 Gen 7 var {n}", p, "shop", n) for n, p in enumerate((9388, 9749, 10339))]
    ads = [_item("Lenovo ThinkPad T14 Gen 1 i5", 1000, "olx", 1), _item("Laptop ThinkPad T14 gen 2", 1679, "olx", 2), _item("ThinkPad T14", 90, "olx", 3)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx"}}
    d = appmod.aggregate("thinkpad t14", {"shop": {"items": shop}, "olx": {"items": ads}}, opts, appmod.db.DEFAULT_SETTINGS, {})
    assert [o["price"] for o in d["offers"] if o["suspect"]] == [90]


def test_one_expensive_store_does_not_make_a_new_one_suspect(monkeypatch, tmp_path):
    """Seen live: the Amazfit GTR 4 at 2034 RON in the only store with stock, new ones sold by people at 500."""
    import app as appmod
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx"}}
    d = appmod.aggregate("amazfit gtr 4", {"shop": {"items": [_item("Ceas Smartwatch Amazfit GTR 4 46mm", 2034, "shop", 1)]},
                                           "olx": {"items": [_item("Ceas Amazfit GTR 4 nou, neutilizat", 500, "olx", 1), _item("Amazfit GTR 4 nou", 90, "olx", 2)]}},
                         opts, appmod.db.DEFAULT_SETTINGS, {})
    assert [o["price"] for o in d["offers"] if o["suspect"]] == [90]


def test_strap_sizes_are_one_offer(monkeypatch, tmp_path):
    import app as appmod
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": set()}
    name = "Apple Watch SE 3 GPS 40mm Starlight Aluminium Case with Starlight Sport Band - "
    items = [_item(name + "M/L", 1500, "a", 1), _item(name + "S/M", 1500, "a", 2), _item(name.replace("40mm", "44mm") + "S/M", 1500, "a", 3)]
    d = appmod.aggregate("apple watch se", {"a": {"items": items}}, opts, appmod.db.DEFAULT_SETTINGS, {})
    assert sorted(o.get("colors", 1) for o in d["offers"]) == [1, 2]


def test_comparator_does_not_repeat_the_store_itself(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    import db
    results = {"cmp": {"items": [_item("Canon EOS R50 Body", 2950, "cmp", 1), _item("Canon EOS R50 Body Kit", 2900, "cmp", 2)]},
               "b": {"items": [_item("Canon EOS R50 Body", 2950, "b", 1)]}, "c": {"items": [_item("Canon EOS R50 Body", 2950, "c", 1)]}}
    opts = {"limit": 30, "per_store": 3, "accessories": False, "refurb": False, "in_stock": False,
            "chosen": [{"id": i, "comparator": i == "cmp", "search_url": f"https://{i}.ro/?q={{q}}", "homepage": f"https://{i}.ro"} for i in ("cmp", "b", "c")]}
    d = appmod.aggregate("canon eos r50", results, opts, db.settings(), {"cmp": "Cmp", "b": "B", "c": "C"})
    assert sorted((o["store_id"], o["price"]) for o in d["offers"]) == [("b", 2950), ("c", 2950), ("cmp", 2900)]


def test_a_small_can_is_not_suspect_next_to_big_ones(monkeypatch, tmp_path):
    """Seen live: one litre of 5W30 at 60 RON among cans of five litres at 190-250."""
    import app as appmod
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": set()}
    items = [_item("Ulei motor Elf 5W30, 1L", 60, "a", 1), _item("Ulei motor Olipes 5W30, 5L", 190, "a", 2), _item("Ulei motor Castrol 5W30, 5L", 250, "a", 3),
             _item("Ulei motor Motul 5W30, 5L", 240, "a", 4), _item("Ulei motor Mobil 5W30, 5L", 20, "a", 5)]
    d = appmod.aggregate("ulei motor 5w30", {"a": {"items": items}}, opts, appmod.db.DEFAULT_SETTINGS, {})
    assert [o["price"] for o in d["offers"] if o["suspect"]] == [20]


def test_copies_are_known_from_the_last_price_in_stores(monkeypatch):
    """Only ads are searched, nearly all of them copies: what the stores asked last time decides."""
    import app as appmod
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx"}}
    ads = [_item("AirPods Pro 3 sigilate", 100, "olx", 1), _item("AirPods Pro 3 noi", 110, "olx", 2), _item("AirPods Pro 3 garantie", 120, "olx", 3), _item("AirPods Pro 3", 700, "olx", 4)]
    found = lambda: {o["price"] for o in appmod.aggregate("airpods pro 3", {"olx": {"items": [dict(a) for a in ads]}}, opts, appmod.db.DEFAULT_SETTINGS, {})["offers"] if o["suspect"]}  # noqa: E731
    monkeypatch.setattr(appmod.db, "known_new_price", lambda q: None)
    assert found() == set()
    monkeypatch.setattr(appmod.db, "known_new_price", lambda q: 1190 if q == "airpods pro 3" else None)
    assert found() == {100, 110, 120}
