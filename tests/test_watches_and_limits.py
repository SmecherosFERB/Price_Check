"""Watched products (no false alerts), the length of the list, autocomplete, requests from other sites, import."""
import asyncio

import pytest
from fastapi.testclient import TestClient

import app as appmod
import db
import fetcher
import stores as st

client = TestClient(appmod.app)
S = db.settings()


@pytest.fixture(autouse=True)
def seeded():
    db.seed_stores(st.BUILTIN_STORES)
    fetcher.clear_cache()
    appmod._suggest_cache.clear()
    appmod._hits.clear()


def answer(price=None, store="emag", errors=(), total_stores=4):
    offers = [] if price is None else [{"title": "X", "price": price, "store": store, "url": f"https://{store}.ro/x"}]
    names = [store, *errors] + [f"s{i}" for i in range(total_stores - 1 - len(errors))]
    return {"offers": offers, "best_url": offers[0]["url"] if offers else None, "total": len(offers),
            "stores": [{"store": n, "error": "blocked" if n in errors else None, "found": 0 if n in errors else 1}
                       for n in dict.fromkeys(names)]}


@pytest.fixture
def watch(monkeypatch):
    sent = []

    async def fake_notify(settings, title, message, url=None):
        sent.append(message)
        return True

    monkeypatch.setattr(appmod, "notify", fake_notify)
    wid = db.add_watch("produs urmarit", {}, None)
    db.x("UPDATE watches SET best=NULL, offers=NULL, last_run=NULL, notified=NULL, best_store=NULL, lowest=NULL WHERE id=?", (wid,))

    def check(data):
        async def fake_search(*a, **k):
            return data
        monkeypatch.setattr(appmod, "run_search", fake_search)
        asyncio.run(appmod.refresh_watch(next(w for w in db.watches() if w["id"] == wid), S))
        return next(w for w in db.watches() if w["id"] == wid)

    yield check, sent
    db.delete_watch(wid)


def test_blocked_stores_do_not_mean_out_of_stock(watch):
    check, sent = watch
    check(answer(1000))
    w = check(answer(None, errors=("emag", "altex", "cel")))
    assert w["offers"] == 1 and "emag" in w["missing"]
    check(answer(1000))
    assert sent == []


def test_really_sold_out_then_back(watch):
    check, sent = watch
    check(answer(1000))
    assert check(answer(None))["offers"] == 0
    check(answer(1000))
    assert len(sent) == 1 and "available again" in sent[0]


def test_same_drop_is_announced_once(watch):
    check, sent = watch
    check(answer(1000, "altex"))
    check(answer(800, "emag"))
    assert len(sent) == 1
    check(answer(1000, "altex", errors=("emag",)))  # emag is silent, then it is back with the same price
    check(answer(800, "emag"))
    assert len(sent) == 1
    check(answer(700, "emag"))
    assert len(sent) == 2


def test_new_drop_after_the_price_went_up(watch):
    check, sent = watch
    check(answer(1000))
    check(answer(800))
    check(answer(1000))
    check(answer(800))
    assert len(sent) == 2


def item(n, price):
    return {"title": f"Telefon Model7 v{n}", "price": price, "url": f"https://x.ro/{n}", "store": "X", "store_id": f"s{n}"}


def test_best_offer_is_always_in_the_list():
    items = [item(n, 10 + n) for n in range(3)] + [item(n, 1000 + n) for n in range(10, 20)]
    res = {i["store_id"]: {"items": [i], "error": None} for i in items}
    opts = {**appmod.parse_opts(3, 0, False, False, False, S)}
    d = appmod.aggregate("telefon model7", res, opts, S, {})
    assert len(d["offers"]) == 3 and d["best_url"] == "https://x.ro/10"
    assert d["best_url"] in [o["url"] for o in d["offers"]]


def test_suggest_local_does_not_ask_the_web(monkeypatch):
    async def no(*a, **k):
        raise AssertionError("asked the web")
    monkeypatch.setattr(appmod, "web_suggestions", no)
    db.remember_names([("nokia zzgen 5", "Nokia Zzgen 5")])
    assert client.get("/api/suggest?q=nokia zzg&local=1").json()["suggestions"] == ["Nokia Zzgen 5"]


def test_suggest_failure_is_not_remembered(monkeypatch):
    replies = [None, ["Nokia Qqlux 9"]]

    async def web(*a, **k):
        return replies.pop(0)
    monkeypatch.setattr(appmod, "web_suggestions", web)
    assert client.get("/api/suggest?q=nokia qql").json()["suggestions"] == []
    assert client.get("/api/suggest?q=nokia qql").json()["suggestions"] == ["Nokia Qqlux 9"]
    assert client.get("/api/suggest?q=nokia qql").json()["suggestions"] == ["Nokia Qqlux 9"]  # remembered


