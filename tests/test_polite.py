"""Being polite after a refusal: longer and longer pauses, check pages recognised, redirects controlled."""
import asyncio
import time

import httpx
import pytest

from test_fetcher import SHOPIFY_OK, make_store, run, settings, with_transport

import db
import fetcher
import fx
import stores

CHECK = "<html><head><title>Just a moment...</title></head><body>cf-chl</body></html>"


@pytest.fixture(autouse=True)
def fresh():
    fetcher._inflight.clear()
    fetcher._host_sem.clear(), fetcher._host_limit.clear(), fetcher._host_lock.clear()
    yield


def test_repeated_blocks_make_the_pause_longer_and_success_resets_it():
    state = {"code": 403}
    with_transport(lambda req: httpx.Response(state["code"], text=SHOPIFY_OK if state["code"] == 200 else "no"))
    make_store("longpause")
    pauses = []
    for i in range(5):
        run(fetcher.fetch(db.store("longpause"), f"canon {i}", settings(), respect_cooldown=False))
        pauses.append(round((db.store("longpause")["cooldown_until"] - time.time()) / 60))
    assert pauses == [15, 60, 360, 1440, 1440]
    state["code"] = 200
    run(fetcher.fetch(db.store("longpause"), "canon x", settings(), respect_cooldown=False))
    s = db.store("longpause")
    assert s["pause_streak"] == 0 and not s["cooldown_until"]


def test_longest_pause_is_a_setting():
    assert db.pause_seconds(900, 3, 3600) == 3600
    assert db.pause_seconds(900, 3, 60) == 900  # never shorter than the first pause


def test_check_page_with_status_200_is_a_block_not_an_empty_result():
    with_transport(lambda req: httpx.Response(200, text=CHECK, headers={"cf-mitigated": "challenge"}))
    res = run(fetcher.fetch(make_store("checker"), "canon", settings()))
    assert "blocked" in res["error"] and "Cloudflare" in res["error"]
    assert db.store("checker")["cooldown_until"] > time.time()


def test_ordinary_empty_page_is_not_a_block():
    page = "<title>aspirator robot - Rezultate cautare</title><script src='https://www.google.com/recaptcha/api.js'></script>"
    assert fetcher.check_page(200, {}, page + "x" * 30000) is None
    assert fetcher.check_page(200, {}, page) is None


def test_manual_test_does_not_pause_the_store():
    with_transport(lambda req: httpx.Response(403, text="no"))
    s = make_store("manual")
    for _ in range(5):
        run(fetcher.probe(s, "canon", settings()))
    assert not db.store("manual")["cooldown_until"]


def test_refused_page_is_not_asked_again():
    calls = []
    with_transport(lambda req: calls.append(1) or httpx.Response(403, text="no"))
    for i in range(3):
        out, err = run(fetcher.read_page(f"https://ads.test/{i}", settings(), lambda h, u: h))
        assert out is None and err
    assert len(calls) == 1 and "paused" in err


def test_page_redirect_to_another_site_is_not_followed():
    asked = []

    def handler(req):
        asked.append(str(req.url))
        return httpx.Response(302, headers={"Location": "http://192.168.1.1/admin"})
    with_transport(handler)
    out, err = run(fetcher.read_page("https://ads.test/x", settings(), lambda h, u: h,
                                     allow=lambda u: stores.host_of(u) == "ads.test"))
    assert out is None and "another site" in err and asked == ["https://ads.test/x"]


ECB = """<Cube><Cube time='2026-12-22'><Cube currency='USD' rate='1.0690'/><Cube currency='GBP' rate='0.83609'/>
<Cube currency='RON' rate='5.3490'/></Cube></Cube>"""


def test_daily_rates():
    day, rates = fx.parse_ecb(ECB)
    assert day == "2026-12-22" and rates["EUR"] == 5.349 and rates["USD"] == pytest.approx(5.0037, abs=1e-3)
    assert fx.parse_ecb("<html>maintenance</html>") == (None, {})
    assert fx.parse_ecb(ECB.replace("5.3490", "53490"))[1] == {}  # an absurd value is ignored


def test_rates_survive_a_restart(monkeypatch):
    monkeypatch.setattr(fx, "info", {"date": None, "checked": 0.0})
    before = dict(stores.FX_RON)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=ECB))) as c:
            await fx.refresh(c)
    try:
        asyncio.run(go())
        stores.FX_RON["EUR"] = 1
        fx.load()
        assert stores.FX_RON["EUR"] == 5.349 and fx.info["date"] == "2026-12-22"
    finally:
        stores.FX_RON.clear()
        stores.FX_RON.update(before)


def test_results_survive_a_restart(monkeypatch):
    db.seed_stores([{"id": "keep1", "name": "Keep1", "search_url": "https://keep1.ro/?q={q}", "platform": "shopify", "color": "#000000"}])
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, headers={"etag": "v1"}, json={"resources": {"results": {"products": [
            {"title": "Canon EOS R50 Body", "price": "3000.00", "url": "/products/r50", "available": True}]}}})
    monkeypatch.setattr(fetcher, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    fetcher.clear_cache()
    settings = {**db.settings(), "per_host_interval": 0}
    fetcher.load_cache(86400)  # the first start only notes which code reads the stores
    first = asyncio.run(fetcher.fetch(db.store("keep1"), "canon eos r50", settings))
    assert first["source"] == "live" and len(calls) == 1

    fetcher._cache.clear()  # a restart: the memory is gone
    fetcher.load_cache(86400)
    again = asyncio.run(fetcher.fetch(db.store("keep1"), "Canon EOS R50", settings))
    assert again["source"] == "cache" and again["items"] == first["items"] and len(calls) == 1

    db.set_value("results_version", "older parser")  # the code that reads stores has changed
    fetcher._cache.clear()
    fetcher.load_cache(86400)
    assert not fetcher._cache

    asyncio.run(fetcher.fetch(db.store("keep1"), "canon eos r50", settings))
    fetcher.forget_store("keep1")  # its address was edited
    assert not [k for k in fetcher._cache if k[0] == "keep1"] and not db.q("SELECT 1 FROM results WHERE store_id='keep1'")


def test_only_the_newest_results_are_kept(monkeypatch):
    monkeypatch.setattr(db, "MAX_SAVED_RESULTS", 3)
    db.clear_results()
    for n in range(6):
        db.save_results("many", f"q{n}", 1000.0 + n, [], {})
    assert [r["q"] for r in db.q("SELECT q FROM results ORDER BY ts")] == ["q3", "q4", "q5"]
    db.clear_results()


def test_a_check_page_over_a_list_of_products_is_a_block():
    page = "<html><head><title>{}</title></head><body><form id=captcha-form></form>" + "x" * 30000 + "</body></html>"
    assert fetcher.check_page(200, {}, page.format("Inca putin si poti continua - CEL.ro"), items=True) == "captcha"
    assert fetcher.check_page(200, {}, page.format("Încă puțin și poți continua - CEL.ro"), items=True)
    # a store with real results stays, whatever words the search has
    assert fetcher.check_page(200, {}, page.format("Rezultate captcha - Magazin"), items=True) is None
    assert fetcher.check_page(200, {}, page.format("Telefoane - Magazin"), items=True) is None
