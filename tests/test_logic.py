import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from bs4 import BeautifulSoup  # noqa: E402

from matching import (complete, correct_query, did_you_mean, is_accessory, is_out_of_stock, is_refurbished, matches, model_name,  # noqa: E402
                      parse_price, price_from_element, rank_suggestions, reject_reason, word_set)


@pytest.mark.parametrize("text,value", [
    ("1.299,99 Lei", 1299.99), ("1299.99", 1299.99), ("1 299,99 lei", 1299.99), ("35 ,99 RON", 35.99),
    ("Pretul minim 30 zile: 1.499,99 Lei", 1499.99), ("de la 3.550,00 RON", 3550.0), ("1.299", 1299.0),
    ("4416.3", 4416.3), (0, None), ("", None), (None, None),
])
def test_parse_price(text, value):
    assert parse_price(text) == value


def test_price_with_decimals_in_sup():
    el = BeautifulSoup('<p class="product-new-price">1.299<sup>99</sup> <span>Lei</span></p>', "lxml").p
    assert price_from_element(el) == 1299.99


@pytest.mark.parametrize("title,query", [
    ("Canon EOS R50 V Camera vlogging", "canon eos r50"),       # V = other model
    ("Sony A7 III body", "sony a7"),                            # III = other model
    ("Placa video MSI GeForce RTX 4060 Ti 8GB", "rtx 4060"),    # Ti = other model
    ("Samsung Galaxy S24+ 256GB", "samsung galaxy s24"),        # + = Plus
])
def test_variants_are_other_models(title, query):
    assert not matches(title, query, False)


def test_variant_kept_when_searched():
    assert matches("Canon EOS R50 V Camera vlogging", "canon eos r50 v", False)
    assert matches("Placa video MSI GeForce RTX 4060 Ti 8GB", "rtx 4060 ti", False)


@pytest.mark.parametrize("title", [
    "SmallRig 4214 Cage pentru Canon EOS R50",
    "Folie sticla compatibila cu iPhone 16",
    "Husa Spigen for Samsung Galaxy S24",
])
def test_accessory_for_product(title):
    q = title.split("pentru")[-1].split("for")[-1].split("cu")[-1].strip()
    assert is_accessory(title, q)


def test_product_with_gift_is_not_accessory():
    assert not is_accessory("Telefon Samsung Galaxy S24 cu husa cadou", "samsung galaxy s24")
    assert not is_accessory("Canon EOS R50 Kit cu Obiectiv RF-S 18-45mm", "canon eos r50")


def test_refurbished_and_stock():
    assert is_refurbished("iPhone 15 128GB - Resigilat")
    assert is_refurbished("Sony a7 III - body SH-1037280")
    assert not is_refurbished("iPhone 15 128GB Resigilat", "iphone 15 resigilat")
    assert not is_refurbished("Samsung Galaxy S24 Shadow Black")
    assert is_out_of_stock("Stoc epuizat")
    assert is_out_of_stock("Momentan indisponibil")
    assert not is_out_of_stock("In stoc")
    assert not is_out_of_stock(None)


def test_blocked_words():
    assert reject_reason("iPhone 15 128GB Grade B", "iphone 15", False, blocked=word_set("grade b, renew")) == "blocked word"
    assert reject_reason("iPhone 15 128GB", "iphone 15", False, blocked=word_set("grade b")) is None


def test_model_name_and_suggestions():
    assert model_name("Căști OPPO Enco Air5 Pro ETEL1, True Wireless, In-Ear") == "OPPO Enco Air5 Pro"
    names = ["Căști OPPO Enco Air5 Pro ETEL1, True Wireless", "Căști OPPO Enco Buds3 Pro ETEK1, True Wireless",
             "Apple iPhone 16 128GB"]
    assert rank_suggestions("oppo enco bu", names)[0] == "OPPO Enco Buds3 Pro"
    assert "OPPO Enco Buds3 Pro" in did_you_mean("oppo buds 5 pro", names)


def test_clean_query():
    from matching import clean_query
    assert clean_query("pret iphone 16 ieftin") == "iphone 16"
    assert clean_query("cel mai ieftin Samsung S24") == "Samsung S24"
    assert clean_query("oferta") == "oferta"


def test_colors_ro_en_and_bare_capacity():
    assert matches("Apple iPhone 16 128GB Black", "iphone 16 negru", False)
    assert not matches("Apple iPhone 16 128GB White", "iphone 16 negru", False)
    assert matches("Apple iPhone 16 128GB", "iphone 16 negru", False)  # no color in the title: it stays
    assert matches("Samsung Galaxy S24 256GB Onyx Black", "samsung s24 256", False)
    assert not matches("Samsung Galaxy S24 128GB", "samsung s24 256", False)
    assert not matches("Monitor 2560x1440", "monitor 256", False)


