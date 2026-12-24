"""A product link pasted in the search box, and the notification services."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app as appmod  # noqa: E402
import db  # noqa: E402
import fetcher  # noqa: E402
from links import name_from_link  # noqa: E402


@pytest.mark.parametrize("link, name", [
    ("https://www.emag.ro/telefon-mobil-apple-iphone-15-128gb-5g-black-mtp03rx-a/pd/DV8B5QYBM/?ref=x", "apple iphone 15 128gb"),
    ("https://altex.ro/telefon-samsung-galaxy-s24-5g-128gb-8gb-ram-dual-sim-onyx-black/cpd/TELS24128BK/", "samsung galaxy s24"),
    ("https://www.pcgarage.ro/placi-video/asus/geforce-rtx-4070-super-dual-oc-12gb-gddr6x-192-bit/", "asus geforce rtx 4070 super"),
    ("www.cel.ro/telefoane-mobile/iphone-15-pro-max-256gb-pNSUzOjQ-l/", "iphone 15 pro max 256gb"),
    ("https://www.olx.ro/d/oferta/samsung-galaxy-buds3-pro-silver-stare-foarte-buna-IDl55cX.html", "samsung galaxy buds3 pro"),
    ("https://lajumate.ro/ad/iphone-16-pro-max-17297922", "iphone 16 pro max"),
    ("https://www.auchan.ro/folie-de-sticla-securizata-pentru-iphone-12-pro/p", "folie sticla securizata iphone 12 pro"),
    ("https://www.amazon.de/dp/B0CHX1W1XY", None),
    ("https://www.emag.ro/", None),
    ("https://[bad/x-y-z", None),
])
def test_name_from_link(link, name):
    assert name_from_link(link) == name


def test_link_endpoint_prefers_the_known_title():
    c = TestClient(appmod.app)
    url = "https://www.itgalaxy.ro/casti/x/abc-123456/"
    assert c.get("/api/link", params={"url": url}).status_code == 422
    db.record_prices([{"url": url, "store": "IT", "title": "Casti OPPO Enco Air5 Pro, True Wireless", "price": 300}])
    assert c.get("/api/link", params={"url": url + "?ref=1"}).json() == {"q": "OPPO Enco Air5 Pro"}
    assert c.get("/api/link", params={"url": "javascript:alert(1)"}).status_code == 400
    page = {"url": "https://www.amazon.de/dp/B0CHX1W1XY", "title": "Apple iPhone 15 (128 GB) - Schwarz : Amazon.de: Elektronik"}
    assert c.get("/api/link", params=page).json() == {"q": "Apple iPhone 15"}


def test_telegram_and_gotify():
    sent = []
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200)))

    def tell(url):
        assert asyncio.run(appmod.notify({"notify_url": url}, "Căști", "mesaj", "https://x.ro/1"))
        return str(sent[-1].url), json.loads(sent[-1].content)
    assert tell("https://api.telegram.org/bot1:a/sendMessage?chat_id=55") == (
        "https://api.telegram.org/bot1:a/sendMessage", {"chat_id": "55", "text": "Căști\nmesaj\nhttps://x.ro/1"})
    url, body = tell("https://push.test/message?token=abc")
    assert url.endswith("token=abc") and body["title"] == "Căști" and body["extras"]["client::notification"]["click"]["url"] == "https://x.ro/1"


def test_saved_offers_follow_the_price():
    c = TestClient(appmod.app)
    offer = {"q": "canon r50", "url": "https://olx.t/1", "title": "Canon R50", "store": "OLX", "price": 2000, "sh": True, "image": "javascript:x"}
    assert c.post("/api/saved", json=offer).status_code == 200
    c.post("/api/saved", json={**offer, "price": 1, "note": "de sunat"})         # the note changes, the saved price stays
    db.record_prices([{**offer, "price": 1800}])
    got = c.get("/api/saved").json()
    assert len(got) == 1 and (got[0]["price"], got[0]["now"], got[0]["note"], got[0]["image"]) == (2000, 1800, "de sunat", "")
    exported = c.get("/api/admin/export").json()
    c.post("/api/saved/remove", json={"url": offer["url"]})
    assert c.get("/api/saved").json() == []
    c.post("/api/admin/import", json={"saved_offers": exported["saved_offers"] + [3, {"url": "x"}]})
    assert [o["note"] for o in c.get("/api/saved").json()] == ["de sunat"]
    for bad in ({}, {**offer, "price": "x"}, {**offer, "url": "javascript:1"}):
        assert c.post("/api/saved", json=bad).status_code == 400


def test_check_whether_a_saved_ad_is_still_there(monkeypatch):
    appmod.db.seed_stores(appmod.BUILTIN_STORES, appmod.FIXED_TEMPLATES)  # done when the app starts
    c = TestClient(appmod.app)
    url = "https://www.olx.ro/d/oferta/x-IDabc.html"
    c.post("/api/saved", json={"q": "x y", "url": url, "title": "X", "store": "OLX", "price": 10, "sh": True})
    answer = {}

    async def page(u, settings, parser, timeout=None, allow=None):
        return answer["is"]
    monkeypatch.setattr(fetcher, "read_page", page)
    gone = []
    for a in ((None, "the page no longer exists (404)"), ("Vând", None), ("Vinzi, cumperi, ne întâlnim la jumate! Doar", None)):
        answer["is"] = a
        gone.append(c.post("/api/saved/check", json={"url": url}).json()["gone"])
    assert gone == [True, False, True] and next(o for o in c.get("/api/saved").json() if o["url"] == url)["gone"]
    answer["is"] = (None, "blocked by anti-bot (403)")
    assert c.post("/api/saved/check", json={"url": url}).status_code == 502   # not known: nothing changes
    assert c.post("/api/saved/check", json={"url": "https://x.ro"}).status_code == 404


def test_the_page_a_person_opens_when_a_store_does_not_answer():
    from stores import BUILTIN_STORES, page_for_people
    pages = {s["id"]: page_for_people(s["search_url"], "casti jbl") for s in BUILTIN_STORES}
    assert pages["altex"] == "https://altex.ro/cauta/?q=casti+jbl" and pages["emag"] == "https://www.emag.ro/search/casti%20jbl"
    assert pages["mediagalaxy"] == "https://mediagalaxy.ro/cauta/?q=casti+jbl"
    assert all(p.startswith("https://") and "json" not in p and "/api/" not in p and "{" not in p for p in pages.values())
    assert page_for_people("feed://x/{q}", "a", "javascript:alert(1)") is None and page_for_people("feed://x/{q}", "a") is None
    assert page_for_people("feed://x/{q}", "a", "https://x.ro") == "https://x.ro"
