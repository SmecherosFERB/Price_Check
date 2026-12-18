"""Suggested Romanian stores: tested from the user's server, added only when they return products."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def _setup(monkeypatch, tmp_path, outcomes):
    """outcomes: store name -> list of items, or an error string (the fake network answer)."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    import fetcher

    async def fake_analyse(client, url, headers):
        host = url.split("//")[1].split("/")[0].replace("www.", "")
        return {"name": host, "homepage": "https://" + host, "platform": "generic",
                "search_url": f"https://{host}/search?q={{q+}}", "notes": None, "kind": "shop"}

    async def fake_fetch(store, q, settings, use_cache=True, respect_cooldown=True):
        out = outcomes[store["name"]]
        if isinstance(out, str):
            return {"items": [], "error": out, "seconds": 0.1, "source": "live"}
        return {"items": out, "error": None, "seconds": 0.1, "source": "live"}

    monkeypatch.setattr(appmod.detect, "analyse", fake_analyse)
    monkeypatch.setattr(fetcher, "fetch", fake_fetch)
    return TestClient(appmod.app), appmod


def test_working_store_is_added_and_blocked_one_is_not(monkeypatch, tmp_path):
    item = {"title": "Televizor Samsung 55", "price": 2000.0, "url": "https://x/tv"}
    c, appmod = _setup(monkeypatch, tmp_path, {"Elefant": [item], "Decathlon": "blocked by anti-bot (403, Cloudflare)"})
    ok = c.post("/api/admin/stores/suggested/elefant").json()
    assert ok["status"] == "added" and ok["found"] == 1
    blocked = c.post("/api/admin/stores/suggested/decathlon").json()
    assert blocked["status"] == "failed" and "Cloudflare" in blocked["error"]
    import db
    names = {s["name"] for s in db.stores()}
    assert "Elefant" in names and "Decathlon" not in names
    added = next(s for s in db.stores() if s["name"] == "Elefant")
    assert added["verified"] and added["enabled"] and (added["kind"] or "shop") == "shop"


def test_already_added_store_is_reported_not_duplicated(monkeypatch, tmp_path):
    item = {"title": "Televizor", "price": 100.0, "url": "https://x/tv"}
    c, appmod = _setup(monkeypatch, tmp_path, {"Kaufland": [item]})
    assert c.post("/api/admin/stores/suggested/kaufland").json()["status"] == "added"
    assert c.post("/api/admin/stores/suggested/kaufland").json()["status"] == "exists"
    listing = {s["id"]: s for s in c.get("/api/admin/stores/suggested").json()}
    assert listing["kaufland"]["exists"] and not listing["metro"]["exists"]
    assert c.post("/api/admin/stores/suggested/nope").status_code == 404


def test_store_with_no_products_is_not_added(monkeypatch, tmp_path):
    c, appmod = _setup(monkeypatch, tmp_path, {"Libris": []})
    r = c.post("/api/admin/stores/suggested/libris").json()
    assert r["status"] == "failed" and "no products" in r["error"]
    import db
    assert "Libris" not in {s["name"] for s in db.stores()}