def test_suggest_respects_a_paused_store(monkeypatch):
    async def no(*a, **k):
        raise AssertionError("asked a paused store")
    monkeypatch.setattr(fetcher, "read_page", no)
    db.x("UPDATE stores SET cooldown_until=? WHERE platform='shopmania'", (appmod.time.time() + 600,))
    try:
        assert asyncio.run(appmod.web_suggestions("nokia", S)) is None
    finally:
        db.x("UPDATE stores SET cooldown_until=0 WHERE platform='shopmania'")


@pytest.mark.parametrize("headers,status", [
    ({}, 200),
    ({"sec-fetch-site": "same-origin", "origin": "http://testserver"}, 200),
    ({"sec-fetch-site": "cross-site", "origin": "https://evil.example"}, 403),
    ({"origin": "https://evil.example"}, 403),
    ({"origin": "http://testserver:8180"}, 200),
    ({"origin": "https://preturi.casa.ro", "x-forwarded-host": "preturi.casa.ro"}, 200),
])
def test_only_our_own_pages_can_change_things(headers, status):
    assert client.post("/api/admin/cache/clear", headers=headers).status_code == status


def test_pages_have_a_content_policy():
    r = client.get("/")
    assert "object-src 'none'" in r.headers["content-security-policy"]


def test_import_keeps_a_store_off_and_does_not_double_it():
    s = {"id": "vechi", "name": "Magazin Import Oprit", "search_url": "https://import-oprit.ro/cauta?q={q}",
         "platform": "generic", "enabled": 0}
    for added in (1, 0):
        r = client.post("/api/admin/import", json={"stores": [dict(s)], "watches": [{"q": "zz", "opts": 5, "target": "abc"}]})
        assert r.json()["added"] == added
    mine = [x for x in db.stores() if x["search_url"] == s["search_url"]]
    assert len(mine) == 1 and mine[0]["enabled"] == 0
    db.delete_store(mine[0]["id"])


def test_clear_search_history():
    db.log_search("ceva", "ceva", 3)
    client.post("/api/admin/searches/clear")
    assert db.recent_searches() == []


def test_settings_info_and_strange_numbers():
    info = client.get("/api/admin/settings/info").json()
    assert set(info["limits"]) <= set(info["defaults"]) and info["defaults"]["cooldown_minutes"] == 15
    for bad in ("nan", "inf", "abc"):
        assert client.put("/api/admin/settings", json={"suspect_ratio": bad}).status_code == 400
        assert client.put("/api/admin/settings", json={"retries": bad}).status_code == 400


