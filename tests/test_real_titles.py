"""Titles seen in real stores and ads, with the answer a person would give."""
import pytest

import db
import stores
from app import sh_reject_reason
from matching import parse_price, reject_reason

OK = [
    ("televizor lg oled 55", "Televizor LG OLED55B6ELC 55inch 138cm OLED 4K 120Hz Negru"),
    ("televizor lg oled 55", "LG 55EG910V - Televizor OLED 3D curbat 139 cm, Full HD"),
    ("televizor lg oled 55", "Televizor LG OLED, 139 cm"),
    ("samsung galaxy s24 256gb", "Samsung S24 5G 256 GB Yelow Titanium"),
    ("samsung 990 pro 1tb", "SAMSUNG 1TB 990 PRO M.2 PCIe M.2 2280 MZ-V9P1T0BW"),
    ("samsung 990 pro 1tb", "SSD 990 PRO 1TB PCI Express 4.0 x4 M.2 2280"),
    ("airpods pro 2", "Casti Apple Airpods 2 Pro sigilate"),
    ("galaxy watch 7", "Samsung Galaxy Watch 7, 44 mm, GPS, Silver aluminum case, Silver strap"),
    ("xiaomi 14t pro", "Vând Xiaomi 14T Pro 512GB – Titan Black + 5 Huse"),
    ("macbook air m3", "MacBook Air 13, M3 + Husa protectie"),
    ("iphone 13", "Iphone 13, cutie, accesorii"),
    ("aspirator robot", "Robot de Aspirare Xiaomi Vacuum 5 Pro EU 20000Pa Statie Automata Alb"),
    ("msi b650 tomahawk", "Placa de baza MSI B650 Tomahawk WiFi"),
    ("rtx 4060", "Placa video Gigabyte GeForce RTX 4060 EAGLE OC 8GB"),
    ("rtx 4060", "RTX 4060 testata pe PC, impecabila"),
    ("corsair ddr5 32gb", "Memorie laptop Corsair Vengeance DDR5 32GB"),
    ("laptop rtx 4060", "Laptop Asus TUF A15 RTX 4060 16GB RAM 512GB SSD"),
]
NOT_OK = [
    ("canon eos r50", "Canon EOS R50V Aparat Foto Mirrorless 24MP Body", "other model"),
    ("frigider samsung", "Frigider Samus SW064E, mic, cu 1 usa", "other model"),
    ("frigider samsung", "Placă frigider Samsung", "accessory"),
    ("televizor lg oled 55", "Televizor LG OLED65C41LA 65inch", "other model"),
    ("iphone 13", "Placa de baza iphone 13", "accessory"),
    ("iphone 13", "Cutie de iphone 13", "accessory"),
    ("ps5 slim", "PS5 Slim Disc Horizontal Stand High & Low", "accessory"),
    ("ps5 slim", "Ventilator PS5 slim", "accessory"),
    ("macbook air m3", 'Spigen Thin Fit, crystal clear - Macbook Air 15" M3/M2', "accessory"),
    ("garmin fenix 7", "Garmin QuickFit 22 Curea Smartwatch Fenix 7 Silicon Flame Red", "accessory"),
    ("rtx 4060", 'Gigabyte G5 Laptop 15.6" i5-12500H GeForce RTX 4060 16GB RAM 512GB SSD', "computer that contains it"),
    ("samsung 990 pro 1tb", "PC Gaming RTX 5080 32 GB si 1 TB SSD Samsung 990 pro", "computer that contains it"),
]


@pytest.mark.parametrize("query,title", OK)
def test_real_product_is_kept(query, title):
    assert reject_reason(title, query, False) is None


@pytest.mark.parametrize("query,title,reason", NOT_OK)
def test_something_else_is_left_out(query, title, reason):
    assert reject_reason(title, query, False) == reason


def test_copies_are_not_the_product():
    assert sh_reject_reason("Casti over ear Sony WH-1000XM5 nu sunt originale") == "not original"
    assert sh_reject_reason("Casti Sony WH-1000XM5 originale") is None


# ---------- Dedeman: the decimals are in a separate element and only discounts are marked "finalPrice" ----------

CARD = """<div class="item product product-item"><div class="product-item-info">
<a class="product-item-link" href="/ro/p/{n}">Televizor {n}</a><div class="price-box">{price}</div>
<span class="text-availability">Disponibil online</span></div></div>"""
FULL = """<span class="final-price"><span data-price-amount="2049.00" data-price-type="oldPrice">
<span class="price">2049.<span>00</span> <span>lei</span></span></span></span>"""
SALE = """<span class="old-price"><span data-price-amount="2699.00" data-price-type="oldPrice">2699.</span></span>
<span class="special-price"><span data-price-amount="2299.01" data-price-type="finalPrice">2299.</span></span>"""


def test_dedeman_prices():
    html = ('<li class="product-item"><a class="product-name"></a></li>'
            + CARD.format(n=1, price=FULL) + CARD.format(n=2, price=SALE))
    items = stores.parse_store("magento", html, "https://www.dedeman.ro/")
    assert [(i["price"], i["old_price"]) for i in items] == [(2049.0, None), (2299.01, 2699.0)]


def test_price_with_decimals_apart():
    assert parse_price("2049. 00 lei") == 2049.0
    assert parse_price("2299. 01 lei /bucată") == 2299.01


def test_wrong_dedeman_history_is_removed_once():
    url = "https://www.dedeman.ro/x"
    row = [{"title": "TV", "price": 90, "store": "Dedeman", "url": url}]
    db.set_value("fixed_dedeman_prices", False)
    db.record_prices(row)
    db.forget_wrong_prices()
    assert not db.q("SELECT 1 FROM prices WHERE url=?", (url,))
    db.record_prices(row)  # later prices stay
    db.forget_wrong_prices()
    assert db.q("SELECT 1 FROM prices WHERE url=?", (url,))
