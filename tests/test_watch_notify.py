"""Watched products: notification on target reached / price drop, ntfy and Discord."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import httpx

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app as appmod  # noqa: E402
import db  # noqa: E402
import fetcher  # noqa: E402

sent = []


def setup(price):
    def handler(req):
        if req.method == "POST":
            sent.append(req)
            return httpx.Response(200)
        body = {"resources": {"results": {"products": [
            {"title": "Canon EOS R50 Body", "price": f"{price:.2f}", "url": "/products/r50", "available": True}]}}}
        return httpx.Response(200, text=json.dumps(body))
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher.clear_cache()


def test_target_hit_and_drop_notifications():
    db.x("DELETE FROM stores")
    db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled) VALUES('t','Test','https://t.test/s.json?q={q}','shopify','#000',1)")
    db.save_settings({"notify_url": "https://ntfy.sh/pretradar-test", "per_host_interval": 0, "notify_drop_percent": 5})
    wid = db.add_watch("canon eos r50", {}, 2900.0)

    def refresh(price):
        setup(price)
        w = next(x for x in db.watches() if x["id"] == wid)
        asyncio.run(appmod.refresh_watch(w, db.settings()))

    refresh(3000)                      # first check, above the target: no notification
    assert not sent
    refresh(2990)                      # small drop (<5%): no notification
    assert not sent
    refresh(2850)                      # below the target: ntfy notification
    assert len(sent) == 1 and b"2850.00" in sent[0].content and sent[0].headers["Click"]
    refresh(2840)                      # already below the target, small drop: no new notification
    assert len(sent) == 1
    w = next(x for x in db.watches() if x["id"] == wid)
    assert w["best"] == 2840 and w["lowest"] == 2840 and len(w["points"]) == 4


def test_discord_format():
    sent.clear()
    setup(100)
    ok = asyncio.run(appmod.notify({"notify_url": "https://discord.com/api/webhooks/1/abc"}, "T", "mesaj", "https://x"))
    assert ok and json.loads(sent[-1].content)["content"].startswith("**T**")


def test_back_in_stock_notification():
    sent.clear()
    db.x("DELETE FROM stores")
    db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled) VALUES('t','Test','https://t.test/s.json?q={q}','shopify','#000',1)")
    db.save_settings({"notify_url": "https://ntfy.sh/pretradar-test", "per_host_interval": 0})
    wid = db.add_watch("canon eos r50", {}, None)

    def refresh(products):
        def handler(req):
            if req.method == "POST":
                sent.append(req)
                return httpx.Response(200)
            return httpx.Response(200, text=json.dumps({"resources": {"results": {"products": products}}}))
        fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        fetcher.clear_cache()
        w = next(x for x in db.watches() if x["id"] == wid)
        asyncio.run(appmod.refresh_watch(w, db.settings()))

    refresh([])                                    # it is nowhere
    assert not sent
    refresh([{"title": "Canon EOS R50 Body", "price": "3000.00", "url": "/products/r50", "available": True}])
    assert len(sent) == 1 and "available again" in sent[0].content.decode()


def test_every_new_second_hand_ad_is_told_once(monkeypatch):
    sent.clear()
    setup(100)
    db.x("DELETE FROM stores")
    for sid in ("ads", "ads2"):
        db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled,kind) VALUES(?,?,?,'olx','#000',1,'sh')", (sid, sid, f"https://{sid}.test/{{q}}"))
    db.save_settings({"notify_url": "https://ntfy.sh/pretradar-test", "notify_drop_percent": 90})
    site = {"ads": [], "ads2": None}

    async def fetch(s, q, settings, use_cache=True):
        ads = site[s["id"]]
        return {"error": "blocked" if ads is None else None, "seconds": 0, "items": [
            {"title": f"Canon EOS R50 {n}", "url": f"https://{s['id']}.test/{n}?reason=x{len(sent)}", "price": p, "store": s["id"], "store_id": s["id"],
             "color": "#000", "image": None, "stock": None, "old_price": None} for n, p in ads or []]}
    monkeypatch.setattr(appmod, "fetch_store", fetch)
    wid = db.add_watch("canon eos r50", {"sh": True, "new_ads": True}, 2500.0)

    def refresh(**ads):
        site.update(ads)
        asyncio.run(appmod.refresh_watch(next(x for x in db.watches() if x["id"] == wid), db.settings()))
        return next(x for x in db.watches() if x["id"] == wid)["new_ads"]

    refresh(ads=[("alb", 2000), ("rosu", 2600)])
    sent.clear()                                                 # the first check only learns what is there
    assert refresh(ads=[("alb", 2000), ("rosu", 2600)]) == [] and not sent
    new = refresh(ads=[("alb", 2000), ("rosu", 2600), ("nou", 2300), ("scump", 2900)])
    assert [a["price"] for a in new] == [2300] and len(sent) == 1 and b"2300.00 RON" in sent[0].content and b"2900" not in sent[0].content
    refresh()
    assert len(sent) == 1                                        # told once
    refresh(ads2=[("vechi", 2200)])                              # a site that answers for the first time: not news
    assert len(sent) == 1
    refresh(ads=[("alb", 2000), ("rosu", 2400), ("nou", 2300)])  # an ad that came down below the target
    assert len(sent) == 2 and b"2400.00" in sent[1].content
    asyncio.run(appmod.api_change_watch(wid, {"new_ads": False}))
    refresh(ads=[("alb", 2000), ("altul", 2100)])
    assert len(sent) == 2
    db.delete_watch(wid)
    assert not db.q("SELECT 1 FROM watch_ads WHERE watch_id=?", (wid,))
