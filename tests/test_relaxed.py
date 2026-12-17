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
