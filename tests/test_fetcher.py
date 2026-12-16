"""Protectiile la cereri: pauza la blocare, Retry-After, cache, rezultate vechi, o singura cerere comuna."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import httpx

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import db  # noqa: E402
import fetcher  # noqa: E402

SHOPIFY_OK = ('{"resources":{"results":{"products":[{"title":"Canon EOS R50","price":"2999.00",'
              '"url":"/products/r50","available":true}]}}}')


def make_store(sid):
    db.x("DELETE FROM stores WHERE id=?", (sid,))
    db.x("INSERT INTO stores(id,name,search_url,platform,color) VALUES(?,?,?,?,?)",
         (sid, sid, f"https://{sid}.test/search/suggest.json?q={{q}}", "shopify", "#000"))
    return db.store(sid)


def run(coro):
    return asyncio.run(coro)


def settings(**kw):
    s = db.settings()
    s.update({"per_host_interval": 0, "retries": 1, **kw})
    return s


def with_transport(handler):
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher.clear_cache()


def test_ok_then_cache():
    calls = []
    with_transport(lambda req: calls.append(1) or httpx.Response(200, text=SHOPIFY_OK))
    s = make_store("okshop")
    first = run(fetcher.fetch(s, "canon", settings()))
    second = run(fetcher.fetch(s, "canon", settings()))
    assert first["source"] == "live" and first["items"][0]["price"] == 2999.0
    assert second["source"] == "cache" and len(calls) == 1


def test_block_puts_store_on_pause_with_retry_after_and_uses_stale():
    state = {"code": 200}
    with_transport(lambda req: httpx.Response(state["code"], text=SHOPIFY_OK if state["code"] == 200 else "no",
                                              headers={"Retry-After": "600"}))
    s = make_store("blockshop")
    run(fetcher.fetch(s, "canon", settings()))                       # rezultate bune in cache
    state["code"] = 429
    res = run(fetcher.fetch(s, "canon", settings(cache_ttl=0)))      # magazinul ne limiteaza
    assert res["source"] == "stale" and res["items"] and "429" in res["error"]
    paused = db.store("blockshop")
    assert paused["cooldown_until"] > __import__("time").time() + 500  # a respectat Retry-After
    again = run(fetcher.fetch(paused, "canon", settings(cache_ttl=0)))
    assert "pauză" in again["error"]                                  # nu l-am mai intrebat


def test_no_retry_on_block_but_retry_on_5xx():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503 if len(calls) == 1 else 200, text=SHOPIFY_OK)
    with_transport(handler)
    res = run(fetcher.fetch(make_store("flaky"), "canon", settings()))
    assert res["items"] and len(calls) == 2


def test_same_search_shares_one_request():
    calls = []

    async def handler(req):
        calls.append(1)
        await asyncio.sleep(0.05)
        return httpx.Response(200, text=SHOPIFY_OK)
    s = make_store("shared")

    async def both():
        fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        fetcher.clear_cache()
        return await asyncio.gather(fetcher.fetch(s, "canon", settings()), fetcher.fetch(s, "canon", settings()))
    a, b = asyncio.run(both())
    assert a["items"] and b["items"] and len(calls) == 1