def test_pages_are_compressed_and_not_sent_twice():
    r = client.get("/", headers={"accept-encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and "PretRadar" in r.text
    assert client.get("/", headers={"accept-encoding": "identity"}).headers.get("content-encoding") is None
    assert client.get("/", headers={"if-none-match": r.headers["etag"]}).status_code == 304
    assert client.get("/admin").headers["etag"] != r.headers["etag"]


def test_icons_and_manifest():
    for i in client.get("/manifest.webmanifest").json()["icons"]:
        assert client.get("/" + i["src"]).headers["content-type"] == "image/png"
    assert client.get("/favicon.ico").headers["content-type"].startswith("image/svg")


def test_how_useful_each_store_is():
    db.seed_stores([{"id": "u1", "name": "U1", "search_url": "https://u1.ro/?q={q}", "platform": "generic", "color": "#000000"},
                    {"id": "u2", "name": "U2", "search_url": "https://u2.ro/?q={q}", "platform": "generic", "color": "#000000",
                     "enabled": False, "notes": "Only car keys"}])
    status = [{"id": "u1", "matched": 2, "error": None}, {"id": "u2", "matched": 0, "error": None}, {"id": "u3", "matched": 0, "error": "timed out"}]
    data = {"offers": [], "stores": status, "total": 2,
            "_all_titles": ["Zyxphone 13 Black", "Set 3 lame cheie auto Zorklon"]}
    appmod.finish("zyxphone 13", data, {})
    assert (db.store("u1")["asked"], db.store("u1")["useful"]) == (1, 1)
    assert (db.store("u2")["asked"], db.store("u2")["useful"]) == (1, 0)
    assert db.store("u2")["notes"] == "Only car keys" and not db.store("u2")["enabled"]
    names = " ".join(db.names_like(["zyxphone"], 10) + db.names_like(["zorklon"], 10))
    assert "Zyxphone" in names and "Zorklon" not in names


def test_a_refused_notification_is_not_reported_as_sent(monkeypatch):
    calls = []

    class Client:
        def __init__(self, *codes):
            self.codes = list(codes)

        async def post(self, url, **kw):
            calls.append(kw)
            return type("R", (), {"status_code": self.codes.pop(0)})()
    monkeypatch.setattr(appmod, "NOTIFY_RETRY", 0)

    def send(*codes):
        calls.clear()
        client_ = Client(*codes)
        monkeypatch.setattr(fetcher, "client", lambda: client_)
        return asyncio.run(appmod.notify({"notify_url": "https://ntfy.sh/x"}, "Căști\nSony", "m", "https://x.ro/ă")), len(calls)
    assert send(404) == (False, 1)
    assert send(503, 200) == (True, 2)
    assert send(500, 500) == (False, 2)
    assert send(200) == (True, 1) and calls[0]["headers"]["Title"] == "Casti Sony"


def test_strange_targets_are_refused():
    for bad in ("nan", "inf", "1e999", "abc"):
        assert client.post("/api/watches", json={"q": "iphone 13", "target": bad}).status_code == 400
    assert client.get("/api/watches").status_code == 200


def test_import_refuses_a_file_of_another_kind(monkeypatch):
    for body in ({"stores": 5}, {"watches": "x"}, {"stores": {"a": 1}}):
        assert client.post("/api/admin/import", json=body).status_code == 400
    r = client.post("/api/admin/import", content='{"watches": [{"q": "import inf", "target": Infinity}]}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 200
    w = next(x for x in db.watches() if x["q"] == "import inf")
    assert w["target"] is None
    monkeypatch.setattr(appmod, "MAX_WATCHES", len(db.watches()))
    assert client.post("/api/admin/import", json={"watches": [{"q": "one too many"}]}).json()["watches"] == 0
    db.delete_watch(w["id"])


@pytest.mark.parametrize("opts", [{"stores": 5}, {"stores": [1, None]}, {"per_store": "abc"}, {"per_store": [2]}, {"sh_stores": {"a": 1}},
                                  {"sh": "x", "shops": 0}, {"accessories": {}, "refurb": []}])
def test_a_watch_with_odd_options_still_works(opts, monkeypatch):
    async def fetch(s, q, settings, use_cache=True):
        return {"items": [], "error": None, "seconds": 0, "source": "live"}
    monkeypatch.setattr(appmod, "fetch_store", fetch)
    r = client.post("/api/watches", json={"q": "odd options", **opts})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        db.delete_watch(r.json()["id"])


def test_errors_are_one_sentence():
    r = client.put("/api/admin/settings", content="Infinity", headers={"content-type": "application/json"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    r = client.put("/api/admin/stores/f64", json={"platform": {"a": 1}})
    assert r.status_code == 400 and "platform" in r.json()["detail"]


def test_headphones_of_the_kind_of_a_brand_are_copies():
    assert appmod.SH_FAKE.search("Casti wireless tip Samsung Galaxy Buds 3 Pro Bluetooth 5.3")
    assert not appmod.SH_FAKE.search("Casti Samsung Galaxy Buds 3 Pro, incarcare tip C")


@pytest.mark.parametrize("typed, kept", [("2.500", 2500), ("2500", 2500), ("2 499,99 lei", 2499.99), (1300, 1300), ("1.299,50", 1299.5),
                                         ("", None), (None, None), (0, None), ("0", None)])
def test_the_target_is_read_as_people_write_it(typed, kept):
    wid = db.add_watch("target test", {}, None)
    r = client.patch(f"/api/watches/{wid}", json={"target": typed})
    assert r.status_code == 200 and r.json()["target"] == kept
    db.delete_watch(wid)


def test_a_wrong_target_is_refused_and_changes_nothing():
    wid = db.add_watch("target test", {}, 100)
    for bad in ("abc", "-5", [1], {"a": 1}, "1e400"):
        assert client.patch(f"/api/watches/{wid}", json={"target": bad}).status_code == 400
    assert next(w for w in db.watches() if w["id"] == wid)["target"] == 100
    db.delete_watch(wid)
    assert client.patch(f"/api/watches/{wid}", json={"target": 5}).status_code == 404


def test_ads_that_do_not_work_or_are_alternatives():
    for t in ("Sony A74 A7IV freezing on video", "iPhone 13 nu functioneaza", "Laptop HP nu se aprinde", "Iphone 17 pro 256 gb cu Bypass", "Acer Nitro 5 pt office dezmembrări"):
        assert appmod.sh_reject_reason(t) == "broken / for parts"
    assert appmod.sh_reject_reason("Alternativa Airtag") == "not original"
    assert appmod.sh_reject_reason("iPhone 13 functioneaza perfect, fara probleme") is None
