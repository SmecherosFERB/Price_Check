import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def test_fetch_store_retries_with_short_query(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod

    calls = []

    async def fake_fetch(store, q, settings, use_cache=True):
        calls.append(q)
        items = [{"title": "Samsung Galaxy S24 256GB Negru", "price": 3000, "url": "u"}] if q == "samsung galaxy s24" else []
        return {"items": items, "error": None, "seconds": 0.5, "source": "live"}

    monkeypatch.setattr(appmod.fetcher, "fetch", fake_fetch)
    res = asyncio.run(appmod.fetch_store({"id": "x"}, "samsung galaxy s24 256gb negru", {}))
    assert calls == ["samsung galaxy s24 256gb negru", "samsung galaxy s24"]
    assert res["relaxed"] == "samsung galaxy s24" and len(res["items"]) == 1


def test_fetch_store_no_retry_on_error(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    calls = []

    async def fake_fetch(store, q, settings, use_cache=True):
        calls.append(q)
        return {"items": [], "error": "blocked by anti-bot (403)", "seconds": 0.1, "source": "live"}

    monkeypatch.setattr(appmod.fetcher, "fetch", fake_fetch)
    asyncio.run(appmod.fetch_store({"id": "x"}, "samsung galaxy s24 256gb negru", {}))
    assert calls == ["samsung galaxy s24 256gb negru"]


def test_fetch_store_tries_without_brand_last(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    calls = []

    async def fake_fetch(store, q, settings, use_cache=True):
        calls.append(q)
        items = [{"title": "Galaxy S24 256GB Negru", "price": 3000, "url": "u"}] if q == "galaxy s24" else []
        return {"items": items, "error": None, "seconds": 0.2, "source": "live"}

    monkeypatch.setattr(appmod.fetcher, "fetch", fake_fetch)
    res = asyncio.run(appmod.fetch_store({"id": "x"}, "samsung galaxy s24 256gb negru", {}))
    assert calls == ["samsung galaxy s24 256gb negru", "samsung galaxy s24", "galaxy s24"]
    assert res["relaxed"] == "galaxy s24"


def test_a_store_that_uses_another_name_is_asked_again(monkeypatch):
    import app
    asked = []

    async def fake(s, q, settings, use_cache=True):
        asked.append(q)
        title = "Masina de gaurit Bosch PSB 500" if "gaurit" in q else "Burghie Bosch"
        return {"items": [{"title": title, "price": 100.0}], "error": None, "seconds": 0.1, "source": "live"}
    monkeypatch.setattr(app.fetcher, "fetch", fake)
    res = asyncio.run(app.fetch_store({"id": "x"}, "bormasina bosch", {"relaxed_retry": True}))
    assert asked == ["bormasina bosch", "masina de gaurit bosch"] and res["relaxed"] == "masina de gaurit bosch" and len(res["items"]) == 2
    asked.clear()
    asyncio.run(app.fetch_store({"id": "x", "kind": "sh"}, "bormasina bosch", {"relaxed_retry": True}))
    asyncio.run(app.fetch_store({"id": "x"}, "bormasina bosch", {"relaxed_retry": False}))
    assert asked == ["bormasina bosch"] * 2


def test_a_code_with_a_slash_is_asked_without_it(monkeypatch):
    import app
    asked = []

    async def fake(s, q, settings, use_cache=True):
        asked.append(q)
        return {"items": [], "error": None, "seconds": 0.1, "source": "live"}
    monkeypatch.setattr(app.fetcher, "fetch", fake)
    for q in ("philips hd9880/90", "samsung sm-s921b/ds", "iphone 15 128/256", "philips airfryer hd9880"):
        asyncio.run(app.fetch_store({"id": "x"}, q, {"relaxed_retry": True}))
        assert "friteuza" not in " ".join(asked)  # the code is enough, no second name is tried
    assert asked[0] == "philips hd9880" and "samsung sm-s921b" in asked and "iphone 15 128/256" in asked


def test_never_more_than_two_extra_requests(monkeypatch):
    import app
    asked = []

    async def fake(s, q, settings, use_cache=True):
        asked.append(q)
        return {"items": [], "error": None, "seconds": 0.1, "source": "live"}
    monkeypatch.setattr(app.fetcher, "fetch", fake)
    for q in ("bormasina bosch gsr 120 albastru", "frigider samsung 256gb negru rb38", "samsung galaxy s24 256gb negru"):
        asked.clear()
        asyncio.run(app.fetch_store({"id": "x"}, q, {"relaxed_retry": True}))
        assert 1 <= len(asked) <= 3, asked
