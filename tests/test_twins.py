"""The same model at other stores, recognised by the code of its maker."""
import app
import twins
import pytest


def o(title, price, store="a", **more):
    return {"title": title, "price": price, "store_id": store, "store": store.upper(), "url": f"https://{store}.ro/{price}", "sh": False,
            "out_of_stock": False, **more}


@pytest.mark.parametrize("title,found", [
    ("Friteuza Philips Airfryer NA230/00 1700W 6.2l", {"NA230": "00"}),
    ("Router TP-Link Archer AX55 AX3000 Wi-Fi 6 USB3.0", {}),
    ("Laptop Lenovo LOQ 15IRX9 i7-13700H RTX4060 16GB DDR5 512GB", {}),
    ("Laptop Lenovo LOQ 15IRX9 83DV00ABRM", {"83DV00ABRM": ""}),
    ("Televizor Samsung QE55S90DAEXXH 4K 120HZ HDR10", {"QE55S90DAEXXH": ""}),
    ("Cuptor electric incorporabil Hansa BOEI68161, 62 l", {"BOEI68161": ""}),
    ("Boxa JBL Flip 6 IP67 4800MAH", {}), ("SSD Samsung 990 Pro MZ-V9P2T0BW 2TB", {"MZV9P2T0BW": ""}),
])
def test_codes(title, found):
    assert twins.codes(title) == found


def test_same_model_at_other_stores():
    a = o("Philips Airfryer Seria 2000 NA230/00 6.2l", 491, "a")
    b = o("PHILIPS NA230 Airfryer negru", 520, "b")
    offers = [a, b, o("PHILIPS NA230/90 Airfryer", 500, "c"), o("Philips NA230/00 Airfryer", 530, "b"),
              o("Philips NA230/00 Airfryer resigilat", 300, "d", refurbished=True), o("Vand Philips NA230/00", 200, "e", sh=True),
              o("Philips NA230/00 Airfryer + set accesorii", 510, "f"), o("Philips NA230/00 Airfryer", 9999, "g")]
    twins.mark(offers, offers)
    assert [x["price"] for x in a["same"]] == [520]
    assert [x["price"] for x in b["same"]] == [491, 500]
    assert not any("same" in x for x in offers[4:])


@pytest.mark.parametrize("a,b", [
    ("Samsung Galaxy S24 SM-S921B 128GB", "Samsung Galaxy S24 SM-S921B 256GB"),
    ("Kingston KF552C40 16GB", "Kingston KF552C40 32GB"),
    ("Philips HD9252/90", "Tefal HD9252 capac"),
])
def test_not_the_same(a, b):
    assert not twins.same(o(a, 100), o(b, 100))


def test_one_store_under_two_names():
    a = o("Aragaz Hansa BOEI68161 inox", 900, "vexio")
    b = o("Aragaz Hansa BOEI68161", 950, "shopmania", seller="vexio.ro")
    twins.mark([a, b], [a, b])
    assert "same" not in a and "same" not in b


def test_in_a_search(monkeypatch):
    item = lambda t, p, s: {**o(t, p, s), "refurbished": False, "old_price": None, "image": None, "stock": None}
    results = {"a": {"items": [item("Philips Airfryer NA230/00", 491.0, "a")]}, "b": {"items": [item("Airfryer Philips NA230/00 negru", 520.0, "b")]}}
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 3, "limit": 30}
    run = lambda q: app.aggregate(q, results, opts, app.db.settings(), {"a": "A", "b": "B"})["offers"]
    assert [x["same"][0]["price"] for x in run("airfryer philips")] == [520.0, 491.0]
    assert not any("same" in x for x in run("philips na230/00"))  # there every offer is that model


@pytest.mark.parametrize("title,search", [
    ("Friteuza cu Aer Cald Philips Airfryer Seria 2000 NA230/00 1700W", "philips na230/00"),
    ("Televizor MiniLED SAMSUNG Smart UE55M70HAUXXH Seria M70H", "samsung ue55m70hauxxh"),
    ("Aspirator robot DREAME L10 Ultra", None), ("Laptop Lenovo LOQ 15IRX9 i7-13700H", None),
    ("Laptop Lenovo LOQ 15IRX9 83DV00ABRM", "lenovo 83dv00abrm"),
    ("Produs nou BOEI68161", "boei68161"),
])
def test_what_to_search_for_one_model(title, search):
    assert twins.search_for(title) == search
    assert not search or app.reject_reason(title, search, False) is None
