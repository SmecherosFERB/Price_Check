"""Reading a shop nobody described before: its search address and its products."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import detect  # noqa: E402
import topics  # noqa: E402
from stores import BUILTIN_STORES, PLATFORMS, SUGGESTED_STORES, parse_generic  # noqa: E402


def cards(n, make):
    return "<html><body><div class='list'>" + "".join(make(i) for i in range(1, n + 1)) + "</div></body></html>"


def test_address_declared_for_search_engines():
    html = '<script>{"@type":"WebSite","potentialAction":{"@type":"SearchAction","target":{"@type":"EntryPoint","urlTemplate":"https:\\/\\/x.ro\\/cauta?q={search_term_string}"}}}</script>'
    assert detect.template_declared(html, "https://x.ro") == "https://x.ro/cauta?q={q+}"
    assert detect.template_declared(html, "https://other.ro") is None  # an address on another site is not trusted
    coded = '{"@type":"SearchAction","target":"https://www.x.ro/search/%7Bterm%7D"}'
    assert detect.template_declared(coded, "https://x.ro") == "https://www.x.ro/search/{q}"


def test_search_field_with_any_name():
    html = '<form action="/produse"><input type="text" name="c" placeholder="Cauta in site..."></form>'
    assert detect.template_from_form(html, "https://x.ro") == "https://x.ro/produse?c={q+}"
    assert detect.template_from_form('<form action="/news"><input type="text" name="email" placeholder="Adresa ta"></form>', "https://x.ro") is None


def test_words_that_start_like_cart_are_products():
    html = cards(4, lambda i: f'<div class="p"><a href="/carte/dune-vol-{i}"><h3>Dune volumul {i} - Frank Herbert</h3></a><p>{50 + i},49 Lei</p></div>')
    got = parse_generic(html, "https://x.ro")
    assert [g["price"] for g in got] == [51.49, 52.49, 53.49, 54.49] and got[0]["url"] == "https://x.ro/carte/dune-vol-1"


def test_price_glued_to_the_currency_and_number_in_the_class():
    html = cards(3, lambda i: f'<div class="item product-{1000 + i}"><a href="/joc-{i}">Super Mario Odyssey {i}</a><span class="price">27{i},94Lei</span></div>')
    assert [g["price"] for g in parse_generic(html, "https://x.ro")] == [271.94, 272.94, 273.94]


def test_card_that_is_one_link_keeps_only_the_name():
    html = cards(3, lambda i: f'<div class="c"><a href="/p/{i}"><h3>SAMSUNG Galaxy S25 varianta {i}</h3><b>In stoc</b><h4>4.16{i},71 RON</h4></a></div>')
    got = parse_generic(html, "https://x.ro")
    assert got[0]["title"] == "SAMSUNG Galaxy S25 varianta 1" and got[0]["price"] == 4161.71


def test_button_text_is_not_a_name():
    html = cards(5, lambda i: f'<div class="c"><a href="/compara?id={i}">Adaugare la comparatie produs</a><a href="/x{i}">Vezi in camera ta acum</a>'
                              f'<a href="/p{i}">Husa magnetica Soul X{i}</a><b>{30 + i} lei</b></div>')
    assert [g["title"] for g in parse_generic(html, "https://x.ro")] == [f"Husa magnetica Soul X{i}" for i in range(1, 6)]


def test_prices_without_vat():
    both = cards(3, lambda i: f'<div class="c"><a href="/p{i}">Samsung 990 PRO SSD {i} TB</a><div><span>1 00{i},00 RON</span> fara TVA</div><div><span>1 21{i},21 RON</span> cu TVA</div></div>')
    assert [g["price"] for g in parse_generic(both, "https://x.ro")] == [1211.21, 1212.21, 1213.21]
    net = cards(3, lambda i: f'<div class="c"><a href="/p{i}">Samsung 990 PRO SSD {i} TB</a><div><span>100{i} lei</span> + TVA</div></div>')
    assert parse_generic(net, "https://x.ro")[0]["price"] == round(1001 * 1.21, 2)


def test_cashback_is_not_the_price():
    html = cards(3, lambda i: f'<div class="c"><a href="/p{i}">Masina de gaurit Campion {i}</a><span class="pret">42{i},00<small>lei</small></span>'
                              f'<div class="cb">+21,30 lei in Wallet</div></div>')
    assert [g["price"] for g in parse_generic(html, "https://x.ro")] == [421, 422, 423]


def test_products_described_in_the_page():
    html = cards(2, lambda i: f'<div itemscope itemtype="https://schema.org/Product"><a itemprop="url" href="/p{i}"><h3 itemprop="name">Folie iPhone 15 v{i}</h3></a>'
                              f'<div itemprop="brand" itemscope itemtype="https://schema.org/Thing"><meta itemprop="name" content="3mk"></div>'
                              f'<div itemprop="offers" itemscope itemtype="https://schema.org/Offer"><meta itemprop="price" content="{20 + i}.99">'
                              f'<link itemprop="availability" href="https://schema.org/{"InStock" if i == 1 else "OutOfStock"}"></div></div>')
    got = parse_generic(html, "https://x.ro")
    assert [(g["title"], g["price"], g["stock"]) for g in got] == [("Folie iPhone 15 v1", 21.99, None), ("Folie iPhone 15 v2", 22.99, "Out of stock")]


@pytest.mark.parametrize("query,topic,expected", [
    ("iphone 15 128gb", "tools", False), ("bormasina bosch", "tools", True), ("mașină de găurit", "tools", True), ("tigaie tefal", "games", False),
    ("zelda", "games", True), ("harry potter", "tools", True), ("esp32", "modules", True), ("husa iphone 15", "phone-parts", True), ("rtx 5070", "kitchen", False),
])
def test_what_a_search_is_about(query, topic, expected):
    assert topics.sells({"sells": topic}, query) is expected
    assert topics.sells({"sells": None}, query) and topics.sells({}, query)


def test_never_left_without_stores():
    only = [{"id": "a", "sells": "tools"}]
    assert topics.split(only, "iphone 15") == (only, [])
    ask, out = topics.split(only + [{"id": "b"}], "iphone 15")
    assert [s["id"] for s in ask] == ["b"] and [s["id"] for s in out] == ["a"]


def test_store_lists_are_consistent():
    ids = [s["id"] for s in BUILTIN_STORES + SUGGESTED_STORES]
    assert len(ids) == len(set(ids))
    for s in BUILTIN_STORES + SUGGESTED_STORES:
        assert all(t in topics.TOPICS for t in (s.get("sells") or "").split(",") if t)
        assert s.get("platform", "generic") in PLATFORMS
        assert "{q" in s.get("search_url", s.get("url")) or "platform" not in s


def test_other_addresses_are_tried_until_one_has_the_product(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    asked = []

    async def fake_fetch(store, q, settings, **_):
        asked.append(store["search_url"])
        found = {"https://x.ro/a?q={q+}": [], "https://x.ro/b?q={q+}": [{"title": "Produs nou"}], "https://x.ro/c?q={q+}": [{"title": "Televizor Samsung"}]}
        return {"items": found[store["search_url"]], "error": None}

    monkeypatch.setattr(appmod.fetcher, "fetch", fake_fetch)
    info = {"name": "X", "homepage": "https://x.ro", "platform": "generic", "search_url": "https://x.ro/a?q={q+}",
            "others": [("generic", "https://x.ro/b?q={q+}"), ("generic", "https://x.ro/c?q={q+}")]}
    used, res = asyncio.run(appmod.try_new_store(dict(info), ("samsung",), {}))
    assert used["search_url"] == "https://x.ro/c?q={q+}" and len(asked) == 3

    async def refuses(store, q, settings, **_):
        asked.append(store["search_url"])
        return {"items": [], "error": "blocked by anti-bot (403)", "blocked": True}

    asked.clear()
    monkeypatch.setattr(appmod.fetcher, "fetch", refuses)
    asyncio.run(appmod.try_new_store(dict(info), ("samsung", "televizor"), {}))
    assert len(asked) == 1  # it said no: we do not insist


def test_things_are_not_searched_among_books_or_tools():
    import topics
    books, tools = {"sells": "books"}, {"sells": "tools"}
    assert not topics.sells(books, "miere") and not topics.sells(books, "topor") and topics.sells(tools, "topor")
    assert not topics.sells(tools, "rochie de seara") and topics.sells(books, "ion rebreanu") and topics.sells(books, "carte bucate")


def test_makers_are_not_typing_mistakes():
    from matching import correct_query
    seen = {"milk": 9, "pump": 9, "dome": 9, "switch": 9, "time": 9}
    for q in ("ciocolata milka", "adidasi puma", "sapun dove", "ceas swatch", "detergent tide"):
        assert correct_query(q, seen) == q


def test_a_highlighted_part_of_a_word_stays_in_the_word():
    from bs4 import BeautifulSoup
    from stores import _words
    for html, text in (("<a>Perie <b>Telescop</b>ica MNC</a>", "Perie Telescopica MNC"), ("<a><span>Nou</span><span>resigilat</span></a>", "Nou resigilat"),
                       ('<a>micro<span class="highlight">scop</span> USB</a>', "microscop USB"), ("<p>1.299<sup>99</sup> <span>lei</span></p>", "1.299 99 lei"),
                       ('<a>Hota <span style="background-color: #ff0">Telescop</span>ica 60 cm</a>', "Hota Telescopica 60 cm"),
                       ("<a><b>Samsung</b>Galaxy</a>", "Samsung Galaxy"), ("<a><i class='icon'></i>drona</a>", "drona")):
        assert _words(BeautifulSoup(html, "lxml")) == text


def test_a_maker_says_what_is_searched():
    import topics
    for query, topic, not_asked in (("roborock s8", "appliances", "toys"), ("jbl flip 6", "tv-audio", "tools"), ("sony wh-1000xm5", "tv-audio", "pets"),
                                    ("tp-link archer ax55", "computers", "toys"), ("oral-b io9", "appliances", "modules"), ("stihl ms 170", "tools", "games")):
        assert topic in topics.about(query) and topics.sells({"sells": topic}, query) and not topics.sells({"sells": not_asked}, query)
    assert not topics.about("samsung s24")  # makes everything


def test_shops_with_only_narrow_things_are_asked_only_for_them():
    import topics
    from stores import BUILTIN_STORES
    asked = lambda q: {s["id"] for s in topics.split([s for s in BUILTIN_STORES if s.get("kind") != "sh"], q)[0]}  # noqa: E731
    narrow = {"maxipet", "parfimo", "makeup", "ropharma", "bikexcs", "pescarexpert", "claumar"}
    assert asked("lanseta crap") & narrow == {"pescarexpert", "claumar"}
    assert asked("dior sauvage") & narrow == {"parfimo", "makeup"}
    assert asked("bicicleta mtb") & narrow == {"bikexcs"} and asked("tensiometru") & narrow == {"ropharma"}
    assert asked("hrana pisici") & narrow == {"maxipet"}
    for q in ("iphone 15", "zelda tears of the kingdom", "camera foto sony", "bormasina", "frigider", "xyz abc"):
        assert not asked(q) & narrow and "vexio" in asked(q), q


def test_makeup_says_what_kind_of_product_it_is():
    from stores import parse_store
    card = ('<div class="ProductCard__card x"><a class="ProductCard__link" href="/product/{i}/"><img src="https://i.makeup.ro/{i}.webp"></a>'
            '<a class="ProductCard__title y" href="/product/{i}/">Dior Sauvage</a><div class="ProductCard__subTitle z">{k}</div>'
            '<div class="Price__price"><span class="Price__priceCurrent a">{p} lei</span><span class="Price__priceOld b">766 lei</span></div></div>')
    html = "<html><body>" + card.format(i=1, k="Parfum", p=544) + card.format(i=2, k="Deodorant", p=193) + card.format(i=1, k="Parfum", p=544) + "</body></html>"
    items = parse_store("makeup", html, "https://makeup.ro/search/?q=dior")
    assert [(i["title"], i["price"], i["old_price"]) for i in items] == [("Dior Sauvage, Parfum", 544.0, 766.0), ("Dior Sauvage, Deodorant", 193.0, 766.0)]
    assert items[0]["url"] == "https://makeup.ro/product/1/" and items[0]["image"].endswith("1.webp")


def test_a_shop_is_tested_with_something_it_sells():
    import topics
    assert topics.test_word({"sells": "fishing"}) == "lanseta" and topics.test_word({"sells": "beauty"}) == "parfum"
    assert topics.test_word({}) == topics.test_word({"sells": "tv-audio,computers"}) == "samsung"
    assert set(topics.TRY) <= set(topics.TOPICS)
    menu = ["Lansete crap", "Mulinete feeder", "Naluci rapitor", "Undite", "Avertizoare", "Contact", "Despre noi", "Cont"]
    assert topics.words_of_site(menu)[0] == "lanseta" and topics.words_of_site(["Contact", "Despre noi", "Cont"]) == ()


def test_opencart_with_the_brand_above_the_name():
    from stores import parse_store
    html = ('<div class="product-layout"><div class="side-product"><div class="name"><a href="/rama">Rama foto</a></div><div class="price">45 Lei</div></div></div>'
            '<div class="product-layout"><div class="product-thumb"><div class="caption"><div class="stats"><a href="/bambino">Bambino</a></div>'
            '<div class="name"><a href="/carucior-3in1">Carucior 3 in 1</a></div><div class="price"><span class="price-new">1.119,00 Lei</span></div></div></div></div>')
    items = parse_store("opencart", html, "https://x.ro/")
    assert {(i["title"], i["price"]) for i in items} == {("Carucior 3 in 1", 1119.0)}


def test_a_bookshop_does_not_write_book_in_its_titles():
    import topics
    books, games, all_ = {"sells": "books"}, {"sells": "games,tv-audio"}, {}
    assert topics.for_store(books, "carte harry potter") == topics.for_store(books, "harry potter carte") == "harry potter"
    assert topics.for_store(games, "joc spiderman ps5") == "spiderman ps5" and topics.for_store(all_, "carte harry potter") == "carte harry potter"
    assert topics.for_store(books, "carte") == "carte" and topics.for_store({"sells": "books,toys"}, "carte lego") == "carte lego"


def test_a_heart_and_a_loader_are_not_the_picture():
    from stores import parse_store
    card = ('<li><div class="product in-stoc"><a href="/samsung-990-evo-plus-{i}tb"><img src="/css/heart.svg"><img src="/gfx/ajax-loader-new.gif"><img src="/img/{i}.jpg"></a>'
            '<h2 class="product-name"><a href="/samsung-990-evo-plus-{i}tb">Samsung 990 EVO Plus {i} TB</a></h2><div class="info-stoc"><span>{s}</span></div>'
            '<div class="price">1210.00 Lei</div></div></li>')
    items = parse_store("generic", "<html><body><ul>" + card.format(i=1, s="in stoc") + card.format(i=2, s="indisponibil") + card.format(i=4, s="in stoc") + "</ul></body></html>", "https://x.ro/")
    assert [(i["image"], i["stock"]) for i in items] == [("https://x.ro/img/1.jpg", "in stoc"), ("https://x.ro/img/2.jpg", "indisponibil"), ("https://x.ro/img/4.jpg", "in stoc")]


def test_jocurinoi_says_for_which_console():
    from stores import PLATFORMS, parse_store
    card = ('<div class="product-layout"><a class="primary" href="/gta-{i}" title="Grand Theft Auto V"><img src="/i/{i}.jpg"></a><span class="price">{i}15,15Lei</span>'
            '<div class="label-stock">In stock</div><div class="product-platform">{p}</div></div>')
    items = parse_store("jocurinoi", card.format(i=1, p="PS5") + card.format(i=2, p="Nintendo SW") + card.format(i=3, p="XBOX X"), "https://www.jocurinoi.ro/")
    assert [(i["title"], i["price"]) for i in items] == [("Grand Theft Auto V - PS5", 115.15), ("Grand Theft Auto V - Nintendo Switch", 215.15),
                                                         ("Grand Theft Auto V - Xbox Series X", 315.15)]
    ask = PLATFORMS["jocurinoi"]["ask"]
    assert ask("joc spider-man ps5") == "spider-man" and ask("fifa xbox series x") == "fifa" and ask("ps5") == "ps5" and ask("nintendo switch 2") == "nintendo switch 2"
