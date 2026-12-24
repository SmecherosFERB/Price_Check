import itertools
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import basket  # noqa: E402


def _i(id, qty=1, **prices):
    return {"id": id, "q": f"p{id}", "qty": qty, "offers": [
        {"title": f"p{id}", "price": p, "url": f"https://{s}.ro/{id}", "store": s.upper(), "store_id": s, "comparator": s == "cmp"}
        for s, p in prices.items()]}


def _where(plan):
    return {i["q"]: g["store"] for g in plan["stores"] for i in g["items"]}


def test_one_delivery_beats_two_small_savings():
    items = [_i(1, a=100, b=95), _i(2, a=50)]
    r = basket.plan(items, {"a": {"delivery": 20}, "b": {"delivery": 20}})
    assert _where(r["cheapest"]) == {"p1": "A", "p2": "A"} and r["cheapest"]["total"] == 170
    r = basket.plan([_i(1, a=100, b=60), _i(2, a=50)], {"a": {"delivery": 20}, "b": {"delivery": 20}})
    assert _where(r["cheapest"]) == {"p1": "B", "p2": "A"} and r["cheapest"]["total"] == 150
    assert r["single"]["total"] == 170 and not r["single"]["missing"]


def test_free_delivery_from_an_amount_and_quantities():
    stores = {"a": {"delivery": 25, "free_from": 200}, "b": {"delivery": 25}}
    r = basket.plan([_i(1, a=100, b=99, qty=2)], stores)
    assert r["cheapest"]["total"] == 200 and r["cheapest"]["delivery"] == 0 and not r["cheapest"]["assumed"]


def test_unknown_delivery_is_assumed_and_said():
    r = basket.plan([_i(1, a=100), _i(2, b=10)], {"a": {"delivery": 0}}, guess=20)
    assert r["cheapest"]["total"] == 130 and r["cheapest"]["assumed"]
    assert {g["store"]: g["delivery_known"] for g in r["cheapest"]["stores"]} == {"A": True, "B": False}


def test_each_offer_of_a_comparator_is_another_store():
    r = basket.plan([_i(1, cmp=100, a=105), _i(2, cmp=100, a=105)], {}, guess=20)
    assert _where(r["cheapest"]) == {"p1": "A", "p2": "A"} and r["cheapest"]["total"] == 230


def test_products_nobody_sells():
    r = basket.plan([_i(1, a=10), _i(2)], {})
    assert r["cheapest"]["missing"] == ["p2"] and r["single"] is None
    assert basket.plan([_i(1)], {}) == {"cheapest": None, "single": None} == basket.plan([], {})


def test_as_good_as_trying_everything():
    rnd = random.Random(7)
    for _ in range(300):
        stores = {s: {"delivery": rnd.choice([0, 15, 20, 30]), "free_from": rnd.choice([None, 150, 300])} for s in "abcd"}
        items = [_i(n, rnd.choice([1, 1, 2]), **{s: rnd.randint(20, 160) for s in "abcd" if rnd.random() < .7} or {"a": 50}) for n in range(4)]
        options = {i["id"]: basket.sellers_of(i) for i in items}
        exact = min(basket.cost(dict(enumerate(c)), items, options, stores, 0) for c in itertools.product(*(options[n] for n in range(4))))
        assert basket.plan(items, stores)["cheapest"]["total"] <= exact * 1.01


def test_a_long_list_is_planned_quickly():
    rnd = random.Random(1)
    names = [f"s{n}" for n in range(40)]
    items = [_i(n, **{s: rnd.randint(50, 500) for s in names if rnd.random() < .6}) for n in range(30)]
    t = time.perf_counter()
    basket.plan(items, {s: {"delivery": 20} for s in names})
    assert time.perf_counter() - t < 3


def _client(monkeypatch, prices):
    from fastapi.testclient import TestClient
    import app as appmod
    import db
    db.seed_stores(appmod.BUILTIN_STORES)
    db.basket_remove()

    async def fetch(store, q, settings, **_):
        if store["id"] not in prices:
            return {"items": [], "error": None}
        if prices[store["id"]] is None:
            return {"items": [], "error": "blocked"}
        return {"items": [{"title": t, "price": p, "url": f"https://{store['id']}.ro/{p}", "store": store["name"], "store_id": store["id"],
                           "stock": s} for t, p, s in prices[store["id"]]], "error": None}

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(appmod, "fetch_store", fetch)
    monkeypatch.setattr(appmod, "comparator_fallback", nothing)
    return TestClient(appmod.app), prices


def test_list_through_the_app(monkeypatch):
    c, prices = _client(monkeypatch, {
        "itgalaxy": [("Canon EOS R50 Body", 3000, None), ("Canon EOS R50 Body rosu", 2900, "Out of stock")],
        "vexio": [("Canon EOS R50 Body", 3100, None)], "f64": None})
    r = c.post("/api/basket", json={"q": "canon eos r50", "qty": 2, "exact": True}).json()
    assert r["items"][0]["best"] == 3000 and r["items"][0]["stores"] == 2 and "F64" in r["items"][0]["silent"]
    assert r["cheapest"]["products"] == 6000 and r["cheapest"]["delivery"] == 20 and r["cheapest"]["assumed"]
    i = r["items"][0]["id"]
    assert c.patch(f"/api/basket/{i}", json={"qty": 1}).json()["cheapest"]["products"] == 3000
    for bad in (0, 100, "2", None, True, 1.5):
        assert c.patch(f"/api/basket/{i}", json={"qty": bad}).status_code == 400, bad
    assert c.patch("/api/basket/999", json={"qty": 1}).status_code == 404
    # the same product again does not appear twice
    assert len(c.post("/api/basket", json={"q": "Canon EOS R50", "exact": True}).json()["items"]) == 1
    # nobody answers: the known prices stay
    for k in list(prices):
        prices[k] = None
    monkeypatch.setattr("app.choose_stores", lambda *a, **k: [s for s in __import__("db").stores() if s["id"] in prices])
    assert c.post(f"/api/basket/{i}/refresh").json()["items"][0]["best"] == 3000
    assert c.delete(f"/api/basket/{i}").json()["items"] == []


def test_list_is_in_the_backup(monkeypatch):
    c, _ = _client(monkeypatch, {})
    c.post("/api/basket", json={"q": "canon eos r50", "qty": 3, "exact": True, "search": False})
    saved = c.get("/api/admin/export").json()
    assert saved["basket"] == [{"q": "canon eos r50", "qty": 3, "opts": {}}]
    c.delete("/api/basket")
    c.post("/api/admin/import", json={"basket": saved["basket"] + [{"q": "x"}, 5, {"q": "abc", "qty": -4}]})
    assert [(i["q"], i["qty"]) for i in c.get("/api/basket").json()["items"]] == [("canon eos r50", 3)]
    c.delete("/api/basket")


def test_the_store_behind_the_comparator(monkeypatch):
    offers = [{"title": "x", "price": 10, "url": f"https://shopmania.ro/{n}", "store": "it-fashion.ro via ShopMania", "store_id": "cmp", "comparator": True}
              for n in (1, 2)]
    r = basket.plan([{"id": n, "q": "x", "qty": 1, "offers": [offers[n]]} for n in (0, 1)], {}, 20)
    assert r["cheapest"]["delivery"] == 20 and len(r["cheapest"]["stores"]) == 1
    offers[0]["free"] = True
    assert basket.plan([{"id": 1, "q": "x", "qty": 1, "offers": [offers[0]]}], {}, 20)["cheapest"]["total"] == 10
