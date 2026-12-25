"""Limits written in the search: "iphone 15 sub 2000 lei -pro"."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app as appmod  # noqa: E402
import db  # noqa: E402
from limits import split_limits, with_limits  # noqa: E402


@pytest.mark.parametrize("typed, product, limits", [
    ("iphone 15 sub 2000 lei -pro", "iphone 15", {"max": 2000, "without": ["pro"]}),
    ("iphone 15 sub 2.500", "iphone 15", {"max": 2500}),
    ("laptop gaming intre 3000 si 5000 lei", "laptop gaming", {"min": 3000, "max": 5000}),
    ("laptop 3000-5000 lei", "laptop", {"min": 3000, "max": 5000}),
    ("canon r50 peste 1000", "canon r50", {"min": 1000}),
    ("canon r50 peste 1000 sub 3000", "canon r50", {"min": 1000, "max": 3000}),
    ("ps5 până la 1 999,99 lei", "ps5", {"max": 1999}),
    ("iphone 15 pro max 256gb max 4000 lei", "iphone 15 pro max 256gb", {"max": 4000}),
    ("s24 -ultra -husa -Husă", "s24", {"without": ["ultra", "husa"]}),
    # not limits
    ("iphone 15 pro max 256", "iphone 15 pro max 256", {}),
    ("aer conditionat sub 9000 btu", "aer conditionat sub 9000 btu", {}),
    ("baterie peste 20000 mah", "baterie peste 20000 mah", {}),
    ("sony wh-1000xm5", "sony wh-1000xm5", {}),
    ("canon rf 18-150mm", "canon rf 18-150mm", {}),
    ("cablu usb -c", "cablu usb -c", {}),
    ("sub 2000 lei", "sub 2000 lei", {}),
])
def test_split(typed, product, limits):
    assert split_limits(typed) == (product, limits)
    assert split_limits(with_limits(product, limits)) == (product, limits)


def _item(title, price, n):
    return {"title": title, "url": f"https://a.ro/{n}", "price": price, "store": "A", "store_id": "a", "color": "#000", "image": None,
            "stock": None, "old_price": None}


def test_limits_apply_before_the_per_store_limit():
    items = [_item(f"Canon EOS R50 kit {n}", p, n) for n, p in enumerate((2900, 3000, 3100, 3200, 3300, 3400))] + [_item("Canon EOS R50 body", 3150, 9)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 2, "limit": 30, "limits": {"min": 3050, "max": 3350, "without": ["body"]}}
    d = appmod.aggregate("canon eos r50", {"a": {"items": items}}, opts, db.DEFAULT_SETTINGS, {})
    assert [o["price"] for o in d["offers"]] == [3100, 3200]
    assert d["summary"]["min"] == 3100
    assert d["hidden"]["counts"] == {"outside your price range": 3, "excluded word": 1, "over per-store limit": 1}


def test_an_offer_hidden_by_the_user_stays_out_of_its_search_only():
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    items = [_item("Canon EOS R50 body", 2000, 1), _item("Canon EOS R50 kit", 3000, 2)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30}

    def prices(q):
        return [o["price"] for o in appmod.aggregate(q, {"a": {"items": items}}, opts, db.DEFAULT_SETTINGS, {})["offers"]]
    offer = {"q": "Canon EOS R50", "url": "https://a.ro/1", "title": "Canon EOS R50 body", "store": "A"}
    assert c.post("/api/hide", json=offer).status_code == 200
    assert prices("canon eos r50") == [3000] and prices("canon r50") == [2000, 3000]
    exported = c.get("/api/admin/export").json()["hidden_offers"]
    assert [h["url"] for h in exported] == ["https://a.ro/1"] and len(c.get("/api/admin/hidden").json()) == 1
    assert c.post("/api/unhide", json=offer).status_code == 200
    assert prices("canon eos r50") == [2000, 3000]
    c.post("/api/admin/import", json={"hidden_offers": exported + ["x", {"url": 5}]})
    assert prices("canon eos r50") == [3000]
    c.post("/api/admin/hidden/clear")
    assert prices("canon eos r50") == [2000, 3000]
    for bad in ({}, {"q": "x"}, {"q": "canon", "url": "javascript:alert(1)"}):
        assert c.post("/api/hide", json=bad).status_code == 400


@pytest.mark.parametrize("title, tags", [
    ("Telefon Samsung Galaxy S24 8GB RAM 256GB Negru", {"storage": "256 GB", "color": "Black"}),
    ("iPhone 16 Pro 1TB Desert", {"storage": "1 TB"}),
    ("iPhone 15 128GB / 256GB", {}),
    ("Laptop Lenovo 16GB RAM SSD 512GB", {"storage": "512 GB"}),
    ("Apple Watch Series 10 46mm Black", {"size": "46 mm", "color": "Black"}),
    ("Obiectiv Canon RF 45mm", {}),
    ("Iphone 15 -128giga", {"storage": "128 GB"}),
    ("ThinkPad T14 I5 RAM16, SSD256", {"storage": "256 GB"}),
    ("ThinkPad T14 16GB 256 SSD", {"storage": "256 GB"}),
])
def test_variant_tags(title, tags):
    from matching import variant_tags
    assert variant_tags(title) == tags


def test_price_trend_of_a_search(monkeypatch):
    items = [_item("Canon EOS R7 body", 5000, 1), _item("Canon EOS R7 kit", 6000, 2)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30}

    def search(price, day, **limits):
        monkeypatch.setattr(db, "local_time", lambda ts=None, fmt="%Y-%m-%d": day if ts is None else "2026-01-01")
        items[0]["price"] = price
        return appmod.finish("Canon EOS R7", appmod.aggregate("Canon EOS R7", {"a": {"items": items}}, {**opts, "limits": limits}, db.DEFAULT_SETTINGS, {}), opts)

    assert search(5000, "2026-05-01")["trend"] == {}
    assert search(4500, "2026-05-02")["trend"] == {}
    assert "trend" not in search(4500, "2026-05-02", min=5500)          # a search with limits says nothing about the product
    assert search(4800, "2026-05-03")["trend"] == {"shop": {"low": 4500, "day": "2026-05-02", "store": "A", "days": 3}}
    assert [p["price"] for p in db.best_points("canon eos r7")["shop"]] == [5000, 4500, 4800]
    assert search(4700, "2026-05-03") and [p["price"] for p in db.best_points("canon eos r7")["shop"]][-1] == 4700
    assert "usual" not in search(4800, "2026-05-04")["trend"]["shop"]     # three earlier days say little
    assert search(4900, "2026-05-05")["trend"]["shop"]["usual"] == 4750   # 5000, 4500, 4700, 4800


def test_new_ads_are_marked_only_where_older_ones_are_known(monkeypatch):
    day = ["2026-05-01"]
    monkeypatch.setattr(db, "local_time", lambda ts=None, fmt="%Y-%m-%d": day[0] if ts is None else "2026-01-01")
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 0, "limit": 30, "sh_ids": {"olx", "pub"}}

    def search(olx, pub=()):
        items = {s: {"items": [{**_item(f"Canon EOS R8 {n}", 4000 + n, n), "url": f"https://{s}.t/{n}", "store_id": s} for n in l]} for s, l in (("olx", olx), ("pub", pub))}
        return [o["url"] for o in appmod.finish("Canon EOS R8", appmod.aggregate("Canon EOS R8", items, opts, db.DEFAULT_SETTINGS, {}), opts)["offers"] if o.get("is_new")]
    assert search([101, 102]) == [] and search([101, 102, 103]) == []     # the first day everything is new
    day[0] = "2026-05-03"
    assert search([101, 104], [101]) == ["https://olx.t/104"]             # the other site is seen for the first time
    assert search([101, 104], [101]) == ["https://olx.t/104"]             # still new during the same day
    day[0] = "2026-05-04"
    assert search([101, 104], [101]) == []


def test_excluded_words_cover_their_synonyms():
    from limits import limit_reason
    for title, word, out in [("iPhone 15 Black", "negru", True), ("iPhone 15 Black", "alb", False), ("Case iPhone 15", "husa", True), ("PS5 Digital", "digital", True)]:
        assert bool(limit_reason(title, {"without": [word]})) is out


@pytest.mark.parametrize("query, title, ok", [
    ("delonghi magnifica s", "De'Longhi Magnifica S – Espressor automat, 15 bari", True),
    ("delonghi magnifica s", "Expresor Cafea Delonghi MagnificaS", True),
    ("delonghi magnifica s", "Espressor De'Longhi Magnifica Evo ECAM290.31SB", False),
    ("trotineta xiaomi 4 pro", "Xiaomi Electric Scooter 4 Pro", True),
    ("trotineta xiaomi 4 pro", "Trotineta electrica Xiaomi mi 4 pro", True),
    ("trotineta xiaomi 4 pro", "Trotineta electrica Xiaomi Electric Scooter 6 Pro", False),
    ("makita ddf485", "Masina de gaurit Makita DDF485Z, 18 V", True),
    ("makita ddf485", "Makita DDF484Z", False),
    ("lg oled c5 55", "Televizor LG OLED evo 55C52LA, 139 cm", True),
    ("lg oled c5 55", "Televizor LG OLED65C52LA, 164 cm", False),
    ("samsung galaxy a56", "Samsung Galaxy A56 Placa cu Conector Incarcare - Microfon", False),
    ("samsung galaxy tab s10", "Tableta Samsung Galaxy Tab S 10.5", False),
    ("saltea 160x200", "Saltea IKEA HYLLESTAD 160 x 200 cm – curățată", True),
    ("saltea 160 x 200", "Saltea Ortopedica 160x200cm", True),
    ("saltea 160x200", "Saltea arcuri 140x200", False),
    ("saltea 160x200", "Topper saltea premium 160x200 cm Swiss Sense", False),
    ("saltea 160x200", "Pat matrimonial 160x200 cu saltea", False),
    ("samsung frame 55", 'Televizor Samsung The Frame QE55LS03HW 139.7 cm (55") 4K', True),
    ("samsung frame 55", "Televizor Samsung The Frame QE65LS03 163 cm", False),
    ("samsung frame 55", "PACHET Samsung The Frame 50” QLED 4K – Philips Hue Play Gradient 55' HDMI Sync Box", False),
    ("pompa submersibila", "Pompa submersibila apa murdara Ruris Expert 350, cu plutitor, 1300 W, carcasa inox, 18 mc/h", True),
    ("iphone 13", "Carcasa inox iPhone 13", False),
    ("centrala termica ariston 24kw", "Centrala Termica Ariston CARES S 24 pe gaz in Condensatie Kit Evacuare Inclus 24 kW Alb", True),
    ("centrala termica ariston 24 kw", "Centrala termica Ariston HS Premium 30kW", False),
    ("generator curent 3kw", "Generator de curent electric monofazic, pe benzina, Panzer GB-30-75DA, 3 kW, 7.5 CP", True),
    ("generator curent 3kw", "Generator curent kipor 1.3 kw", False),
    ("generator curent 3kw", "Generator de curent 3.3 kW inverter", False),
    ("dulap 3 usi", "Dulap dormitor Anda, alb K524, 3 uși, 160 x 58 x 205 cm", True),
    ("dulap 3 usi", "Dulap JENSLEV 96x176 2 uși 3 sertare stejar", False),
    ("motocoasa stihl", "Disc (cutit) motocoasa Stihl, arbusti 200mm", False),
    ("motocoasa stihl", "Motocoasa Stihl FS 55", True),
    ("drujba husqvarna 135", "Semering original rulment ambielaj drujba Husqvarna 135", False),
    ("cort 4 persoane", "Cort camping, 4 persoane, Bestway Pavillo Active Ridge 68091, poliester", True),
    ("cort 4 persoane", "Cort Camping Easycamp Hidra 4 Tip Tunel pentru 4 Persoane Verde", True),
    ("cort 4 persoane", "Cort camping, 6 persoane, Bestway", False),
    ("baterie externa anker 20000", "Acumulator extern Tellur | Baterie externa | 2xUSB | 20000 mAh | Negru", False),
    ("baterie externa anker 20000", "Baterie Externa Anker Zolo 20.000 mAh, 30W", True),
    ("prajitor paine", "Prăjitor pentru pâine", True),
    ("combina frigorifica samsung", "Usa mare combina frigorifica Samsung", False),
    ("philips sonicare 9000", "Periuta de dinti Philips Sonicare DiamondClean 9000 HX9917/88", True),
    ("philips sonicare 9000", "Philips Sonicare DiamondClean 7000", False),
    ("intel nuc", "Mini PC Intel NUC11TNKi3, Intel Core i3", True),
    ("airpods 4 anc", "Apple AirPods 4 USB-C cu Active Noise Cancellation", True),
    ("airpods 4 anc", "Apple AirPods 4 USB-C", False),
    ("asus vivobook 15", "Laptop ASUS VivoBook 15 X515EA – Intel Core i3", True),
    ("aragaz electrolux", "Aragaz pe gaz Electrolux LKG604013X, 4 arzatoare, cuptor pe gaz 59 litri, siguranta plita", True),
    ("frigider beko", "masina de spalat frigider cu congelator uscator de rufe beko indesit bosch artic", False),
    ("anvelope 205 55 r16", "Anvelope noi All Season 205/55R16 Prinx", True),
    ("anvelope 205/55 r16", "Anvelope Iarna 205/55/16 Bridgestone Blizzak LM005", True),
    ("anvelope 205 55 r16", "Anvelope iarna 205/60 R16 Barum", False),
    ("anvelope 205 55 r16", "Anvelope iarna 205/55 R17 Barum", False),
    ("aer conditionat gree 12000", "Aparat Aer Conditionat Gree Pulsar GWH12AGBXB Inverter 12000 BTU", True),
    ("aer conditionat gree 12000", "Aparat Aer Conditionat Gree Pulsar Inverter 9000 BTU", False),
    ("steam deck", "SSD Nvme 2230 1TB Microsoft Surface Steam Deck MSI", False),
    ("steam deck", "Steam Deck LCD 256GB SSD", True),
    ("motorola edge 50", "Lensbaby Edge 50 optic", False),
    ("motorola edge 50", "Edge 50 12GB/512GB", True),
    ("gopro hero 12", "B-AND-W Typ 1000 GoPro Hero 12 negru", False),
    ("iphone se 2022", "iPhone SE2022 stare perfecta", True),
    ("samsung galaxy tab s10", "Tableta Samsung Galaxy Tab S10 + X820 WIFI 12.4inch", True),
    ("stihl ms 180", "Drujbă Stihl Ms 180C", True),
    ("stihl ms 180", "Segmenti drujba Stihl MS 180, 38 mm", False),
    ("asus rog ally", "iVANKY VCA24 Gaming Dock ROG Ally Steam Deck HDMI 2.1", False),
    ("asus rog ally", "Consola Asus Rog Ally Z1 Extreme cu dock", True),
    ("synology ds224+", "Memorie RAM Synology DS218+ DS918+ DS224+", False),
])
def test_names_written_differently_by_stores(query, title, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) is ok


def test_vtex_stores_refuse_some_signs():
    from stores import build_url
    assert "ft=synology%20ds224&" in build_url("https://www.f64.ro/api/catalog_system/pub/products/search/?ft={q}&_from=0", "synology ds224+")
    assert build_url("https://altex.ro/cauta/?q={q+}", "ds224+").endswith("ds224%2B")


def test_ads_from_the_users_city_pass_the_per_store_limit():
    items = [{**_item(f"Canon EOS R10 {n}", 3000 + n, n), "location": place} for n, place in enumerate(("Iași", "Oradea, Bihor", "Bucuresti", "Cluj-Napoca", "Oradea"))]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 1, "limit": 30, "sh_ids": {"a"}, "near": "Cluj, iasi,ab"}
    d = appmod.aggregate("canon eos r10", {"a": {"items": items}}, opts, db.DEFAULT_SETTINGS, {})
    assert [(o["location"], bool(o.get("near"))) for o in d["offers"]] == [("Iași", True), ("Oradea, Bihor", False), ("Cluj-Napoca", True)]


def test_ordinary_words_are_not_corrected_to_product_names():
    from matching import correct_query
    seen = {"core": 50, "placa": 9, "boxe": 20, "samsung": 99}
    for q in ("cort 4 persoane", "placaj 18mm", "saltea 160x200", "chiuveta granit"):
        assert correct_query(q, seen) == q
    assert correct_query("samsng galaxy", seen) == "samsung galaxy"
