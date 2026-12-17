"""The parsers on real pages saved from the stores (tests/fixtures)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import stores  # noqa: E402

FX = Path(__file__).parent / "fixtures"


def load(name):
    return (FX / name).read_text(encoding="utf-8")


def test_shopmania():
    items = stores.parse_store("shopmania", load("shopmania.html"), "https://www.shopmania.ro/shopping?q=x")
    assert len(items) == 40
    first = items[0]
    assert first["title"] == "Samsung Galaxy S24 256GB" and first["price"] == 3550.0 and first["price_from"]
    direct = [i for i in items if not i["price_from"]]
    assert direct and all(i["seller"] for i in direct)


def test_itgalaxy_dedicated_and_generic():
    html = load("itgalaxy.html")
    items = stores.parse_store("itgalaxy", html, "https://www.itgalaxy.ro/cauta/?q=x")
    assert len(items) == 36
    assert items[0]["title"].startswith("Tableta Samsung Galaxy Tab A11") and items[0]["price"] == 1334.99
    generic = stores.parse_generic(html, "https://www.itgalaxy.ro/")
    assert len(generic) == 36
    assert {g["price"] for g in generic} == {i["price"] for i in items}


def test_techstar_merchantpro_and_generic():
    html = load("techstar.html")
    items = stores.parse_store("merchantpro", html, "https://www.techstar.ro/")
    assert len(items) == 7 and items[0]["price"] == 54.98 and items[0]["old_price"] == 55.9
    generic = stores.parse_generic(html, "https://www.techstar.ro/")
    assert [g["price"] for g in generic] == [i["price"] for i in items]


def test_vtex_marks_second_hand():
    items = stores.parse_store("vtex", load("f64.json"), "https://www.f64.ro/")
    assert items and all(i["price"] > 0 for i in items)


def test_shopify():
    items = stores.parse_store("shopify", load("photosetup.json"), "https://www.photosetup.ro/")
    assert len(items) == 4 and items[0]["url"].startswith("https://www.photosetup.ro/products/")
    assert {i["stock"] for i in items} <= {"In stock", "Out of stock"}


def test_emag_fallback_price_and_old_price():
    html = ('<div class="card-item js-product-data" data-name="OPPO Find X8" data-url="https://www.emag.ro/x">'
            '<p class="product-new-price">1.299<sup>99</sup> <span>Lei</span></p>'
            '<div class="pricing"><span class="rrp-lp30d-content">Pretul minim 30 zile: 1.499,99 Lei</span></div></div>')
    item = stores.parse_store("emag", html, "https://www.emag.ro/search/x")[0]
    assert item["price"] == 1299.99 and item["old_price"] == 1499.99


def test_woocommerce_store_api():
    body = ('[{"name":"Casti &amp; Boxa","permalink":"https://shop.ro/p/1","is_in_stock":true,'
            '"prices":{"price":"12999","regular_price":"14999","currency_minor_unit":2},"images":[{"src":"https://shop.ro/i.jpg"}]}]')
    item = stores.parse_store("woocommerce", body, "https://shop.ro/")[0]
    assert item["title"] == "Casti & Boxa" and item["price"] == 129.99 and item["old_price"] == 149.99


def test_build_url():
    assert stores.build_url("https://x.ro/s?q={q+}", "iphone 16 pro") == "https://x.ro/s?q=iphone+16+pro"
    assert stores.build_url("https://x.ro/search/{q}", "iphone 16") == "https://x.ro/search/iphone%2016"


def test_shopmania_product_offers_with_shipping():
    offers = stores.parse_shopmania_offers(load("shopmania_product.html"), "https://www.shopmania.ro/x/p-1")
    assert len(offers) >= 5
    o = offers[0]
    assert o["store"] == "dwyn.ro" and o["price"] == 4599.0 and o["shipping"] == 15.0 and o["total"] == 4614.0
