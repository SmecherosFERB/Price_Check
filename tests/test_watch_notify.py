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


def test_daily_summary_once_a_day(monkeypatch):
    sent.clear()
    setup(100)
    db.x("DELETE FROM watches")
    now = 1_800_000_000
    a, b = db.add_watch("canon r50", {}, 2000.0), db.add_watch("sony a7", {}, None)
    db.x("UPDATE watches SET best=1900, best_store='F64', last_run=?, offers=3 WHERE id=?", (now, a))
    for ts, price in ((now - 30 * 3600, 2100), (now - 3600, 1900)):
        db.x("INSERT INTO watch_points(watch_id, ts, best) VALUES(?,?,?)", (a, ts, price))
    lines = appmod.daily_summary(db.watches(), now).splitlines()
    assert sorted(lines) == ["canon r50: 1900.00 RON at F64 (down 200.00) - target reached", "sony a7: no offer yet"]
    monkeypatch.setattr(appmod, "local_hour", lambda: 9)
    db.save_settings({"notify_url": "https://ntfy.sh/t", "summary_hour": 8})
    asyncio.run(appmod.send_summary(db.settings()))
    assert not sent
    db.save_settings({"summary_hour": 9})
    for _ in range(3):
        asyncio.run(appmod.send_summary(db.settings()))
    assert len(sent) == 1 and b"canon r50" in sent[0].content
    db.delete_watch(a), db.delete_watch(b)


def test_a_drop_in_stores_is_told_even_when_ads_are_cheaper(monkeypatch):
    sent.clear()
    setup(100)
    db.x("DELETE FROM stores")
    for sid, kind in (("shop1", "shop"), ("shop2", "shop"), ("ads", "sh")):
        db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled,kind) VALUES(?,?,?,'olx','#000',1,?)", (sid, sid, f"https://{sid}.test/{{q}}", kind))
    db.save_settings({"notify_url": "https://ntfy.sh/t", "notify_drop_percent": 5})
    prices = {}

    async def fetch(s, q, settings, use_cache=True):
        p = prices.get(s["id"])
        return {"error": None if p else "blocked", "seconds": 0, "items": [] if not p else [
            {"title": "Canon EOS R50", "url": f"https://{s['id']}.test/1", "price": p, "store": s["id"], "store_id": s["id"],
             "color": "#000", "image": None, "stock": None, "old_price": None}]}
    monkeypatch.setattr(appmod, "fetch_store", fetch)
    wid = db.add_watch("canon eos r50", {"sh": True}, None)

    def refresh(**now):
        prices.update(now)
        asyncio.run(appmod.refresh_watch(next(x for x in db.watches() if x["id"] == wid), db.settings()))
        return next(x for x in db.watches() if x["id"] == wid)["split"]

    split = refresh(shop1=3000, shop2=3300, ads=2000)
    assert (split["shop"]["price"], split["sh"]["price"], len(sent)) == (3000, 2000, 0)
    refresh(shop1=2980)
    assert not sent                                # less than 5%
    refresh(shop1=2700)
    assert len(sent) == 1 and b"new in stores: 2700.00 RON at shop1 (dropped from 2980.00" in sent[0].content
    refresh(shop1=None)                            # shop1 does not answer: 3300 is now the best...
    refresh(shop1=2700)                            # ...and its return is not a new drop
    assert len(sent) == 1
    refresh(shop1=3200)
    refresh(shop1=2700)                            # it really went up in between
    assert len(sent) == 2
    db.delete_watch(wid)


def test_a_target_for_the_new_product_ignores_used_ones(monkeypatch):
    sent.clear()
    setup(100)
    db.x("DELETE FROM stores")
    for sid, kind in (("shop1", "shop"), ("ads", "sh")):
        db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled,kind) VALUES(?,?,?,'olx','#000',1,?)", (sid, sid, f"https://{sid}.test/{{q}}", kind))
    db.save_settings({"notify_url": "https://ntfy.sh/t", "notify_drop_percent": 50})
    prices = {"shop1": 3000, "ads": 2000}

    async def fetch(s, q, settings, use_cache=True):
        return {"error": None, "seconds": 0, "items": [
            {"title": "Canon EOS R50", "url": f"https://{s['id']}.test/1", "price": prices[s["id"]], "store": s["id"], "store_id": s["id"],
             "color": "#000", "image": None, "stock": None, "old_price": None}]}
    monkeypatch.setattr(appmod, "fetch_store", fetch)
    wid = db.add_watch("canon eos r50", {"sh": True, "target_new": True}, 2800)
    watch = lambda: next(x for x in db.watches() if x["id"] == wid)
    refresh = lambda: asyncio.run(appmod.refresh_watch(watch(), db.settings()))
    refresh()
    assert not sent and not appmod.target_reached(watch())
    prices["shop1"] = 2750
    refresh()
    assert len(sent) == 1 and b"2750.00 RON at shop1 (reached your target of 2800.00" in sent[0].content and appmod.target_reached(watch())
    refresh()
    assert len(sent) == 1
    asyncio.run(appmod.api_change_watch(wid, {"target_new": False}))
    assert not watch()["opts"]["target_new"] and appmod.target_reached(watch())
    db.delete_watch(wid)


def test_daily_backup_is_kept_a_week_and_can_be_restored(monkeypatch, tmp_path):
    monkeypatch.setattr(appmod, "BACKUP_DIR", str(tmp_path / "backups"))
    wid = db.add_watch("backup product", {"sh": True}, 123)
    appmod.daily_backup()
    name = appmod.backups()[0]["name"]
    db.delete_watch(wid)
    appmod.daily_backup()  # the same day: the first copy stays
    out = asyncio.run(appmod.admin_restore({"name": name}))
    assert out["ok"] and [w["target"] for w in db.watches() if w["q"] == "backup product"] == [123]
    for bad in ("../pretradar.db", "pretradar-2020-01-01.json", None):
        try:
            asyncio.run(appmod.admin_restore({"name": bad}))
            raise AssertionError(bad)
        except appmod.HTTPException as e:
            assert e.status_code == 404
    for d in range(10, 20):
        (tmp_path / "backups" / f"pretradar-2025-01-{d}.json").write_text("{}")
    (tmp_path / "backups" / name).unlink()
    appmod.daily_backup()
    assert len(appmod.backups()) == 7 and appmod.backups()[0]["name"] == name
    for w in db.watches():
        if w["q"] == "backup product":
            db.delete_watch(w["id"])


def test_delivery_cost_of_a_store():
    from fastapi.testclient import TestClient
    with TestClient(appmod.app) as c:
        sid = c.get("/api/stores").json()[0]["id"]

        def put(**b):
            return c.put(f"/api/admin/stores/{sid}", json=b)

        def of():
            s = next(s for s in c.get("/api/stores").json() if s["id"] == sid)
            return s["delivery"], s["free_from"]

        assert put(delivery="19,99", free_from="250").status_code == 200 and of() == (19.99, 250)
        assert put(name="Same").status_code == 200 and of() == (19.99, 250)  # untouched when not sent
        for bad in ("abc", "-5", "nan", "1e9"):
            assert put(delivery=bad).status_code == 400
        saved = c.get("/api/admin/export").json()
        assert put(delivery="", free_from=None).status_code == 200 and of() == (None, None)
        assert c.post("/api/admin/import", json={"stores": saved["stores"]}).status_code == 200 and of() == (19.99, 250)
        put(delivery="", free_from="")
