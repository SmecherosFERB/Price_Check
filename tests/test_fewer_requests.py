"""Mai putine cereri catre magazine (limita pe ora, cache pentru cautari populare, 304) si rezerva ShopMania."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import db  # noqa: E402
import fetcher  # noqa: E402

OK = ('{"resources":{"results":{"products":[{"title":"Canon EOS R50","price":"2999.00",'
      '"url":"/products/r50","available":true}]}}}')


def make_store(sid):
    db.x("DELETE FROM stores WHERE id=?", (sid,))
    db.x("INSERT INTO stores(id,name,search_url,platform,color) VALUES(?,?,?,?,?)",
         (sid, sid, f"https://{sid}.test/search/suggest.json?q={{q}}", "shopify", "#000"))
    return db.store(sid)


def settings(**kw):
    s = db.settings()
    s.update({"per_host_interval": 0, "retries": 0, **kw})
    return s


def transport(handler):
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher.clear_cache()
    fetcher._host_hits.clear()
    fetcher._popular.clear()


def test_hourly_limit_stops_asking_the_store():
    calls = []
    transport(lambda req: calls.append(1) or httpx.Response(200, text=OK))
    s = make_store("hourly")
    st = settings(store_max_per_hour=2, cache_ttl=0)
    for q in ("canon a", "canon b"):
        assert asyncio.run(fetcher.fetch(s, q, st))["source"] == "live"
    third = asyncio.run(fetcher.fetch(s, "canon c", st))
    assert len(calls) == 2 and "pe oră" in third["error"] and third["source"] == "skipped"
    assert db.store("hourly")["fail_streak"] == 0  # limita noastra nu e o eroare a magazinului


def test_not_modified_reuses_results_without_download():
    seen = []

    def handler(req):
        seen.append(req.headers.get("if-none-match"))
        if req.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text=OK, headers={"ETag": '"v1"'})
    transport(handler)
    s = make_store("etag")
    first = asyncio.run(fetcher.fetch(s, "canon", settings(cache_ttl=0)))
    again = asyncio.run(fetcher.fetch(s, "canon", settings(cache_ttl=0)))
    assert seen == [None, '"v1"'] and again["source"] == "cache" and again["items"] == first["items"]


def test_popular_searches_stay_longer_in_cache():
    calls = []
    transport(lambda req: calls.append(1) or httpx.Response(200, text=OK))
    s = make_store("popular")
    for _ in range(3):
        db.log_search("canon r50", "canon r50", 1)
    st = settings(cache_ttl=0, popular_cache_ttl=3600)
    asyncio.run(fetcher.fetch(s, "canon r50", st))
    assert asyncio.run(fetcher.fetch(s, "canon r50", st))["source"] == "cache" and len(calls) == 1
    asyncio.run(fetcher.fetch(s, "canon r6", st))  # cautare rara: cache-ul normal (0) => cerere noua
    asyncio.run(fetcher.fetch(s, "canon r6", st))
    assert len(calls) == 3


def test_watch_hours():
    assert db.hour_allowed("", 13) and db.hour_allowed("1-7", 1) and db.hour_allowed("1-7", 7)
    assert not db.hour_allowed("1-7", 8)
    assert db.hour_allowed("22-6", 23) and db.hour_allowed("22-6", 3) and not db.hour_allowed("22-6", 12)
    with pytest.raises(ValueError):
        db.save_settings({"watch_hours": "noaptea"})


def test_merchant_names_match_store_names():
    import app as appmod
    k = appmod.merchant_key
    assert k("eMAG.ro") == k("eMAG") == k("https://www.emag.ro") == "emag"
    assert k("PC Garage") == k("pcgarage.ro") and k("CEL.ro") == k("CEL") == "cel"


def test_blocked_store_gets_prices_from_shopmania(monkeypatch):
    import app as appmod
    q = "canon eos r50"
    stores = [{"id": "emag", "name": "eMAG", "color": "#00f", "homepage": "https://www.emag.ro",
               "search_url": "https://www.emag.ro/search/{q}", "platform": "emag", "comparator": 0, "kind": "shop"},
              {"id": "flanco", "name": "Flanco", "color": "#0af", "homepage": "https://www.flanco.ro",
               "search_url": "https://www.flanco.ro/x?q={q+}", "platform": "magento", "comparator": 0, "kind": "shop"},
              {"id": "shopmania", "name": "ShopMania", "color": "#f40", "homepage": "https://www.shopmania.ro",
               "search_url": "https://www.shopmania.ro/shopping?q={q+}", "platform": "shopmania", "comparator": 1}]
    results = {
        "emag": {"items": [], "error": "blocat anti-bot (403)", "source": "live"},
        "flanco": {"items": [], "error": "în pauză până la 18:00", "source": "skipped"},
        "shopmania": {"items": [
            {"title": "Canon EOS R50 Body", "price": 3100, "url": "https://www.shopmania.ro/aparate/p-1",
             "price_from": True, "seller": "7 pe ShopMania"},
            {"title": "Canon EOS R50 Kit", "price": 3500, "url": "https://www.shopmania.ro/aparate/p-2",
             "price_from": False, "seller": "Flanco"},
            {"title": "Husa Canon EOS R50", "price": 50, "url": "https://www.shopmania.ro/huse/p-3",
             "price_from": True, "seller": "3 pe ShopMania"}], "error": None, "source": "live"}}
    opened = []

    async def fake_page(url, settings, parser, timeout=None):
        opened.append(url)
        return [{"store": "eMAG.ro", "title": "Canon EOS R50 Body", "price": 3199.0, "stock": "în stoc"},
                {"store": "altex.ro", "title": "Canon EOS R50 Body", "price": 3150.0, "stock": "în stoc"}]
    monkeypatch.setattr(appmod.fetcher, "fetch_page", fake_page)
    asyncio.run(appmod.comparator_fallback(q, results, stores, db.settings(), __import__("time").time() + 10))
    assert opened == ["https://www.shopmania.ro/aparate/p-1"]  # husa nu e deschisa
    emag = results["emag"]
    assert emag["source"] == "comparator" and emag["items"][0]["price"] == 3199.0
    assert emag["items"][0]["via"] == "ShopMania" and emag["items"][0]["store_id"] == "emag"
    assert results["flanco"]["items"][0]["price"] == 3500  # oferta unui singur magazin, fara pagina in plus
    assert "altex" not in results  # Altex nu era blocat: nu adaugam nimic


def test_fallback_can_be_turned_off(monkeypatch):
    import app as appmod
    results = {"emag": {"items": [], "error": "x"}}
    st = {**db.settings(), "comparator_fallback": False}
    asyncio.run(appmod.comparator_fallback("q", results, [{"id": "emag"}], st, 0))
    assert results == {"emag": {"items": [], "error": "x"}}
