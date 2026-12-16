"""Pagina de cautare altex.ro/cauta/?q= (Next.js): produsele din datele paginii sau din HTML."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from stores import BUILTIN_STORES, build_url, parse_altex  # noqa: E402

BASE = "https://altex.ro/cauta/?q=samsung"
PRODUCTS = [
    {"name": "Telefon SAMSUNG Galaxy S24, 256GB, 8GB RAM, Onyx Black", "price": 3999.99, "regular_price": 4599.99,
     "url_key": "telefon-samsung-galaxy-s24-256gb", "sku": "SM-S921B", "image": "/s/m/sm-s921.jpg",
     "stock_status": 1},
    {"name": "Telefon SAMSUNG Galaxy A55 5G, 128GB", "price": {"value": 1799}, "url_key": "telefon-samsung-a55",
     "sku": "SM-A556B", "stock_status": 0},
]


def test_next_data_page():
    data = {"props": {"pageProps": {"search": {"products": PRODUCTS, "total": 2}}}}
    html = f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'
    items = parse_altex(html, BASE)
    assert [i["price"] for i in items] == [3999.99, 1799]
    assert items[0]["url"] == "https://altex.ro/telefon-samsung-galaxy-s24-256gb/cpd/SM-S921B/"
    assert items[0]["old_price"] == 4599.99 and items[0]["image"].startswith("https://lcdn.altex.ro/")
    assert items[0]["stock"] == "In stoc" and items[1]["stock"] == "Stoc epuizat"


def test_react_server_components_page():
    payload = '3:["$","div",null,{"children":' + json.dumps({"products": PRODUCTS}) + '}]\n'
    html = f'<html><body><script>self.__next_f.push([1,{json.dumps(payload)}])</script></body></html>'
    items = parse_altex(html, BASE)
    assert len(items) == 2 and items[0]["title"].startswith("Telefon SAMSUNG Galaxy S24")


def test_html_cards_fallback():
    html = """<html><body><ul>
      <li class="Product"><a href="/telefon-samsung-galaxy-s24/cpd/X1/">Telefon SAMSUNG Galaxy S24</a>
        <div class="Price"><span class="Price-int">3.999</span><sup>,99</sup> <span>lei</span></div></li>
      <li class="Product"><a href="/telefon-samsung-galaxy-a55/cpd/X2/">Telefon SAMSUNG Galaxy A55</a>
        <div class="Price"><span class="Price-int">1.799</span><sup>,00</sup> <span>lei</span></div></li>
    </ul></body></html>"""
    items = parse_altex(html, BASE)
    assert len(items) == 2 and items[0]["url"].startswith("https://altex.ro/telefon-samsung-galaxy-s24")
    assert [i["price"] for i in items] == [3999.99, 1799.0]


def test_altex_uses_search_page():
    altex = next(s for s in BUILTIN_STORES if s["id"] == "altex")
    assert build_url(altex["search_url"], "samsung galaxy s24") == "https://altex.ro/cauta/?q=samsung+galaxy+s24"


def test_old_altex_url_is_migrated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import db
    db.x("DELETE FROM stores WHERE id='altex'")
    db.x("INSERT INTO stores(id,name,search_url,platform,color,enabled,builtin) VALUES('altex','Altex',"
         "'https://fenrir.altex.ro/v2/catalog/search/{q}?size=48','fenrir','#E4002B',1,1)")
    db.seed_stores(BUILTIN_STORES)
    row = db.store("altex")
    assert row["search_url"] == "https://altex.ro/cauta/?q={q+}" and row["platform"] == "altex"
