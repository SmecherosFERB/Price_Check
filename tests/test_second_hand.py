"""Second hand: the ad readers, the site selection and the filters."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from stores import FX_RON, BUILTIN_STORES, PLATFORMS, build_url, parse_store  # noqa: E402

OLX_STATE = {"listing": {"listing": {"ads": [
    {"title": "iPhone 13 128GB", "url": "https://www.olx.ro/d/oferta/iphone-13-ID1.html",
     "price": {"regularPrice": {"value": 1500, "currencyCode": "RON"}},
     "photos": ["https://cdn.olx/x;s=754x1000"], "location": {"cityName": "Cluj"},
     "params": [{"key": "state", "normalizedValue": "used"}]},
    {"title": "iPhone 13 mini", "url": "https://www.olx.ro/d/oferta/iphone-13-mini-ID2.html",
     "price": {"regularPrice": {"value": 300, "currencyCode": "EUR"}}, "photos": [], "location": {}},
    {"title": "Schimb iPhone 13", "url": "https://www.olx.ro/d/oferta/x-ID3.html", "price": {"exchange": True}},
]}}}


def test_olx_reads_prerendered_state_and_converts_eur():
    html = "<script>window.__PRERENDERED_STATE__= " + json.dumps(json.dumps(OLX_STATE)) + ";</script>"
    items = parse_store("olx", html, "https://www.olx.ro/oferte/q-iphone-13/")
    assert [i["price"] for i in items] == [1500, 300 * FX_RON["EUR"]]  # the ad without a price is skipped
    assert items[0]["location"] == "Cluj" and items[0]["sh_state"] == "Used"
    assert items[0]["condition"] == "second-hand" and items[1]["orig_price"] == "300 EUR"


def test_publi24_cards():
    html = """<div class="article-item"><img src="https://s3.publi24.ro/a.webp">
      <h2 class="article-title"><a href="/anunturi/electronice/anunt/iphone-13/abc.html">iPhone 13 128GB</a></h2>
      <p class="article-location">Constanta</p>
      <span class="article-price"><span class="new-price">1,850 RON</span><span class="old-price">1,950 RON</span></span></div>"""
    [it] = parse_store("publi24", html, "https://www.publi24.ro/anunturi/?q=iphone")
    assert it["price"] == 1850 and it["old_price"] == 1950
    assert it["url"] == "https://www.publi24.ro/anunturi/electronice/anunt/iphone-13/abc.html"


def test_lajumate_next_data():
    data = {"props": {"pageProps": {"adsServer": [
        {"id": 7, "slug": "iphone-13", "title": "Iphone 13", "price": "800.00", "currency": "lei",
         "mainImage": {"path": "media/i/a.webp"}, "city": {"name": "Pitesti"},
         "ad_fields": [{"name": "condition", "value": "Utilizat"}]}]}}}
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
    [it] = parse_store("lajumate", html, "https://lajumate.ro/cauta_iphone.html")
    assert it["url"] == "https://lajumate.ro/ad/iphone-13-7" and it["price"] == 800 and it["location"] == "Pitesti"


def test_vinted_cards_use_total_price():
    tid = "product-item-id-11"
    html = f"""<div data-testid="{tid}"><img src="https://images1.vinted.net/a.jpg" alt="x">
      <a data-testid="{tid}--overlay-link" href="/items/11-iphone-13?referrer=catalog"
         title="iPhone 13 128GB, brand: Apple, stare: Foarte bună, 728.42"></a>
      <p data-testid="{tid}--description-subtitle">Foarte bună</p>
      <span data-testid="{tid}--price-text">728,42 RON</span>
      <span data-testid="total-combined-price">768,34 RON</span></div>"""
    [it] = parse_store("vinted", html, "https://www.vinted.ro/catalog?search_text=iphone")
    assert it["title"] == "iPhone 13 128GB" and it["price"] == 768.34
    assert it["url"] == "https://www.vinted.ro/items/11-iphone-13" and it["sh_state"] == "Very good"


def test_olx_url_uses_dashes():
    assert build_url("https://www.olx.ro/oferte/q-{q-}/", "Oppo Enco Buds 5 Pro") == \
        "https://www.olx.ro/oferte/q-oppo-enco-buds-5-pro/"


def test_builtin_second_hand_sites():
    sh = {s["id"] for s in BUILTIN_STORES if s.get("kind") == "sh"}
    assert {"olx", "publi24", "lajumate", "vinted", "okazii"} <= sh


def test_sh_sites_only_when_button_is_on(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    appmod.db.seed_stores(BUILTIN_STORES)
    ids = lambda **kw: {s["id"] for s in appmod.choose_stores(**kw)}  # noqa: E731
    assert "olx" not in ids() and "emag" in ids()
    assert {"olx", "emag"} <= ids(sh=True)
    assert ids(sh=True, sh_stores="olx,vinted", shops=False) == {"olx", "vinted"}
    assert ids(stores="emag", sh=True, sh_stores="olx") == {"emag", "olx"}


def test_aggregate_keeps_sh_offers_and_drops_wanted_and_broken_ads():
    import app as appmod
    sh = {"title": "iPhone 13 128GB", "url": "https://olx/1", "price": 1500, "store_id": "olx", "store": "OLX",
          "condition": "second-hand"}
    buy = {**sh, "title": "Cumpar iPhone 13", "url": "https://olx/2"}
    broken = {**sh, "title": "iPhone 13 defect pentru piese", "url": "https://olx/3"}
    shop = {"title": "Apple iPhone 13 128GB", "url": "https://emag/1", "price": 3000, "store_id": "emag",
            "store": "eMAG"}
    shops = [{**shop, "url": f"https://emag/{i}", "price": 3000 + i} for i in range(3)]
    opts = {"limit": 50, "per_store": 0, "accessories": False, "refurb": False, "in_stock": False,
            "sh_ids": {"olx"}}
    settings = appmod.db.settings()
    data = appmod.aggregate("iphone 13", {"olx": {"items": [sh, buy, broken]}, "emag": {"items": shops}}, opts,
                            settings, {"olx": "OLX", "emag": "eMAG"}, final=False)
    by_url = {o["url"]: o for o in data["offers"]}
    assert by_url["https://olx/1"]["sh"] and not by_url["https://olx/1"]["suspect"]
    counts = data["hidden"]["counts"]
    assert counts["wanted-to-buy ad"] == 1 and counts["broken / for parts"] == 1


def test_builtin_stores_are_well_formed():
    """Every built-in store has a known platform, a search address with a placeholder and a unique id."""
    ids = [s["id"] for s in BUILTIN_STORES]
    assert len(ids) == len(set(ids))
    for s in BUILTIN_STORES:
        assert s["platform"] in PLATFORMS, s["id"]
        assert "{q" in s["search_url"], s["id"]
    by_id = {s["id"]: s for s in BUILTIN_STORES}
    assert build_url(by_id["dedeman"]["search_url"], "aspirator robot") == \
        "https://www.dedeman.ro/catalogsearch/result/?q=aspirator+robot"
    assert build_url(by_id["auchan"]["search_url"], "tv 55").startswith("https://www.auchan.ro/api/catalog_system/")


def test_publi24_is_asked_in_the_right_section():
    from stores import build_url
    t = "https://www.publi24.ro/anunturi/?q={q+}"
    assert build_url(t, "frigider") == "https://www.publi24.ro/anunturi/electronice/?q=frigider"
    assert build_url(t, "canapea extensibila") == "https://www.publi24.ro/anunturi/casa-si-gradina/?q=canapea+extensibila"
    assert build_url(t, "carucior") == "https://www.publi24.ro/anunturi/mama-si-copilul/?q=carucior"
    assert build_url(t, "iphone 13") == "https://www.publi24.ro/anunturi/?q=iphone+13"  # every section


def test_an_empty_answer_is_soon_asked_again(monkeypatch):
    import time

    import fetcher
    now = time.time()
    monkeypatch.setitem(fetcher._cache, ("olx", "masina de spalat"), (now - 900, [], {}))
    monkeypatch.setitem(fetcher._cache, ("olx", "frigider"), (now - 900, [{"title": "Frigider"}], {}))
    assert fetcher.cache_get(("olx", "masina de spalat"), 3600) is None
    assert fetcher.cache_get(("olx", "frigider"), 3600)
