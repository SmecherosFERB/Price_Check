import asyncio
import gzip
import json
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

import app as appmod
import db
import feeds
import fetcher

GOOGLE = """<?xml version="1.0"?>
<!-- made by the shop -->
<rss xmlns:g="http://base.google.com/ns/1.0" version="2.0"><channel><title>Shop</title><link>https://shop.ro</link>
<item><g:id>1</g:id><title><![CDATA[Telefon Samsung Galaxy S24 128GB &amp; Husa]]></title><link>https://shop.ro/s24</link>
 <g:price>3499.00 RON</g:price><g:sale_price>2999.00 RON</g:sale_price><g:image_link>https://shop.ro/s24.jpg</g:image_link><g:availability>in_stock</g:availability></item>
<item><g:title>Husa Samsung Galaxy S24</g:title><g:link>https://shop.ro/husa</g:link><g:price>49.9 RON</g:price><g:availability>out of stock</g:availability></item>
<item><g:title>Fara pret</g:title><g:link>https://shop.ro/x</g:link></item>
</channel></rss>"""
CSV = ('Denumire;Preț cu TVA;Preț fără TVA;Link;Imagini;Stoc;Producător\n'
       'Televizor QLED 138 cm QE55Q60D;"2.499,00 lei";2.100,00;https://shop.ro/tv;https://shop.ro/1.jpg,https://shop.ro/2.jpg;1;Samsung\n'
       'Casti JBL Tune 520BT negru;199,9;167;https://shop.ro/jbl;;0;JBL\n')


def write(tmp_path, text, name="list"):
    p = tmp_path / name
    p.write_bytes(text if isinstance(text, bytes) else text.encode())
    return str(p)


def products(path):
    return [p for p in map(feeds.product, feeds.read_file(path)) if p]


@pytest.mark.parametrize("text,want", [
    ("1.499,00 lei", (1499, "RON")), ("1,499.50", (1499.5, None)), ("1499.0000", (1499, None)), ("1.499", (1499, None)),
    ("199,9", (199.9, None)), ("15.00 USD", (15, "USD")), ("12 499 RON", (12499, "RON")), ("€ 20", (20, "EUR")), ("", (None, None)), ("0.00", (None, None)), ("gratis", (None, None))])
def test_prices(text, want):
    assert feeds.money(text) == want


def test_a_google_list(tmp_path):
    a, b = products(write(tmp_path, GOOGLE))
    assert a["title"] == "Telefon Samsung Galaxy S24 128GB & Husa" and (a["price"], a["old_price"]) == (2999, 3499)
    assert a["image"] == "https://shop.ro/s24.jpg" and a["stock"] == "In stock" and b["stock"] == "Out of stock"


def test_a_romanian_csv_uses_the_price_with_vat_and_adds_the_maker(tmp_path):
    a, b = products(write(tmp_path, CSV))
    assert a["title"] == "Samsung Televizor QLED 138 cm QE55Q60D" and a["price"] == 2499 and a["image"] == "https://shop.ro/1.jpg"
    assert b["price"] == 199.9 and b["title"].startswith("Casti JBL") and b["stock"] == "Out of stock" and b["image"] is None


def test_old_encodings_and_archives(tmp_path):
    old = CSV.replace("ț", "ţ").encode("cp1250")
    assert len(products(write(tmp_path, old, "a"))) == 2
    assert len(products(write(tmp_path, gzip.compress(CSV.encode()), "b"))) == 2
    with zipfile.ZipFile(tmp_path / "c", "w") as z:
        z.writestr("readme.md", "x")
        z.writestr("produse.xml", GOOGLE)
    assert len(products(str(tmp_path / "c"))) == 2


@pytest.mark.parametrize("text,says", [
    ("", "empty"), ("<!DOCTYPE html><html></html>", "web page"), ('{"a": 1}', "JSON"), ("a,b,c\n1,2,3\n", "no column for the name and the price and the link"),
    ("Denumire;Pret fara TVA;Link\nTV;10;https://a.ro/1\n", "without VAT"), ("<rss><channel></channel></rss>", "no column")])
def test_files_that_are_not_lists_say_why(tmp_path, text, says):
    with pytest.raises(feeds.FeedError, match=says):
        list(feeds.read_file(write(tmp_path, text)))


def test_a_sale_that_is_over_does_not_count():
    row = {"title": "X", "url": "https://a.ro", "price": "100", "sale": "80"}
    assert feeds.product({**row, "when": "2020-01-01T00:00+0200/2020-02-01T00:00+0200"})["price"] == 100
    assert feeds.product({**row, "when": "2020-01-01T00:00+0200/2099-02-01T00:00+0200"})["price"] == 80
    assert feeds.product({**row, "url": "javascript:alert(1)"}) is None


def test_no_outside_files_are_read_through_the_xml(tmp_path):
    secret = write(tmp_path, "SECRET", "secret")
    bad = f'<!DOCTYPE r [<!ENTITY x SYSTEM "file://{secret}">]><r><item><title>TV &x;</title><price>5</price><link>https://a.ro</link></item></r>'
    assert "SECRET" not in json.dumps(products(write(tmp_path, bad)))


