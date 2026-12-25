"""Failures that must not break the app: mixed-up store tests, errors mid-search, broken transactions."""
import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import db
import fetcher


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    appmod.db.seed_stores(appmod.BUILTIN_STORES)
    appmod._hits.clear()
    return TestClient(appmod.app)


def test_stores_tested_at_the_same_time_do_not_share_results(client, monkeypatch):
    """Three links analysed together must each be judged on their own answer."""
    import app as appmod

    async def analyse(_client, url, _headers):
        host = url.split("//")[1].strip("/")
        return {"name": host, "homepage": "https://" + host, "platform": "generic",
                "search_url": f"https://{host}/s?q={{q+}}", "notes": None, "kind": "shop"}

    async def fake_fetch(store, q, settings, use_cache, respect_cooldown):
        await asyncio.sleep(0.05)
        good = "good" in store["search_url"]
        return {"items": [{"title": "Samsung TV", "price": 1.0, "url": "https://x/1"}] if good else [],
                "error": None, "seconds": 0.1, "source": "live"}

    monkeypatch.setattr(appmod.detect, "analyse", analyse)
    monkeypatch.setattr(fetcher, "_fetch", fake_fetch)
    r = client.post("/api/admin/stores/detect", json={
        "urls": "https://good-one.example\nhttps://empty-one.example", "save": False}).json()["results"]
    assert [x["found"] for x in r] == [1, 0]


def test_the_same_link_pasted_twice_is_added_once(client, monkeypatch):
    import app as appmod

    async def analyse(_client, url, _headers):
        return {"name": "Twice", "homepage": "https://twice.example", "platform": "generic",
                "search_url": "https://twice.example/s?q={q+}", "notes": None, "kind": "shop"}

    async def fake_fetch(store, q, settings, use_cache, respect_cooldown):
        return {"items": [], "error": None, "seconds": 0.1, "source": "live"}

    monkeypatch.setattr(appmod.detect, "analyse", analyse)
    monkeypatch.setattr(fetcher, "_fetch", fake_fetch)
    client.post("/api/admin/stores/detect", json={"urls": "https://twice.example\nhttps://www.twice.example/x"})
    assert sum(s["homepage"] == "https://twice.example" for s in db.stores()) == 1


def test_stream_ends_even_if_a_store_crashes(client, monkeypatch):
    import app as appmod

    async def boom(s, q, settings, use_cache=True):
        raise RuntimeError("parser exploded")

    monkeypatch.setattr(appmod, "fetch_store", boom)

    def read():
        with client.stream("GET", "/api/search", params={"q": "iphone 16", "stream": 1, "stores": "itgalaxy"}) as r:
            return [json.loads(x) for x in r.iter_lines() if x]

    events = read()
    assert events[-1]["type"] == "final"
    assert events[-1]["stores"][0]["error"]


def test_a_failed_write_does_not_block_the_next_ones():
    with pytest.raises(Exception):
        db.record_prices([{"url": "https://x/1", "store": "A", "title": "t", "price": object()}])
    db.record_prices([{"url": "https://x/ok", "store": "A", "title": "t", "price": 10.0}])
    assert db.history_points("https://x/ok")[0]["price"] == 10.0


def test_backup_keeps_second_hand_sites(client):
    data = client.get("/api/admin/export").json()
    olx = next(s for s in data["stores"] if s["id"] == "olx")
    assert olx["kind"] == "sh" and olx["verified"]


def test_import_ignores_broken_entries(client):
    r = client.post("/api/admin/import", json={"stores": ["x", 5, {"name": 7, "search_url": 3}], "watches": ["y"]})
    assert r.status_code == 200 and r.json()["skipped"] == 3


def test_password_with_diacritics_does_not_crash(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "parolă")
    db.x("DELETE FROM settings WHERE key='admin_password'")
    assert db.check_admin_password("parolă") and not db.check_admin_password("greșit")


def test_links_that_are_not_web_pages_are_dropped():
    from stores import parse_store
    body = json.dumps({"resources": {"results": {"products": [
        {"title": "Bad", "url": "javascript:alert(1)", "price": "10.00", "available": True},
        {"title": "Good", "url": "/p/good", "price": "10.00", "available": True, "image": "javascript:x"}]}}})
    items = parse_store("shopify", body, "https://shop.example/")
    assert [i["title"] for i in items] == ["Good"] and not items[0]["image"]


def test_pause_hour_is_romanian_time():
    ts = 1767225600  # 2026-01-01 00:00 UTC
    assert db.local_time(ts, "%H:%M") == "02:00"


def test_font_and_icons_come_from_the_app_itself(client):
    """The pages may load nothing from outside, so the font has to be served here."""
    for name, kind in (("figtree.woff2", "font/woff2"), ("figtree-ext.woff2", "font/woff2"),
                       ("favicon.ico", "image/svg+xml"), ("icon-192.png", "image/png")):
        r = client.get("/" + name)
        assert r.status_code == 200 and r.headers["content-type"] == kind and len(r.content) > 200, name
    for page in ("/", "/admin"):
        html = client.get(page).text
        assert "url(figtree.woff2)" in html and "fonts.googleapis" not in html


def test_what_a_built_in_store_sells_follows_the_update(client):
    import db
    import stores
    db.x("UPDATE stores SET sells='games' WHERE id='jocurinoi'")
    db.seed_stores(stores.BUILTIN_STORES, stores.FIXED_TEMPLATES)
    assert db.store("jocurinoi")["sells"] == "games,tv-audio"
    db.update_store("jocurinoi", {"sells": "toys"})  # chosen by the user: stays
    db.seed_stores(stores.BUILTIN_STORES, stores.FIXED_TEMPLATES)
    assert db.store("jocurinoi")["sells"] == "toys"


@pytest.mark.parametrize("price,seen", [("1299.90", 1299.9), ("1.299,90 lei", 1299.9), ("3499", 3499), ("", None), ("abc", None), ("0", None), ("-5", None), ("99999999999", None)])
def test_a_link_can_come_with_the_price_of_its_page(client, price, seen):
    r = client.get("/api/link", params={"url": "https://www.shop.ro/telefon-samsung-galaxy-s24-128gb", "price": price}).json()
    assert r["site"] == "shop.ro" and "samsung galaxy s24" in r["q"] and r["version"] == {}  # already in the search
    page = client.get("/api/link", params={"url": "https://www.shop.ro/p/1", "title": "Telefon Samsung Galaxy S24, 5G, 256GB, Black"}).json()
    assert page["version"] == {"storage": "256 GB"}
    assert r["price"] == (seen if price != "-5" else 5)


def test_a_store_that_answers_only_at_www():
    import asyncio

    import httpx

    import detect

    def answer(request):
        if request.url.host == "magazin.ro":
            raise httpx.ConnectError("no such host")
        return httpx.Response(200, html='<title>Magazin</title><form action="/cauta"><input type="search" name="q"></form>')

    async def go(url):
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as c:
            return await detect.analyse(c, url, {})
    info = asyncio.run(go("magazin.ro"))
    assert info["search_url"] == "https://www.magazin.ro/cauta?q={q+}" and info["homepage"] == "https://www.magazin.ro" and info["notes"] is None
