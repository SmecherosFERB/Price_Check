import time

import db


def _seen(url, prices, store="ITGalaxy", title="Canon EOS R50"):
    """The last price is of today, the others of the days before."""
    with db.transaction() as c:
        for n, p in enumerate(prices[::-1]):
            c.execute("INSERT OR REPLACE INTO prices(url, day, store, title, price) VALUES(?,?,?,?,?)",
                      (url, db.local_time(time.time() - n * 86400), store, title, p))


def test_drops_compare_with_the_usual_price(monkeypatch):
    from fastapi.testclient import TestClient
    import app as appmod
    db.seed_stores(appmod.BUILTIN_STORES)
    db.x("DELETE FROM prices")
    _seen("https://a.ro/drop", [3000, 3000, 3100, 2500], title="A1")
    _seen("https://a.ro/same", [3000, 3000, 3000, 3000], title="A2")
    _seen("https://a.ro/back", [3000, 3000, 5000, 3000], title="A3")      # was dearer for a day: not a drop
    _seen("https://a.ro/new", [3000, 2000], title="A4")                   # seen too few days to know
    _seen("https://a.ro/other", [3000, 3000, 3000, 300], title="A5")      # another product, most likely
    _seen("https://a.ro/cheap", [10, 10, 10, 8], title="A6")              # 2 RON
    _seen("https://a.ro/gone", [3000, 3000, 3000, 2500], store="No such store", title="A7")
    _seen("https://a.ro/twin", [3000, 3000, 3000, 2600], title="A1")      # the same product twice in one store
    c = TestClient(appmod.app)
    r = c.get("/api/drops").json()
    assert [(d["url"], d["usual"], d["percent"], d["lowest"]) for d in r] == [("https://a.ro/drop", 3000, 17, True)]
    db.x("DELETE FROM prices")


def test_old_drops_are_not_news():
    db.x("DELETE FROM prices")
    with db.transaction() as c:
        for n, p in ((20, 3000), (19, 3000), (18, 3000), (10, 2000)):
            c.execute("INSERT INTO prices(url, day, store, title, price) VALUES('u',?,'ITGalaxy','x',?)", (db.local_time(time.time() - n * 86400), p))
    assert db.price_drops() == []
    db.x("DELETE FROM prices")
