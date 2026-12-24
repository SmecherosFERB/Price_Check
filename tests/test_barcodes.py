import pytest

import barcodes


@pytest.mark.parametrize("text,code", [
    ("8806094215021", "8806094215021"), ("8 806094 215021", "8806094215021"), ("5099206091849", "5099206091849"), ("96385074", "96385074"),
    ("036000291452", "036000291452"), ("8806094215022", None), ("0000000000000", None), ("12345678901234", None), ("iphone 15", None), ("", None),
    ("20242025", None), ("0722123456", None)])
def test_what_is_a_barcode(text, code):
    assert barcodes.read(text) == code


@pytest.mark.parametrize("titles,name", [
    (["SSD 990 PRO 1TB PCI Express 4.0 x4 M.2 2280", "SAMSUNG 1TB 990 PRO M.2 PCIe M.2 2280 MZ-V9P1T0BW"], "SAMSUNG 990 PRO 1TB"),
    (["Mouse Logitech M190, Wireless, albastru"], "Logitech M190"),
    (["Hârtie foto pentru imprimantă Insta360", "Perie de schimb pentru aspirator Xiaomi"], None), ([], None)])
def test_the_name_behind_it(titles, name):
    assert barcodes.name_from(titles) == name


def test_api(monkeypatch):
    from fastapi.testclient import TestClient
    import app as appmod
    import db
    db.seed_stores(appmod.BUILTIN_STORES)
    appmod._codes.clear()
    asked = []

    async def fetch(store, q, settings, **_):
        asked.append(q)
        found = q == "5099206091849"
        return {"items": [{"title": "Mouse Logitech M190, Wireless, albastru", "price": 1, "url": "https://x.ro"}] if found else [], "error": None}
    monkeypatch.setattr(appmod.fetcher, "fetch", fetch)
    c = TestClient(appmod.app)
    assert c.get("/api/barcode", params={"code": "5099206091849"}).json() == {"code": "5099206091849", "q": "Logitech M190"}
    assert c.get("/api/barcode", params={"code": "5 099206 091849"}).json()["q"] == "Logitech M190" and len(asked) == 1  # remembered
    assert c.get("/api/barcode", params={"code": "96385074"}).status_code == 404
    assert c.get("/api/barcode", params={"code": "123"}).status_code == 400