@pytest.fixture
def served(monkeypatch):
    """The list is served by a pretend store, which also counts the requests."""
    state = {"text": CSV, "status": 200, "asked": []}

    def answer(request):
        state["asked"].append(request)
        if request.headers.get("if-none-match") == '"v1"' and state["status"] == 200:
            return httpx.Response(304)
        return httpx.Response(state["status"], text=state["text"], headers={"etag": '"v1"'})
    monkeypatch.setattr(fetcher, "_client", httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(appmod, "read_feed_soon", lambda sid: None)
    yield state
    for f in db.q("SELECT store_id FROM feeds"):
        feeds.detach(f["store_id"])


def test_a_new_store_from_a_list(served):
    c = TestClient(appmod.app)
    sid = c.post("/api/admin/feeds", json={"name": "Magazin Lista", "url": "https://net.ro/feed.csv?key=SECRET"}).json()["store_id"]
    asyncio.run(feeds.refresh(sid))
    info = c.get("/api/admin/feeds").json()[0]
    assert info["count"] == 2 and info["error"] is None
    offers = c.get("/api/search", params={"q": "televizor samsung", "stores": sid}).json()
    assert [o["price"] for o in offers["offers"]] == [2499] and offers["offers"][0]["store"] == "Magazin Lista"
    assert offers["stores"][0]["source"] == "list" and len(served["asked"]) == 1  # the site is asked nothing during a search
    assert "SECRET" not in json.dumps(c.get("/api/stores").json()) + json.dumps(offers)
    asyncio.run(feeds.refresh(sid))  # nothing changed
    assert feeds.get(sid)["count"] == 2 and len(served["asked"]) == 2
    test = c.post(f"/api/admin/stores/{sid}/test", json={"q": "jbl tune 520"}).json()
    assert test["list"] and test["found"] == 1
    saved = c.get("/api/admin/export").json()
    assert c.delete(f"/api/admin/feeds/{sid}").status_code == 200 and db.store(sid) is None
    assert not db.q("SELECT 1 FROM feed_items WHERE store_id=?", (sid,))
    c.post("/api/admin/import", json={"stores": [s for s in saved["stores"] if s["id"] == sid], "feeds": saved["feeds"]})
    assert feeds.get(sid)["url"].endswith("SECRET") and feeds.due(12) == [sid]
    c.delete(f"/api/admin/stores/{sid}")
    assert feeds.get(sid) is None


def test_a_list_that_breaks_keeps_the_old_one(served):
    sid = db.add_store({"name": "Rupt", "search_url": "feed://rupt/{q}", "platform": "feed"})["id"]
    feeds.attach(sid, "https://net.ro/feed.csv?key=SECRET")
    asyncio.run(feeds.refresh(sid))
    served |= {"text": "<html>Login</html>", "status": 200}
    db.x("UPDATE feeds SET etag=NULL WHERE store_id=?", (sid,))
    assert asyncio.run(feeds.refresh(sid))["error"].startswith("this address opens a web page")
    served["status"] = 403
    after = asyncio.run(feeds.refresh(sid))
    assert after["count"] == 2 and "403" in after["error"] and "SECRET" not in json.dumps(list(fetcher.EVENTS))
    assert len(feeds.search(sid, "casti jbl")) == 1 and feeds.due(12) == []
    db.delete_store(sid)


def test_a_file_uploaded_for_a_store_that_blocks(served):
    appmod.db.seed_stores(appmod.BUILTIN_STORES, appmod.FIXED_TEMPLATES)
    c = TestClient(appmod.app)
    r = c.post("/api/admin/feeds", json={"name": "altex.ro"}).json()
    assert r["store_id"] == "altex"  # the store that is already here, not a second one
    assert c.put("/api/admin/feeds/altex/file", content=b"a,b\n1,2\n").status_code == 400
    assert c.put("/api/admin/feeds/altex/file", content=CSV.encode()).json() == {"count": 2}
    res = asyncio.run(appmod.fetch_store(db.store("altex"), "casti jbl tune 520", db.settings()))
    assert res["source"] == "list" and res["items"][0]["store"] == "Altex" and not served["asked"]
    assert c.post("/api/admin/feeds/altex/refresh").status_code == 400
    c.delete("/api/admin/feeds/altex")
    assert db.store("altex") and asyncio.run(feeds.answer(db.store("altex"), "jbl")) is None  # searched on its site again


def test_wrong_requests():
    c = TestClient(appmod.app)
    for body in ({}, {"name": "x", "url": "file:///etc/passwd"}, {"name": "x", "url": "nimic"}):
        assert c.post("/api/admin/feeds", json=body).status_code == 400
    assert c.post("/api/admin/feeds", json={"store_id": "nu"}).status_code == 404
    assert c.put("/api/admin/feeds/nu/file", content=b"x").status_code == 404
    assert c.post("/api/admin/stores", json={"name": "x", "platform": "feed", "search_url": "feed://../{q}/x"}).status_code == 400


def test_a_price_inside_a_variant(tmp_path):
    """The Atom list of a Shopify store."""
    text = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:s="http://jadedpixel.com/-/spec/shopify"><title>Shop</title><entry>
     <link rel="alternate" href="https://a.ro/products/tv"/><title>Televizor LG 55&quot;</title><author><name>Shop</name></author>
     <s:variant><id>1</id><title>Default Title</title><s:price currency="EUR">100.00</s:price></s:variant></entry></feed>"""
    p, = products(write(tmp_path, text))
    assert p["title"] == 'Televizor LG 55"' and p["url"] == "https://a.ro/products/tv" and p["price"] == round(100 * feeds.FX_RON["EUR"], 2)


def test_older_lists_follow_new_matching_rules(served):
    sid = db.add_store({"name": "Veche", "search_url": "feed://veche/{q}", "platform": "feed"})["id"]
    feeds.attach(sid, "https://net.ro/f.csv")
    asyncio.run(feeds.refresh(sid))
    db.x("UPDATE feed_items SET words='rules of long ago' WHERE store_id=?", (sid,))
    assert feeds.search(sid, "casti jbl") == []
    db.set_value("feed_rules", "old")
    feeds.renew_words()
    assert len(feeds.search(sid, "casti jbl")) == 1
    db.delete_store(sid)