@pytest.mark.parametrize("typed", ["playstation portal", "steelseries arctis nova 7", "oral b io", "bialetti moka", "elgato stream deck",
                                   "huawei matebook", "onyx boox", "harman kardon", "wuthering", "qwertal soundflex"])
def test_real_names_are_not_corrected(typed):
    seen = {"portabil": 39, "hama": 1, "calda": 1, "arctic": 5, "soundbar": 9}
    assert correct_query(typed, seen) == typed


@pytest.mark.parametrize("typed, right", [("samsng s24", "samsung s24"), ("ipohne 15", "iphone 15"), ("xioami 14t", "xiaomi 14t"),
                                          ("logitec mx", "logitech mx"), ("playsation 5", "playstation 5"), ("motorolla edge", "motorola edge"),
                                          ("panasnoic lumix", "panasonic lumix"), ("huwaei p60", "huawei p60"), ("televizro lg", "televizor lg")])
def test_common_typos_are_corrected(typed, right):
    assert correct_query(typed, {}) == right


def test_did_you_mean_completes_the_name():
    titles = ["Synology DiskStation DS224+ NAS Intel Celeron", "NAS Synology DS224+ 2GB", "NAS Synology DS225+"]
    assert did_you_mean("synology ds224", titles)[0] == "synology ds224 plus"
    assert matches(titles[0], "synology ds224 plus", False)


@pytest.mark.parametrize("typed, first", [("iphone 1", "Apple iPhone 18 Pro"), ("casti s", "Casti Sony WH-1000XM5"), ("gopro", "GoPro Hero 13 Black"),
                                          ("rtx 5070 t", "Nvidia GeForce RTX 5070 Ti"), ("playst", "Sony PlayStation 5"), ("tv lg", "Televizor LG OLED 55"),
                                          ("airf", "Airfryer Philips"), ("ps5 p", "Sony PlayStation 5 Pro")])
def test_autocomplete_knows_common_products(typed, first):
    assert complete(typed)[0] == first


def test_autocomplete_offers_own_searches_first_and_nothing_unrelated():
    assert complete("iph", ["iphone 13 128gb", "samsung s24"])[0] == "iphone 13 128gb"
    assert complete("qwzx") == [] and complete("") == []
    assert all("oppo" in n.lower() for n in complete("opp"))


def test_known_products_find_themselves():
    """Every name offered must survive a search for it: not corrected into another word, and matching itself."""
    from matching import KNOWN_PRODUCTS
    for name, _ in KNOWN_PRODUCTS:
        assert correct_query(name, {}) == name, name
        assert matches(name, name, False), name


def test_real_words_are_not_corrected():
    from matching import correct_query
    for q in ("adata ssd 1tb", "intex piscina", "covor", "laptop defect", "antena wifi", "polita", "tablet samsung", "cooper", "boya microfon"):
        assert correct_query(q, {}) == q
    assert correct_query("kindel paperwhite", {}) == "kindle paperwhite"
    assert correct_query("roborok s8", {}) == "roborock s8"


@pytest.mark.parametrize("typed,meant", [
    ("ifon 16", "iphone 16"), ("aifon 15 pro", "iphone 15 pro"), ("eirpods pro", "airpods pro"), ("pleistation 5", "playstation 5"),
    ("samsug s24", "samsung s24"), ("xiaomy redmi note 14", "xiaomi redmi note 14"), ("leptop asus", "laptop asus"), ("Apple AirPods 4", "Apple AirPods 4")])
def test_names_written_by_ear(typed, meant):
    assert correct_query(typed, {}) == meant


def test_ads_written_by_ear_are_found():
    assert matches("Vand ifon 13 pro 128gb", "iphone 13 pro", False) and matches("Vând iphon13", "iphone 13", False)
    assert not matches("Vand ifon 13 pro 128gb", "iphone 13", False)
    assert not matches("Microfon 13", "iphone 13", False) and not matches("Telefon 13", "iphone 13", False)


def test_a_real_word_is_not_corrected(monkeypatch):
    import asyncio

    import app as appmod
    import db
    asked = []

    async def names(w, _s):
        asked.append(w)
        return ["Zelotron A", "Zelotron B 2", "Lampa Zelotron"] if w == "zelotron" else ["Samsung Galaxy"]
    monkeypatch.setattr(appmod, "web_suggestions", names)
    monkeypatch.setattr(db, "vocabulary", lambda: {"celeron": 9, "zelatron": 9})
    s = db.settings()
    assert appmod.correct_query("zelotron x5", db.vocabulary()) == "zelatron x5"
    assert asyncio.run(appmod.correct_online("zelotron x5", s)) == "zelotron x5"
    assert asyncio.run(appmod.correct_online("televizr s24", s)) == "televizor s24"
    asyncio.run(appmod.correct_online("televizr zelotron", s))
    assert asked == ["zelotron", "televizr"]  # each word once
    assert asyncio.run(appmod.correct_online("televizr", {**s, "suggest_from_web": False})) == "televizor" and len(asked) == 2
