"""The stores: the search address and how to read the results of each one.

verified=True  -> the parser was written and tested on real pages of the store.
verified=False -> written from the known structure of the site; if the store changes it,
                  the generic parser takes over automatically (it finds the product cards by itself).
"""
import json
import re
import unicodedata
from html import unescape
from urllib.parse import quote, quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

import topics
from matching import parse_price, price_from_element


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


_NOT_A_PICTURE = re.compile(r"loader|placeholder|spacer|blank\.(gif|png)|/lazy|no[-_]?image", re.I)


def _img(el, base: str = "") -> str | None:
    if el is None:
        return None
    for attr in ("data-src", "data-original", "data-lazy", "data-lazy-src", "src"):
        v = el.get(attr)
        if v and not v.startswith("data:") and not v.endswith(".svg") and not _NOT_A_PICTURE.search(v.rsplit("/", 1)[-1]):
            return urljoin(base, v.strip())
    srcset = el.get("data-srcset") or el.get("srcset")
    if srcset:
        return urljoin(base, srcset.split(",")[0].split()[0])
    return None


def _card_img(card, base: str = "") -> str | None:
    """The first real picture of a product card: the first <img> can be a heart or a badge."""
    return next((src for src in (_img(i, base) for i in card.find_all("img")) if src), None)


_STOCK_WORDS = re.compile(r"sto[ck]|disponibil|epuizat|availab|comanda|livrare", re.I)


def _stock(card) -> str | None:
    """What a card says about the stock: the shortest text of the elements named so, not the whole card ("product in-stoc")."""
    said = [t for t in (_text(x) for x in card.select("[class*=stoc], [class*=stock], [class*=availab], [class*=disponib]")) if t and len(t) <= 60]
    return min(said, key=lambda t: (not _STOCK_WORDS.search(t), len(t)), default=None)


HIGHLIGHT = {"b", "em", "i", "mark", "strong", "font"}


def _highlighted(a, b) -> bool:
    """Is one of two neighbouring pieces of text a highlighted part of the element the other one is in?"""
    return any((inner.name in HIGHLIGHT or "highlight" in " ".join(inner.get("class") or []) or "background" in (inner.get("style") or "")) for inner, outer in ((a, b), (b, a)) if inner.parent is outer)


def _words(el) -> str:
    """The text of an element, with a space between its parts. Not inside a word, though: some stores highlight
    the words searched ("<b>telescop</b>ica"), which is one word."""
    out, last = "", None
    for s in el.strings:
        if out[-1:].isalpha() and s[:1].islower() and _highlighted(last.parent, s.parent):
            out += s
        else:
            out += " " + s
        if s.strip():
            last = s
    return " ".join(out.split())


def _text(el) -> str | None:
    return _words(el) if el is not None else None


# ---------- generic parser (JSON-LD + product-card recognition) ----------

_CURRENCY_NODE = re.compile(r"(?<![^\W\d_])(lei|ron)\b", re.I)  # also "278,94Lei"
_OLD_CLASS = re.compile(r"(^|[-_])(old|rrp|pvp|initial|before|vechi|was|crossed|strike|strikethrough|recomandat|"
                        r"line-through)([-_]|$)|(full|list|regular)[-_]?price|price[-_]?(full|list|regular)", re.I)
_SKIP_LINK = re.compile(r"^#|^javascript:|^mailto:|^tel:|/(?:cart|cos|wishlist|favorite|compara|compare|product_compare|login|cont|account|checkout)"
                        r"(?=[/?#.]|$)|[?&]add-to-cart=", re.I)  # whole words: "/carte/..." and "/cosmetice/..." are products


_NOT_A_PRICE = re.compile(r"reducere|economis|discount|salvez|rat[ae]\b|/\s*luna|lunar|transport|livrare|"
                          r"cashback|wallet|voucher|puncte|garantie|asigurare|economie|^\s*\+", re.I)


VAT = 0.21  # Romania, since August 2025
_WITHOUT_VAT = re.compile(r"(?:f[aă]r[aă]|excl\w*\.?|\+|plus)\s*tva", re.I)
_WITH_VAT = re.compile(r"(?:cu|incl\w*\.?|inclusiv)\s*tva|tva\s*incl", re.I)


def _price_element(node, stop=None):
    """Climb from the "lei"/"RON" text up to the element that holds a single whole price."""
    el = node.parent
    while el.parent is not None and el.parent is not stop:
        txt = _words(el.parent)
        if len(txt) > 40 or len(_CURRENCY_NODE.findall(txt)) > 1 or el.parent.find("a", href=True):
            break  # the price does not contain the product link: stop before the card
        el = el.parent
    return el


def _from_jsonld(s: BeautifulSoup, base: str) -> list[dict]:
    out = []

    def walk(node):
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = t if isinstance(t, list) else [t]
            if "Product" in types and node.get("name"):
                offers = node.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = offers.get("price") or offers.get("lowPrice")
                avail = str(offers.get("availability") or "")
                img = node.get("image")
                if isinstance(img, list):
                    img = img[0] if img else None
                if isinstance(img, dict):
                    img = img.get("url")
                out.append({"title": node["name"], "price": parse_price(price),
                            "url": urljoin(base, node.get("url") or offers.get("url") or ""),
                            "image": img, "stock": "Out of stock" if "OutOfStock" in avail else None})
            for key in ("@graph", "itemListElement", "item", "mainEntity"):
                if key in node:
                    walk(node[key])

    for sc in s.select('script[type="application/ld+json"]'):
        try:
            walk(json.loads(sc.string or ""))
        except (ValueError, TypeError):
            continue
    return [o for o in out if o["price"] and o["url"] and o["url"] != base]


def _product_links(el) -> list:
    return [a for a in el.find_all("a", href=True) if not _SKIP_LINK.search(a["href"])]


def said_once(title: str) -> str:
    """Some stores put the category before a name that already starts with it: "Smartwatch Smartwatch Garmin",
    "Consola Consolă Xbox"."""
    words = title.split()
    plain = ["".join(c for c in unicodedata.normalize("NFKD", w.lower()) if not unicodedata.combining(c)) for w in words[:14]]
    for n in range(1, 7):
        if len(words) > 2 * n and plain[:n] == plain[n:2 * n] and len("".join(plain[:n])) >= 4:
            words = words[n:]
            break
    return " ".join(words)


_PRICE_INSIDE = re.compile(r"\s*(?:\(\d+\)\s*)?\d[\d.\s]*(?:,\s?\d\d)?\s*(?:lei|ron)\b.*", re.I | re.S)


def _link_title(a) -> str:
    t = _words(a)
    if len(t) > 24 and _CURRENCY_NODE.search(t):  # the whole card is one link: its name is the heading in it
        name = a.select_one("h2, h3, h4, [itemprop=name]:not(meta)") or a.select_one("[class*=name], [class*=title]")
        inner = _words(name) if name is not None else ""
        if len(inner) < 8:
            inner = a.get("title") or (a.find("img") or {}).get("alt") or ""
        t = inner if len(inner) >= 8 else _PRICE_INSIDE.sub("", t) or t
    if len(t) < 8:
        t = a.get("title") or (a.find("img") or {}).get("alt") or t
    return t or ""


def _from_microdata(s: BeautifulSoup, base: str) -> list[dict]:
    """Products described with schema.org attributes in the page itself (itemprop="name", itemprop="price")."""
    out = []
    for card in s.select('[itemtype*="schema.org/Product"]'):
        name = next((n for n in card.select("[itemprop=name]")
                     if n.find_parent(attrs={"itemtype": True}) is card), None)
        price = card.select_one("[itemprop=price]") or card.select_one("[itemprop=lowPrice]")
        if name is None or price is None:
            continue
        title = (name.get("content") or _words(name) or "").strip()
        value = price.get("content") or _words(price)
        money = card.select_one("[itemprop=priceCurrency]")
        if money is not None and (money.get("content") or money.get_text(strip=True) or "RON").upper() not in ("RON", "LEI"):
            continue
        link = card.select_one("a[itemprop=url][href]") or next(iter(_product_links(card)), None)
        if link is None or len(title) < 4:
            continue
        stock = card.select_one("[itemprop=availability]")
        state = (stock.get("href") or stock.get("content") or _text(stock) or "") if stock is not None else ""
        out.append({"title": title, "url": urljoin(base, link["href"]), "price": parse_price(value), "old_price": None,
                    "image": _img(card.find("img"), base),
                    "stock": "Out of stock" if re.search(r"OutOfStock|SoldOut|Discontinued", state) else None})
    return [o for o in out if o["price"]]


def parse_generic(html: str, base: str) -> list[dict]:
    s = _soup(html)
    items = _from_jsonld(s, base)
    if len(items) >= 2:
        return items
    items = _from_microdata(s, base)
    if len(items) >= 2:
        return items
    for tag in s(["script", "style", "header", "footer", "nav"]):
        tag.decompose()

    # 1. the price elements: climb from the "lei"/"RON" text up to the element that holds the whole price
    price_els = []
    for node in s.find_all(string=_CURRENCY_NODE):
        el = _price_element(node)
        # compared as places, not as text: two products at the same price have equal elements
        if re.search(r"\d", el.get_text()) and all(el is not x for x in price_els):
            price_els.append(el)

    # 2. the card = the first ancestor with a product link; widen it as long as it does not catch other products
    cards = []
    for pe in price_els:
        card = pe.parent
        while card is not None and card.name not in ("body", "html"):
            links = [a for a in _product_links(card) if len(_link_title(a)) >= 12]
            if links:
                break
            card = card.parent
        if card is None or card.name in ("body", "html"):
            continue
        hrefs = {a["href"] for a in _product_links(card)}
        for _ in range(3):
            par = card.parent
            if par is None or par.name in ("body", "html"):
                break
            if {a["href"] for a in _product_links(par) if len(_link_title(a)) >= 12} - hrefs:
                break
            card = par
        if all(card is not x for x in cards):
            cards.append(card)

    # 3. keep the most common card type (the product list), not the banners
    def sig(c):  # "product-item freegifts-220480": the number is that of the product
        return c.name, tuple(sorted(k for k in c.get("class") or [] if not re.search(r"\d{3}|^(first|last|odd|even)$", k)))

    counts: dict = {}
    for c in cards:
        counts[sig(c)] = counts.get(sig(c), 0) + 1
    if not counts:
        return []
    best = max(counts, key=counts.get)
    if counts[best] < 2:
        return []

    # a text that is the same in many cards is a button ("Vezi în camera ta"), not a name
    said: dict = {}
    chosen = [c for c in cards if sig(c) == best]
    lists = {id(c.parent) for c in chosen}
    chosen = [c for c in cards if sig(c) == best or (c.name == best[0] and id(c.parent) in lists)]  # "card in-oferta" next to "card"
    for c in chosen:
        for t in {_link_title(a) for a in _product_links(c)}:
            said[t] = said.get(t, 0) + 1
    out = []
    for c in chosen:
        links = [a for a in _product_links(c) if len(_link_title(a)) >= 12 and (said[_link_title(a)] <= max(2, len(chosen) // 3))]
        if not links:
            continue
        name_el = c.select_one("[class*=name] a, [class*=title] a, a[class*=name], a[class*=title], h2 a, h3 a")
        a = name_el if name_el is not None and name_el.get("href") and (name_el in links or not _SKIP_LINK.search(name_el["href"])) else max(links, key=lambda x: len(_link_title(x)))
        prices, olds, net = [], [], []
        for pe in c.find_all(string=_CURRENCY_NODE):
            el = _price_element(pe, stop=c)
            v = price_from_element(el)
            near = _words(el)
            around = _words(el.parent) if el.parent is not None else ""
            if len(around) <= 60 and (el.parent is not c or len(_CURRENCY_NODE.findall(around)) < 2):
                near = around
            if not v or _NOT_A_PRICE.search(near):
                continue
            if _WITHOUT_VAT.search(near) and not _WITH_VAT.search(near):
                net.append(v)
                continue
            chain = [el]
            for x in el.parents:
                if x is c or len(chain) > 2:
                    break
                chain.append(x)
            old = any(x.name in ("del", "s", "strike") or any(_OLD_CLASS.search(k) for k in (x.get("class") or []))
                      for x in chain)
            (olds if old else prices).append(v)
        if not prices and olds:  # "regular-price" is the only price of a product that is not reduced
            prices, olds = [min(olds)], []
        if not prices and net:
            prices = [round(min(net) * (1 + VAT), 2)]
        if not prices:
            continue
        prices.sort()
        out.append({"title": _link_title(a), "url": urljoin(base, a["href"]), "price": prices[0],
                    "old_price": max(olds) if olds and max(olds) > prices[0] else None, "image": _card_img(c, base),
                    "stock": _stock(c)})
    return out


# ---------- dedicated parsers ----------

def parse_emag(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select("div.card-item.js-product-data"):
        title, price = None, None
        dp = c.select_one("[data-product]")
        if dp is not None:
            try:
                d = json.loads(dp["data-product"])
                title, price = d.get("product_name"), parse_price(d.get("price"))
            except (ValueError, TypeError, KeyError):
                pass
        title = title or c.get("data-name") or _text(c.select_one(".card-v2-title, a.product-title"))
        price = price or price_from_element(c.select_one(".product-new-price"))
        stock = c.select_one("[class*=text-availability]")
        old = c.select_one(".product-old-price s, .product-old-price, .rrp-lp30d-content")
        out.append({"title": title, "price": price, "url": c.get("data-url"),
                    "image": _img(c.select_one("img"), base), "stock": _text(stock),
                    "old_price": parse_price(_text(old)) if old else None})
    return out


def parse_cel(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select("div.product_data"):
        a = c.select_one("a.product_name")
        pr = c.select_one("span.price")
        if not a or not pr:
            continue
        stock = c.select_one(".info_stoc")
        seller = c.select_one(".oferte_alternative .specialColor")
        out.append({"title": _words(a), "url": urljoin(base, a.get("href", "")),
                    "price": parse_price(pr.get("content")) or price_from_element(pr),
                    "image": _img(c.select_one(".productListing-poza img"), base),
                    "stock": _text(stock).replace("Stoc:", "").strip() if stock else None,
                    "seller": _text(seller)})
    return out


def parse_shopmania(html: str, base: str):
    s = _soup(html)
    out = []
    for li in s.select("li.prod-item"):
        name = li.select_one(".prod-item-name")
        price = price_from_element(li.select_one(".prod-price"))
        if name is None or not price:
            continue
        title = _words(name)
        merchant = li.select_one(".prod-item-merchant-link")
        offers = _text(li.select_one("span.prod-offers"))
        shipping = _text(li.select_one(".prod-item-shipping"))
        img = li.select_one("noscript img") or li.select_one("img")
        url = name.get("href") or f"https://www.shopmania.ro/shopping?q={quote_plus(title)}"
        if merchant is not None:
            seller = merchant.get("title") or _text(merchant)
        else:
            offers = re.sub(r"\bofert[aă]\b", "offer", re.sub(r"\boferte\b", "offers", offers or ""))
            seller = f"{offers} on ShopMania" if offers else None
        out.append({"title": title, "price": price, "url": url, "image": _img(img, base),
                    "stock": shipping.split("|")[0].strip() if shipping else None, "seller": seller,
                    "price_from": merchant is None})  # "from X" = the lowest price among several stores
    return out


def parse_shopmania_offers(html: str, base: str) -> list[dict]:
    """The individual offers on a ShopMania product page (store, price, shipping, stock)."""
    s = _soup(html)
    out, seen = [], set()
    for r in s.select("div.offer-row"):
        price = price_from_element(r.select_one(".offer-price"))
        name = r.select_one(".offer-name")
        if not price or name is None:
            continue
        key = (r.select_one(".offer-site-img").get("alt") if r.select_one(".offer-site-img") else "",
               _words(name), price)
        if key in seen:  # the same offer also appears in the store's variants list
            continue
        seen.add(key)
        logo = r.select_one(".offer-site-img")
        ship_txt = _text(r.select_one(".offer-shipping")) or ""
        if re.search(r"gratuit", ship_txt, re.I):
            shipping = 0.0
        else:
            shipping = parse_price(ship_txt) if re.search(r"\d", ship_txt) else None
        out.append({"store": (logo.get("alt") if logo else None) or "?", "title": said_once(_words(name)),
                    "price": price, "shipping": shipping,
                    "total": round(price + shipping, 2) if shipping is not None else None,
                    "stock": _text(r.select_one(".offer-availability")), "url": base})
    return out


def parse_itgalaxy(html: str, base: str):
    s = _soup(html)
    out = []
    for a in s.select("h2.name a[href]"):
        pid = a.get("data-ecpid")
        card = a
        while card is not None and not (card.name == "div" and "position-relative" in (card.get("class") or [])
                                        and "row" in (card.get("class") or [])):
            card = card.parent
        card = card or a.parent
        price_el = s.find(id=f"price-{pid}") if pid else card.select_one("[id^=price-]")
        price = price_from_element(price_el)
        if not price:
            continue
        old = card.select_one(".old-price, del, s")
        out.append({"title": _words(a) or a.get("title"), "url": urljoin(base, a["href"]),
                    "price": price, "old_price": parse_price(_text(old)) if old else None,
                    "image": _img(card.select_one("img"), base), "stock": _text(card.select_one(".availability"))})
    return out


def parse_merchantpro(html: str, base: str):
    """Stores on the MerchantPro platform (e.g. Techstar)."""
    s = _soup(html)
    out = []
    for c in s.select("div.product.product--grid, div.product.product--list"):
        a = c.select_one("a.product__name")
        price = price_from_element(c.select_one(".product__info--price-gross"))
        if a is None or not price:
            continue
        old = c.select_one(".product__info--old-price-gross")
        stock = c.select_one("[class*=stock], [class*=availability]")
        out.append({"title": _words(a), "url": urljoin(base, a["href"]), "price": price,
                    "old_price": price_from_element(old) if old else None,
                    "image": _card_img(c, base), "stock": _text(stock)})
    return out


def parse_makeup(html: str, base: str):
    """MakeUp.ro writes "Dior Sauvage" on the perfume and on the deodorant; the line below the name says which one it is."""
    s = _soup(html)
    out, seen = [], set()
    for c in s.select("[class*=ProductCard__card]"):
        a = c.select_one("a[class*=ProductCard__title]")
        price = price_from_element(c.select_one("[class*=Price__priceCurrent]"))
        if a is None or not price or a.get("href") in seen:
            continue
        seen.add(a.get("href"))
        kind, title = _text(c.select_one("[class*=ProductCard__subTitle]")), _words(a)
        old = c.select_one("[class*=Price__priceOld]")
        out.append({"title": f"{title}, {kind}" if kind else title, "url": urljoin(base, a["href"]), "price": price,
                    "old_price": price_from_element(old) if old else None, "image": _img(c.select_one("img"), base), "stock": None})
    return out


def parse_magento(html: str, base: str):
    """Stores on Magento 2 (e.g. Flanco, iStyle)."""
    s = _soup(html)
    cards = [c for c in s.select("li.product-item") if c.select_one("[data-price-amount]")] or \
        s.select("div.product-item-info")
    out = []
    for c in cards:
        a = c.select_one("a.product-item-link, .product-item-name a, .product-name a")
        fp = c.select_one('[data-price-type="finalPrice"]') or c.select_one(".final-price [data-price-amount]")
        op = c.select_one('.old-price [data-price-type="oldPrice"]') or c.select_one('[data-price-type="oldPrice"]')
        if a is None or not a.get("href") or fp is None:
            continue
        op = None if op is fp else op
        price = parse_price(fp.get("data-price-amount")) or price_from_element(fp)
        old = (parse_price(op.get("data-price-amount")) or price_from_element(op)) if op else None
        stock = c.select_one(".stock.unavailable, .out-of-stock, .stock, .text-availability")
        out.append({"title": _words(a), "url": urljoin(base, a["href"]), "price": price,
                    "old_price": old, "image": _img(c.select_one("img.product-image-photo, img"), base),
                    "stock": _text(stock)})
    return out


def parse_pcgarage(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select("div.product_box"):
        a = c.select_one(".product_box_name a, .product_box_name h2 a")
        price = price_from_element(c.select_one(".product_box_price_container .price, .price"))
        if a is None or not price:
            continue
        old = c.select_one(".product_box_price_container .old-price, .price_old, del")
        out.append({"title": a.get("title") or _words(a), "url": urljoin(base, a["href"]),
                    "price": price, "old_price": price_from_element(old) if old else None,
                    "image": _img(c.select_one(".product_box_image img, img"), base),
                    "stock": _text(c.select_one(".product_box_availability"))})
    return out


def parse_evomag(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select(".nice_product_item"):
        a = c.select_one(".npi_name a, h2 a")
        price = price_from_element(c.select_one(".real_price, .price"))
        if a is None or not price:
            continue
        old = c.select_one(".old_price, del")
        out.append({"title": a.get("title") or _words(a), "url": urljoin(base, a["href"]),
                    "price": price, "old_price": price_from_element(old) if old else None,
                    "image": _img(c.select_one("img"), base),
                    "stock": _text(c.select_one(".stock_text, [class*=stock]"))})
    return out


def parse_vtex(body: str, base: str):
    """Stores on VTEX (e.g. F64) - public catalog API in JSON."""
    out = []
    for p in json.loads(body):
        items = p.get("items") or []
        if not items or not items[0].get("sellers"):
            continue
        it = items[0]
        offer = it["sellers"][0].get("commertialOffer") or {}
        price, lst = offer.get("Price"), offer.get("ListPrice")
        cats = " ".join(p.get("categories") or [])
        out.append({"title": p.get("productName"), "url": p.get("link"), "price": parse_price(price),
                    "old_price": parse_price(lst) if lst and price and lst > price else None,
                    "image": (it.get("images") or [{}])[0].get("imageUrl"),
                    "stock": "In stock" if offer.get("AvailableQuantity") else "Out of stock",
                    "condition": "second-hand" if re.search(r"consignatie|\(SH\)", cats, re.I) else None})
    return out


def parse_shopify(body: str, base: str):
    """Stores on Shopify (e.g. PhotoSetup) - predictive search in JSON."""
    out = []
    for p in json.loads(body).get("resources", {}).get("results", {}).get("products", []):
        price = parse_price(p.get("price"))
        old = parse_price(p.get("compare_at_price_max"))
        out.append({"title": p.get("title"), "url": urljoin(base, (p.get("url") or "").split("?")[0]),
                    "price": price, "old_price": old if old and price and old > price else None,
                    "image": p.get("image") or (p.get("featured_image") or {}).get("url"),
                    "stock": "In stock" if p.get("available") else "Out of stock"})
    return out


def _num(v):
    """Price from a number, text or object ({"value": 1299.99} / {"amount": ...})."""
    if isinstance(v, dict):
        v = v.get("value") or v.get("amount") or v.get("final") or v.get("current")
    return parse_price(v) if v not in (None, "", 0, "0") else None


def parse_fenrir(body: str, base: str):
    """Altex and Media Galaxy use the same catalog API (fenrir.<site>)."""
    d = json.loads(body)
    prods = d.get("products") or (d.get("data") or {}).get("products") or d.get("items") or []
    return _fenrir_items(prods, base)


def _fenrir_items(prods, base: str) -> list[dict]:
    host = urlparse(base).netloc.replace("fenrir.", "").replace("www.", "")
    site, cdn = host, "lcdn." + host
    out = []
    for x in prods:
        price = _num(x.get("price"))
        special = _num(x.get("special_price") or x.get("final_price"))
        regular = _num(x.get("regular_price") or x.get("old_price"))
        if special and (not price or special < price):
            regular, price = regular or price, special
        url = x.get("url")
        if not url and x.get("url_key") and x.get("sku"):
            url = f"https://{site}/{x['url_key']}/cpd/{x['sku']}/"
        img = x.get("image") or x.get("thumbnail")
        if img and img.startswith("/"):
            img = f"https://{cdn}/resize/media/catalog/product{img}"
        st = x.get("stock_status")
        if st is None and "in_stock" in x:
            st = x["in_stock"]
        stock = None if st is None else ("In stock" if st in (1, True, "in_stock", "1") else "Out of stock")
        if not price or not (x.get("name") or x.get("title")):
            continue
        out.append({"title": x.get("name") or x.get("title"), "url": urljoin(f"https://{site}/", url or ""),
                    "price": price, "old_price": regular if regular and price and regular > price else None,
                    "image": img if isinstance(img, str) else None, "stock": stock})
    return out


_PRICE_KEYS = ("price", "final_price", "special_price", "regular_price")


def _looks_like_product(x) -> bool:
    return (isinstance(x, dict) and isinstance(x.get("name") or x.get("title"), str)
            and any(x.get(k) not in (None, "", 0) for k in _PRICE_KEYS)
            and bool(x.get("url_key") or x.get("url") or x.get("sku")))


def _walk_products(node, found: list, depth: int = 0):
    if depth > 40 or len(found) > 500:
        return
    if isinstance(node, dict):
        if _looks_like_product(node):
            found.append(node)
            return
        for v in node.values():
            _walk_products(v, found, depth + 1)
    elif isinstance(node, list):
        for v in node:
            _walk_products(v, found, depth + 1)


def _json_blobs(html: str):
    """The JSON blobs in a Next.js page: __NEXT_DATA__, application/json and the self.__next_f fragments."""
    for m in re.finditer(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S):
        try:
            yield json.loads(m.group(1))
        except ValueError:
            pass
    chunks = []
    for m in re.finditer(r'self\.__next_f\.push\(\[\d+,\s*("(?:[^"\\]|\\.)*")\]\)', html, re.S):
        try:
            chunks.append(json.loads(m.group(1)))
        except ValueError:
            pass
    text = "".join(chunks)
    dec, i = json.JSONDecoder(), 0
    while True:
        i = text.find("{", i)
        if i < 0:
            break
        try:
            obj, end = dec.raw_decode(text, i)
            yield obj
            i = end
        except ValueError:
            i += 1


def parse_altex(html: str, base: str) -> list[dict]:
    """The altex.ro/cauta/?q= search page (Next.js): products from the page data, otherwise from the HTML."""
    if html.lstrip().startswith("{"):
        return parse_fenrir(html, base)
    found: list = []
    for blob in _json_blobs(html):
        _walk_products(blob, found)
    items, seen = [], set()
    for it in _fenrir_items(found, base):
        if it["url"] not in seen:
            seen.add(it["url"])
            items.append(it)
    return items or parse_generic(html, base)


def parse_woocommerce(body: str, base: str):
    """WordPress + WooCommerce stores - public Store API (JSON)."""
    out = []
    data = json.loads(body)
    for p in data if isinstance(data, list) else []:
        pr = p.get("prices") or {}
        div = 10 ** int(pr.get("currency_minor_unit") or 0)
        cur = parse_price(pr.get("price"))
        reg = parse_price(pr.get("regular_price"))
        price = cur / div if cur else None
        old = reg / div if reg else None
        imgs = p.get("images") or []
        out.append({"title": BeautifulSoup(p.get("name") or "", "lxml").get_text(" ", strip=True),
                    "url": p.get("permalink"), "price": price,
                    "old_price": old if old and price and old > price else None,
                    "image": imgs[0].get("thumbnail") or imgs[0].get("src") if imgs else None,
                    "stock": None if p.get("is_in_stock") is None else
                    ("In stock" if p.get("is_in_stock") else "Out of stock")})
    return out


def parse_prestashop(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select("article.product-miniature, div.product-miniature"):
        a = c.select_one(".product-title a, h2 a, h3 a")
        price = price_from_element(c.select_one("span.price, .product-price"))
        if a is None or not price:
            continue
        old = c.select_one(".regular-price")
        out.append({"title": _words(a), "url": urljoin(base, a["href"]), "price": price,
                    "old_price": price_from_element(old) if old else None,
                    "image": _img(c.select_one("img"), base),
                    "stock": _text(c.select_one(".product-availability, [class*=stock]"))})
    return out


def parse_opencart(html: str, base: str):
    s = _soup(html)
    out = []
    for c in s.select("div.product-thumb, div.product-layout"):
        if c.select_one(".side-product") or c.find_parent(class_="side-product"):
            continue  # "Bestsellers" next to the results (Journal theme)
        a = c.select_one(".name a, h4 a") or c.select_one(".caption a")
        pe = c.select_one(".price-new") or c.select_one(".price")
        if a is None or pe is None:
            continue
        for tax in pe.select(".price-tax, .price-old"):
            tax.extract()
        price = price_from_element(pe)
        if not price:
            continue
        old = c.select_one(".price-old")
        out.append({"title": _words(a), "url": urljoin(base, a["href"]), "price": price,
                    "old_price": price_from_element(old) if old else None,
                    "image": _img(c.select_one("img"), base), "stock": None})
    return out


_JN_PLATFORM = [(re.compile(r"\bNintendo SW\s*2\b", re.I), "Nintendo Switch 2"), (re.compile(r"\bNintendo SW\b", re.I), "Nintendo Switch"), (re.compile(r"\bXBOX X\b", re.I), "Xbox Series X")]


def parse_jocurinoi(html: str, base: str):
    """JocuriNoi: the title is only "Grand Theft Auto V"; the console stands on a badge next to it."""
    out = []
    for c in _soup(html).select("div.product-layout"):
        a, price = c.select_one("a.primary[title], a[title]"), price_from_element(c.select_one(".price-new") or c.select_one(".price"))
        if a is None or not price:
            continue
        title, on = a["title"].strip(), _text(c.select_one(".product-platform")) or ""
        for rx, name in _JN_PLATFORM:
            on = rx.sub(name, on)
        said = set(title.lower().split())
        old = c.select_one(".price-old")
        out.append({"title": title if not on or set(on.lower().split()) <= said else f"{title} - {on}", "url": urljoin(base, a["href"]), "price": price,
                    "old_price": price_from_element(old) if old else None, "image": _card_img(c, base), "stock": _text(c.select_one(".label-stock"))})
    return out


def _without_console(q: str) -> str:
    """JocuriNoi looks only in the names, where "PS5" is not written."""
    rest = re.sub(r"\b(?:jocuri|joc|pentru|ps[1-5]|playstation(?: [1-5])?|xbox(?: (?:one|360|series(?: [xs])?))?|nintendo|switch(?: 2)?|pc)\b", " ", q, flags=re.I)
    return " ".join(rest.split()).replace("spiderman", "spider-man") if len(rest.strip()) >= 3 else q


# ---------- second hand (classified ads) ----------

# RON for one unit, only for ads priced in a foreign currency. Starting values; fx.py brings the daily rates.
FX_RON = {"EUR": 5.35, "USD": 5.0, "GBP": 6.4}


# Condition labels seen on Romanian ad sites -> English (anything else is shown as written)
_STATES = {"nou": "New", "nou cu eticheta": "New with tags", "nou fara eticheta": "New without tags",
           "stare foarte buna": "Very good", "foarte buna": "Very good", "stare buna": "Good", "buna": "Good",
           "satisfacatoare": "Fair", "utilizat": "Used", "folosit": "Used", "second hand": "Used",
           "pre-owned": "Used", "used": "Used", "brand new": "New", "new": "New", "new (other)": "New (other)",
           "open box": "Open box", "certified refurbished": "Refurbished", "seller refurbished": "Refurbished",
           "excellent - refurbished": "Refurbished", "for parts or not working": "For parts"}


def _state_en(state):
    if not state:
        return state
    key = "".join(c for c in unicodedata.normalize("NFKD", str(state).lower()) if not unicodedata.combining(c)).strip()
    return _STATES.get(key, state)


_STOCK_EN = [(re.compile(p), en) for p, en in (
    (r"limitat|ultim(?:ul|a|ele)|stoc redus|putine", "Last ones in stock"), (r"contacta|suna", "Ask the store about stock"),
    (r"furnizor|depozit", "In stock at the supplier"), (r"verifica disponib", "Check the stock online"),
    (r"precomanda", "Pre-order"), (r"la comanda", "On order"), (r"livrare gratuita|transport gratuit", "Free delivery"),
    (r"disponibil in magazin|stoc magazin", "In stock in the shop"), (r"disponibil online", "Available online"),
    (r"^(?:in stoc|pe stoc|disponibil|in stoc suficient|stoc suficient)$", "In stock"))]


def stock_en(text: str | None) -> str | None:
    """What the store says about stock and delivery, in the language of the app; unknown texts stay as they are."""
    if not text:
        return text
    text = " ".join(str(text).split())
    key = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)).strip(" .!")
    if re.fullmatch(r"\d+(?:[.,]\d+)? (?:ron|lei)", key):  # ShopMania shows the delivery cost in the same place
        return "Delivery " + re.sub(r"[.,]00(?= )", "", text.replace("lei", "RON"))
    return next((en for rx, en in _STOCK_EN if rx.search(key)), text)


def _sh_item(title, url, price, currency="RON", image=None, location=None, condition=None, old=None):
    """A second-hand ad in the common format; a price in a foreign currency is converted to RON."""
    price, old = _num(price), _num(old)
    if not title or not url or not price:
        return None
    note = None
    cur = {"€": "EUR", "$": "USD", "£": "GBP"}.get(str(currency or "").strip(), str(currency or "").upper())
    if cur in FX_RON:
        rate = FX_RON[cur]
        note = f"{price:g} {cur}"
        price, old = round(price * rate, 2), (round(old * rate, 2) if old else None)
    return {"title": " ".join(str(title).split()), "url": url, "price": price,
            "old_price": old if old and old > price else None, "image": image, "stock": None,
            "condition": "second-hand", "sh_state": _state_en(condition), "location": location, "orig_price": note}


def parse_olx(html: str, base: str) -> list[dict]:
    """olx.ro/oferte/q-.../ : the ads are in window.__PRERENDERED_STATE__ (JSON inside a string)."""
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:[^"\\]|\\.)*")', html)
    if not m:
        return []
    try:
        state = json.loads(json.loads(m.group(1)))
        ads = state["listing"]["listing"]["ads"]
    except (ValueError, KeyError, TypeError):
        return []
    out = []
    for a in ads:
        reg = ((a.get("price") or {}).get("regularPrice") or {})
        state_param = next((p.get("normalizedValue") or p.get("value") for p in a.get("params") or []
                            if p.get("key") == "state"), None)
        photos = a.get("photos") or []
        item = _sh_item(a.get("title"), a.get("url"), reg.get("value"), reg.get("currencyCode"),
                        photos[0].replace(";s=754x1000", ";s=300x300") if photos else None,
                        (a.get("location") or {}).get("cityName"),
                        _state_en({"used": "Used", "new": "New"}.get(state_param, state_param)))
        if item:
            out.append(item)
    return out


def parse_publi24(html: str, base: str) -> list[dict]:
    s = BeautifulSoup(html, "lxml")
    out = []
    for art in s.select("div.article-item"):
        a = art.select_one("h2.article-title a, .article-title a")
        price_el = art.select_one(".article-price .new-price") or art.select_one(".article-price")
        if not a or not price_el:
            continue
        txt = _words(price_el)
        old_el = art.select_one(".article-price .old-price")
        img = art.select_one("img")
        loc = art.select_one(".article-location")
        item = _sh_item(_words(a), urljoin(base, a.get("href", "")), parse_price(txt),
                        "EUR" if re.search(r"EUR|€", txt) else "RON",
                        (img.get("data-src") or img.get("src")) if img else None,
                        _words(loc) if loc else None,
                        old=parse_price(_words(old_el)) if old_el else None)
        if item:
            out.append(item)
    return out


def parse_lajumate(html: str, base: str) -> list[dict]:
    """lajumate.ro: the ads are in __NEXT_DATA__ (props.pageProps.adsServer)."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    try:
        ads = json.loads(m.group(1))["props"]["pageProps"].get("adsServer") or []
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    out = []
    for a in ads:
        img = (a.get("mainImage") or {}).get("path")
        cond = next((f.get("value") for f in a.get("ad_fields") or [] if f.get("name") == "condition"), None)
        item = _sh_item(a.get("title"), f"https://lajumate.ro/ad/{a.get('slug')}-{a.get('id')}",
                        a.get("price"), "EUR" if str(a.get("currency")).lower() in ("eur", "euro", "€") else "RON",
                        f"https://api-preprod.lajumate.ro/opt-image/{img}?w=210" if img else None,
                        (a.get("city") or {}).get("name"), cond)
        if item:
            out.append(item)
    return out


def parse_vinted(html: str, base: str) -> list[dict]:
    """vinted.ro/catalog?search_text= : the cards have data-testid="product-item-id-<id>"."""
    s = BeautifulSoup(html, "lxml")
    out = []
    for card in s.select('[data-testid^="product-item-id-"]'):
        tid = card.get("data-testid", "")
        if not re.fullmatch(r"product-item-id-\d+", tid):
            continue
        link = card.select_one(f'a[data-testid="{tid}--overlay-link"]')
        if not link:
            continue
        label = link.get("title") or _words(link)
        title = re.split(r",\s*(?:brand|marc[aă]|stare|m[aă]rime)\s*:", label, maxsplit=1)[0].strip(" ,")
        total = card.select_one('[data-testid="total-combined-price"]')
        price_el = total or card.select_one(f'[data-testid="{tid}--price-text"]')
        sub = card.select_one(f'[data-testid="{tid}--description-subtitle"]')
        img = card.select_one("img")
        item = _sh_item(title or (img.get("alt") if img else None), urljoin(base, link.get("href", "")).split("?")[0],
                        parse_price(_words(price_el)) if price_el else None, "RON",
                        img.get("src") if img else None, None, _words(sub) if sub else None)
        if item:
            out.append(item)
    return out


AD_DESC_MAX = 6000


def _html_text(fragment: str) -> str:
    """HTML (or plain text) -> readable plain text with line breaks."""
    if "<" in fragment:
        s = BeautifulSoup(fragment, "lxml")
        for br in s.find_all("br"):
            br.replace_with("\n")
        for blk in s.find_all(["p", "li", "div", "ol", "ul", "h1", "h2", "h3", "h4"]):
            blk.insert_before("\n")
            blk.insert_after("\n")
        fragment = s.get_text()
    lines = [" ".join(ln.split()) for ln in fragment.replace("\r", "\n").split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text[:AD_DESC_MAX].rstrip() + ("…" if len(text) > AD_DESC_MAX else "")


def parse_ad_description(html: str, base: str = "") -> str:
    """The full description of one second-hand ad page ("" when the page has none). Tries, in order:
    OLX state JSON, Lajumate page data, schema.org JSON-LD, itemprop/known containers, the meta description."""
    cands = []
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:[^"\\]|\\.)*")', html)
    if m:
        try:
            cands.append(json.loads(json.loads(m.group(1)))["ad"]["ad"]["description"])
        except (ValueError, KeyError, TypeError):
            pass
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            cands.append(json.loads(m.group(1))["props"]["pageProps"]["adData"]["description"])
        except (ValueError, KeyError, TypeError):
            pass
    s = BeautifulSoup(html, "lxml")
    for tag in s.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        for d in (data if isinstance(data, list) else [data]):
            if isinstance(d, dict) and d.get("@type") in ("Product", "Offer", "Vehicle") and d.get("description"):
                cands.append(d["description"])
    # structured data first; the longest wins because JSON-LD is often cut short
    texts = [_html_text(c) for c in cands if isinstance(c, str) and c.strip()]
    if texts:
        return max(texts, key=len)
    fallback = []
    for sel in ('[itemprop="description"]', ".article-description"):
        el = s.select_one(sel)
        if el:
            fallback.append(el.get_text("\n"))
    meta = s.select_one('meta[property="og:description"], meta[name="description"]')
    if meta and meta.get("content"):
        fallback.append(meta["content"])
    texts = [_html_text(c) for c in fallback if c.strip()]
    return max(texts, key=len) if texts else ""


def parse_ebay(html: str, base: str) -> list[dict]:
    """ebay.com/sch/i.html?_nkw= : both the classic layout (li.s-item) and the newer one (li.s-card)."""
    s = BeautifulSoup(html, "lxml")
    out = []
    for li in s.select("li.s-item, li.s-card"):
        title_el = li.select_one(".s-item__title, .s-card__title")
        link = li.select_one("a.s-item__link, a.s-card__link, a[href*='/itm/']")
        price_el = li.select_one(".s-item__price, .s-card__price")
        if not (title_el and link and price_el):
            continue
        for junk in title_el.select(".clipped, .s-card__new-listing, .LIGHT_HIGHLIGHT"):
            junk.decompose()  # the hidden "New listing" prefix
        title = " ".join(_words(title_el).split())
        href = link.get("href", "")
        if not title or title.lower().startswith("shop on ebay") or "/itm/" not in href:
            continue
        txt = _words(price_el)
        m = re.search(r"(US\s*\$|\$|£|€|EUR|USD|GBP|RON|lei)\s*([\d.,\s]+\d)", txt, re.I)
        if not m:
            continue
        sym = re.sub(r"\s", "", m.group(1)).upper().replace("US$", "$")
        cond_el = li.select_one(".SECONDARY_INFO, .s-card__subtitle")
        loc_el = li.select_one(".s-item__itemLocation, .s-item__location")
        if loc_el:
            loc = re.sub(r"^(from|located in)\s+", "", _words(loc_el), flags=re.I)
        else:
            loc = next((re.sub(r"^located in\s+", "", _words(t), flags=re.I)
                        for t in li.select(".s-card__attribute-row, .su-styled-text")
                        if re.match(r"(located in|from)\s", _words(t), re.I)), None)
        img = li.select_one("img")
        image = (img.get("data-src") or img.get("src")) if img else None
        item = _sh_item(title, urljoin(base, href).split("?")[0], parse_price(m.group(2)),
                        "RON" if sym in ("RON", "LEI") else sym, image if image and image.startswith("http") else None,
                        loc, _words(cond_el) if cond_el else None)
        if item:
            out.append(item)
    return out


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# platform -> (parser, JSON response?, search-address template built from the store address)
PLATFORMS: dict[str, dict] = {
    "emag": {"parse": parse_emag, "label": "eMAG"},
    "cel": {"parse": parse_cel, "label": "CEL.ro"},
    "shopmania": {"parse": parse_shopmania, "label": "ShopMania"},
    "itgalaxy": {"parse": parse_itgalaxy, "label": "ITGalaxy"},
    "pcgarage": {"parse": parse_pcgarage, "label": "PC Garage"},
    "evomag": {"parse": parse_evomag, "label": "evoMAG"},
    "fenrir": {"parse": parse_fenrir, "json": True, "label": "Altex / Media Galaxy (API)"},
    "altex": {"parse": parse_altex, "label": "Altex (search page)"},
    "magento": {"parse": parse_magento, "label": "Magento 2", "template": "{base}/catalogsearch/result/?q={q+}"},
    "shopify": {"parse": parse_shopify, "json": True, "label": "Shopify",
                "template": "{base}/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10"},
    "vtex": {"parse": parse_vtex, "json": True, "label": "VTEX",
             "template": "{base}/api/catalog_system/pub/products/search/?ft={q}&_from=0&_to=49"},
    "woocommerce": {"parse": parse_woocommerce, "json": True, "label": "WooCommerce",
                    "template": "{base}/wp-json/wc/store/v1/products?search={q}&per_page=50"},
    "prestashop": {"parse": parse_prestashop, "label": "PrestaShop",
                   "template": "{base}/index.php?controller=search&s={q+}"},
    "opencart": {"parse": parse_opencart, "label": "OpenCart",
                 "template": "{base}/index.php?route=product/search&search={q+}"},
    "merchantpro": {"parse": parse_merchantpro, "label": "MerchantPro", "template": "{base}/catalog?q={q+}"},
    "jocurinoi": {"parse": parse_jocurinoi, "label": "JocuriNoi", "ask": _without_console},
    "makeup": {"parse": parse_makeup, "label": "MakeUp"},
    "olx": {"parse": parse_olx, "label": "OLX (classified ads)"},
    "publi24": {"parse": parse_publi24, "label": "Publi24 (classified ads)"},
    "lajumate": {"parse": parse_lajumate, "label": "Lajumate (classified ads)"},
    "vinted": {"parse": parse_vinted, "label": "Vinted"},
    "ebay": {"parse": parse_ebay, "label": "eBay (listings)"},
    "feed": {"parse": parse_generic, "label": "Product list (CSV / XML)"},
    "generic": {"parse": parse_generic, "label": "Generic (automatic detection)"},
}

BUILTIN_STORES = [
    {"id": "emag", "name": "eMAG", "platform": "emag", "color": "#005EB8",
     "search_url": "https://www.emag.ro/search/{q}", "homepage": "https://www.emag.ro"},
    {"id": "altex", "name": "Altex", "platform": "altex", "color": "#E4002B",
     "search_url": "https://altex.ro/cauta/?q={q+}", "homepage": "https://altex.ro"},
    {"id": "mediagalaxy", "name": "Media Galaxy", "platform": "fenrir", "color": "#6A1B9A",
     "search_url": "https://fenrir.mediagalaxy.ro/v2/catalog/search/{q}?size=48",
     "homepage": "https://mediagalaxy.ro"},
    {"id": "flanco", "name": "Flanco", "platform": "magento", "color": "#00A0E3",
     "search_url": "https://www.flanco.ro/catalogsearch/result/?q={q+}", "homepage": "https://www.flanco.ro"},
    {"id": "cel", "name": "CEL.ro", "platform": "cel", "color": "#E30613",
     "search_url": "https://www.cel.ro/cauta/{q+}/", "homepage": "https://www.cel.ro"},
    {"id": "pcgarage", "name": "PC Garage", "platform": "pcgarage", "color": "#F26722",
     "search_url": "https://www.pcgarage.ro/cauta/{q}/", "homepage": "https://www.pcgarage.ro"},
    {"id": "evomag", "name": "evoMAG", "platform": "evomag", "color": "#0A7CC1",
     "search_url": "https://www.evomag.ro/?sn.q={q+}", "homepage": "https://www.evomag.ro"},
    {"id": "vexio", "name": "Vexio", "platform": "generic", "color": "#1E88E5",
     "search_url": "https://www.vexio.ro/search?q={q+}", "homepage": "https://www.vexio.ro"},
    {"id": "istyle", "name": "iStyle", "platform": "shopify", "color": "#333333", "verified": True,
     "search_url": "https://istyle.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10",
     "homepage": "https://istyle.ro"},
    {"id": "itgalaxy", "name": "ITGalaxy", "platform": "itgalaxy", "color": "#0D47A1", "verified": True,
     "search_url": "https://www.itgalaxy.ro/cauta/?q={q+}", "homepage": "https://www.itgalaxy.ro"},
    {"id": "f64", "name": "F64", "platform": "vtex", "color": "#C62828", "verified": True,
     "search_url": "https://www.f64.ro/api/catalog_system/pub/products/search/?ft={q}&_from=0&_to=49",
     "homepage": "https://www.f64.ro"},
    {"id": "photosetup", "name": "PhotoSetup", "platform": "shopify", "color": "#212121", "verified": True,
     "search_url": "https://www.photosetup.ro/search/suggest.json?q={q}&resources%5Btype%5D=product"
                   "&resources%5Blimit%5D=10", "homepage": "https://www.photosetup.ro"},
    {"id": "techstar", "name": "Techstar", "platform": "merchantpro", "color": "#00897B", "verified": True, "enabled": False,
     "notes": "Mostly car keys and car electronics",
     "search_url": "https://www.techstar.ro/catalog?q={q+}", "homepage": "https://www.techstar.ro"},
    {"id": "auchan", "name": "Auchan", "platform": "vtex", "color": "#E30613", "verified": True,
     "search_url": "https://www.auchan.ro/api/catalog_system/pub/products/search/?ft={q}&_from=0&_to=49",
     "homepage": "https://www.auchan.ro"},
    {"id": "dedeman", "name": "Dedeman", "platform": "magento", "color": "#F7941D", "verified": True,
     "search_url": "https://www.dedeman.ro/catalogsearch/result/?q={q+}", "homepage": "https://www.dedeman.ro"},
    {"id": "compari", "name": "compari.ro", "platform": "generic", "color": "#43A047", "comparator": True,
     "search_url": "https://www.compari.ro/CategorySearch.php?st={q+}", "homepage": "https://www.compari.ro"},
    {"id": "shopmania", "name": "ShopMania", "platform": "shopmania", "color": "#F4511E", "verified": True,
     "comparator": True, "search_url": "https://www.shopmania.ro/shopping?q={q+}",
     "homepage": "https://www.shopmania.ro"},
    # shops that sell only certain things ("sells", see topics.py): not asked for anything else
    {"id": "catmobile", "name": "CatMobile", "platform": "generic", "color": "#F57C00", "verified": True, "sells": "phone-parts",
     "search_url": "https://catmobile.ro/cautare?q={q+}", "homepage": "https://catmobile.ro"},
    {"id": "optimusdigital", "name": "Optimus Digital", "platform": "prestashop", "color": "#1565C0", "verified": True, "sells": "modules",
     "search_url": "https://www.optimusdigital.ro/ro/cautare?controller=search&orderby=position&orderway=desc&search_query={q+}",
     "homepage": "https://www.optimusdigital.ro"},
    {"id": "jocurinoi", "name": "JocuriNoi", "platform": "jocurinoi", "color": "#C62828", "verified": True, "sells": "games,tv-audio",
     "search_url": "https://www.jocurinoi.ro/toate-jocurile?search={q+}", "homepage": "https://www.jocurinoi.ro"},
    {"id": "kitchenshop", "name": "KitchenShop", "platform": "generic", "color": "#6D4C41", "verified": True, "sells": "kitchen",
     "search_url": "https://www.kitchenshop.ro/filterSearch?q={q+}", "homepage": "https://www.kitchenshop.ro"},
    {"id": "maxipet", "name": "Maxi-Pet", "platform": "shopify", "color": "#F57C00", "verified": True, "sells": "pets",
     "search_url": "https://maxi-pet.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://maxi-pet.ro"},
    {"id": "parfimo", "name": "Parfimo", "platform": "generic", "color": "#AD1457", "verified": True, "sells": "beauty",
     "search_url": "https://www.parfimo.ro/cautare/?search={q+}", "homepage": "https://www.parfimo.ro"},
    {"id": "makeup", "name": "MakeUp", "platform": "makeup", "color": "#212121", "verified": True, "sells": "beauty",
     "search_url": "https://makeup.ro/search?q={q+}", "homepage": "https://makeup.ro"},
    {"id": "ropharma", "name": "Ropharma", "platform": "merchantpro", "color": "#00796B", "verified": True, "sells": "health",
     "search_url": "https://www.ropharma.ro/catalog?q={q+}", "homepage": "https://www.ropharma.ro"},
    {"id": "bikexcs", "name": "BikeXCS", "platform": "merchantpro", "color": "#D50000", "verified": True, "sells": "bikes",
     "search_url": "https://www.bikexcs.ro/catalog?q={q+}", "homepage": "https://www.bikexcs.ro"},
    {"id": "pescarexpert", "name": "Pescar Expert", "platform": "merchantpro", "color": "#1B5E20", "verified": True, "sells": "fishing",
     "search_url": "https://www.pescar-expert.ro/catalog?q={q+}", "homepage": "https://www.pescar-expert.ro"},
    {"id": "claumar", "name": "Claumar Pescar", "platform": "shopify", "color": "#01579B", "verified": True, "sells": "fishing",
     "search_url": "https://claumarpescar.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://claumarpescar.ro"},
    {"id": "planteea", "name": "Planteea", "platform": "generic", "color": "#558B2F", "verified": True, "sells": "health",
     "search_url": "https://www.planteea.ro/produse/?q={q+}", "homepage": "https://www.planteea.ro"},
    {"id": "napofarm", "name": "Napofarm", "platform": "merchantpro", "color": "#00897B", "verified": True, "sells": "health",
     "search_url": "https://www.farmaciilenapofarm.ro/catalog?q={q+}", "homepage": "https://www.farmaciilenapofarm.ro"},
    {"id": "winemag", "name": "WineMag", "platform": "merchantpro", "color": "#880E4F", "verified": True, "sells": "drinks",
     "search_url": "https://www.winemag.ro/catalog?q={q+}", "homepage": "https://www.winemag.ro"},
    {"id": "finestore", "name": "FineStore", "platform": "generic", "color": "#4E342E", "verified": True, "sells": "drinks",
     "search_url": "https://www.finestore.ro/search?q={q+}", "homepage": "https://www.finestore.ro"},
    {"id": "depurtat", "name": "Depurtat", "platform": "merchantpro", "color": "#C2185B", "verified": True, "sells": "shoes",
     "search_url": "https://www.depurtat.ro/catalog?q={q+}", "homepage": "https://www.depurtat.ro"},
    {"id": "trendshoes", "name": "TrendShoes", "platform": "woocommerce", "color": "#5D4037", "verified": True, "sells": "shoes",
     "search_url": "https://trendshoes.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "homepage": "https://trendshoes.ro"},
    {"id": "lustreled", "name": "LustreLED", "platform": "shopify", "color": "#FBC02D", "verified": True, "sells": "lighting",
     "search_url": "https://lustreled.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://lustreled.ro"},
    {"id": "sculeonline", "name": "SculeOnline", "platform": "shopify", "color": "#E65100", "verified": True, "sells": "tools",
     "search_url": "https://sculeonline.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://sculeonline.ro"},
    {"id": "miculfermier", "name": "Micul Fermier", "platform": "merchantpro", "color": "#2E7D32", "verified": True, "sells": "tools",
     "search_url": "https://www.micul-fermier.ro/catalog?q={q+}", "homepage": "https://www.micul-fermier.ro"},
    {"id": "proline", "name": "Proline", "platform": "generic", "color": "#1565C0", "verified": True, "sells": "computers,phones",
     "search_url": "https://proline.ro/caut?TextDeCautat={q+}", "homepage": "https://proline.ro"},
    {"id": "mobexpert", "name": "Mobexpert", "platform": "shopify", "color": "#B71C1C", "verified": True, "sells": "furniture",
     "search_url": "https://mobexpert.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://mobexpert.ro"},
    {"id": "emobili", "name": "eMobili", "platform": "merchantpro", "color": "#6A1B9A", "verified": True, "sells": "furniture",
     "search_url": "https://www.emobili.ro/catalog?q={q+}", "homepage": "https://www.emobili.ro"},
    {"id": "mobika", "name": "Mobika", "platform": "woocommerce", "color": "#A1887F", "verified": True, "sells": "furniture",
     "search_url": "https://www.mobika.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "homepage": "https://www.mobika.ro"},
    {"id": "somnart", "name": "SomnArt", "platform": "woocommerce", "color": "#3949AB", "verified": True, "sells": "furniture",
     "search_url": "https://somnart.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "homepage": "https://somnart.ro"},
    {"id": "miniprix", "name": "Miniprix", "platform": "vtex", "color": "#D50000", "verified": True, "sells": "fashion",
     "search_url": "https://www.miniprix.ro/api/catalog_system/pub/products/search/?ft={q}&_from=0&_to=49", "homepage": "https://www.miniprix.ro"},
    {"id": "kalapod", "name": "Kalapod", "platform": "merchantpro", "color": "#00838F", "verified": True, "sells": "fashion",
     "search_url": "https://www.kalapod.net/catalog?q={q+}", "homepage": "https://www.kalapod.net"},
    {"id": "mopiel", "name": "Mopiel", "platform": "woocommerce", "color": "#4E342E", "verified": True, "sells": "shoes",
     "search_url": "https://incaltaminte-mopiel.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "homepage": "https://incaltaminte-mopiel.ro"},
    {"id": "dasha", "name": "Dasha", "platform": "generic", "color": "#AD1457", "verified": True, "sells": "shoes",
     "search_url": "https://www.dasha.ro/index.php5?module=Frontend&action=search&search_value={q+}", "homepage": "https://www.dasha.ro"},
    {"id": "ceas-shop", "name": "Ceas-Shop", "platform": "merchantpro", "color": "#37474F", "verified": True, "sells": "watches",
     "search_url": "https://www.ceas-shop.ro/catalog?q={q+}", "homepage": "https://www.ceas-shop.ro"},
    {"id": "topwatch", "name": "TopWatch", "platform": "shopify", "color": "#B8860B", "verified": True, "sells": "watches",
     "search_url": "https://www.topwatch.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://www.topwatch.ro"},
    {"id": "nutriland", "name": "Nutriland", "platform": "shopify", "color": "#43A047", "verified": True, "sells": "supplements",
     "search_url": "https://www.nutriland.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://www.nutriland.ro"},
    {"id": "myprotein", "name": "Myprotein", "platform": "generic", "color": "#00B2CC", "verified": True, "sells": "supplements",
     "search_url": "https://www.myprotein.ro/search/?q={q+}", "homepage": "https://www.myprotein.ro"},
    {"id": "biotechusa", "name": "BioTechUSA", "platform": "shopify", "color": "#C62828", "verified": True, "sells": "supplements",
     "search_url": "https://shop.biotechusa.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://shop.biotechusa.ro"},
    {"id": "redis", "name": "Redis Nutrition", "platform": "shopify", "color": "#EF6C00", "verified": True, "sells": "supplements",
     "search_url": "https://redis.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10", "homepage": "https://redis.ro"},
    {"id": "luxurygifts", "name": "LuxuryGifts", "platform": "generic", "color": "#6A1B9A", "verified": True, "sells": "jewelry",
     "search_url": "https://www.luxurygifts.ro/search?controller=search&orderby=position&orderway=desc&search_query={q+}", "homepage": "https://www.luxurygifts.ro"},
    {"id": "perdele-draperii", "name": "Perdele-Draperii", "platform": "woocommerce", "color": "#8D6E63", "verified": True, "sells": "curtains",
     "search_url": "https://perdele-draperii.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "homepage": "https://perdele-draperii.ro"},
    {"id": "bikermag", "name": "Bikermag", "platform": "merchantpro", "color": "#D32F2F", "verified": True, "sells": "moto",
     "search_url": "https://www.bikermag.ro/catalog?q={q+}", "homepage": "https://www.bikermag.ro"},
    {"id": "silverzone", "name": "SilverZone", "platform": "generic", "color": "#78909C", "verified": True, "sells": "jewelry",
     "search_url": "https://www.silverzone.ro/search?q={q+}", "homepage": "https://www.silverzone.ro"},
    {"id": "stoyk", "name": "Stoyk Anvelope", "platform": "opencart", "color": "#455A64", "verified": True, "sells": "tyres",
     "search_url": "https://www.stoykanvelope.ro/index.php?route=product/search&search={q+}", "homepage": "https://www.stoykanvelope.ro"},
    {"id": "pufo", "name": "Pufo", "platform": "merchantpro", "color": "#F06292", "verified": True, "sells": "home,kitchen",
     "search_url": "https://www.pufo.ro/catalog?q={q+}", "homepage": "https://www.pufo.ro"},
    # second hand: searched only when the "Second hand" switch is on
    {"id": "olx", "name": "OLX", "platform": "olx", "color": "#002F34", "kind": "sh", "verified": True,
     "search_url": "https://www.olx.ro/oferte/q-{q-}/", "homepage": "https://www.olx.ro"},
    {"id": "publi24", "name": "Publi24", "platform": "publi24", "color": "#E2001A", "kind": "sh", "verified": True,
     "search_url": "https://www.publi24.ro/anunturi/?q={q+}", "homepage": "https://www.publi24.ro"},
    {"id": "lajumate", "name": "Lajumate", "platform": "lajumate", "color": "#FF6F00", "kind": "sh",
     "verified": True, "search_url": "https://lajumate.ro/cauta_{q+}.html", "homepage": "https://lajumate.ro"},
    {"id": "vinted", "name": "Vinted", "platform": "vinted", "color": "#007782", "kind": "sh", "verified": True,
     "search_url": "https://www.vinted.ro/catalog?search_text={q+}", "homepage": "https://www.vinted.ro"},
    {"id": "ebay", "name": "eBay", "platform": "ebay", "color": "#E53238", "kind": "sh",
     "search_url": "https://www.ebay.com/sch/i.html?_nkw={q+}&_ipg=60", "homepage": "https://www.ebay.com"},
    {"id": "interlink", "name": "Interlink", "platform": "opencart", "color": "#0277BD", "kind": "sh", "verified": True, "sells": "computers",
     "notes": "Shop with second-hand and refurbished computers, with warranty",
     "search_url": "https://www.interlink.ro/index.php?route=product/search&search={q+}", "homepage": "https://www.interlink.ro"},
    {"id": "printrecarti", "name": "Printre Cărți", "platform": "generic", "color": "#795548", "kind": "sh", "verified": True, "sells": "books",
     "search_url": "https://www.printrecarti.ro/?cauta={q+}", "homepage": "https://www.printrecarti.ro"},
    {"id": "anticariatunu", "name": "Anticariat Unu", "platform": "generic", "color": "#6D4C41", "kind": "sh", "verified": True, "sells": "books",
     "search_url": "https://anticariat-unu.ro/cautare?keyword={q+}", "homepage": "https://anticariat-unu.ro"},
    {"id": "okazii", "name": "Okazii", "platform": "generic", "color": "#F7931E", "kind": "sh",
     "search_url": "https://www.okazii.ro/cautare/{q+}.html", "homepage": "https://www.okazii.ro"},
]


# Romanian retailers worth trying. They are NOT enabled by default: many sit behind anti-bot protection that
# depends on where the server runs. The admin "Suggested stores" button tests each one from the user's own
# server and adds only the ones that really return products. "url" is a search address with {q+} when we know
# it, otherwise the home page (the app then finds the search form by itself).
# With "platform" the address is already known to work; the others are looked for on the site.
SUGGESTED_STORES = [
    {"id": "ipon", "name": "iPon", "url": "https://ipon.ro/search?q={q+}", "platform": "generic", "color": "#F9A825"},
    {"id": "senetic", "name": "Senetic", "url": "https://www.senetic.ro/search?q={q+}", "platform": "generic", "color": "#00838F", "sells": "computers,phones,tv-audio"},
    {"id": "laptopdirect", "name": "Laptop-Direct", "url": "https://laptop-direct.ro/catalogsearch/result/?q={q+}", "platform": "magento",
     "color": "#2E7D32", "sells": "computers"},
    {"id": "mobiup", "name": "MobiUp", "url": "https://www.mobiup.ro/catalogsearch/result/?q={q+}", "platform": "magento", "color": "#7B1FA2",
     "sells": "phone-parts"},
    {"id": "xgadget", "name": "xGadget", "url": "https://xgadget.ro/cauta?q={q+}", "platform": "generic", "color": "#FF6F00", "try": ["xiaomi"]},
    {"id": "sculeshop", "name": "SculeShop", "url": "https://sculeshop.ro/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10",
     "platform": "shopify", "color": "#EF6C00", "sells": "tools", "try": ["polizor"]},
    {"id": "scule365", "name": "Scule365", "url": "https://www.scule365.ro/cautare?q={q+}", "platform": "generic", "color": "#5D4037",
     "sells": "tools", "try": ["polizor"]},
    {"id": "evostore", "name": "Evostore", "url": "https://www.evostore.ro/cautare?q={q+}", "platform": "generic", "color": "#37474F",
     "sells": "tools", "try": ["bosch"]},
    {"id": "ardushop", "name": "ArduShop", "url": "https://ardushop.ro/ro/cautare?controller=search&s={q+}", "platform": "prestashop",
     "color": "#00979D", "sells": "modules", "try": ["arduino"]},
    {"id": "sigmanortec", "name": "Sigmanortec", "url": "https://sigmanortec.ro/cautare?controller=search&s={q+}", "platform": "prestashop",
     "color": "#455A64", "sells": "modules", "try": ["arduino"]},
    {"id": "noriel", "name": "Noriel", "url": "https://noriel.ro/catalogsearch/result/?q={q+}", "platform": "magento", "color": "#D81B60",
     "sells": "toys,games,baby", "try": ["lego"]},
    {"id": "petmart", "name": "PetMart", "url": "https://www.petmart.ro/catalogsearch/result?q={q+}", "platform": "magento", "color": "#558B2F",
     "sells": "pets", "try": ["royal canin"]},
    {"id": "bricomix", "name": "Bricomix", "url": "https://bricomix.ro/wp-json/wc/store/v1/products?search={q}&per_page=50", "platform": "woocommerce", "color": "#EF6C00",
     "sells": "appliances,tools,kitchen", "try": ["masina de spalat"]},
    {"id": "timeshop", "name": "TimeShop", "url": "https://timeshop.ro/index.php?option=com_virtuemart&view=category&tsview=category&id=0&q={q+}", "platform": "generic",
     "color": "#283593", "sells": "watches", "try": ["casio"]},
    {"id": "mormota", "name": "Mormota Land", "url": "https://www.mormota.ro/produse?c={q+}", "platform": "generic", "color": "#33691E", "sells": "sport", "try": ["cort"]},
    {"id": "bonami", "name": "Bonami", "url": "https://www.bonami.ro/cautati?q={q+}", "platform": "generic", "color": "#00695C", "sells": "home", "try": ["scaun"]},
    {"id": "homelux", "name": "HomeLux", "url": "https://www.homelux.ro/catalogsearch/result/?q={q+}", "platform": "magento", "color": "#8D6E63", "sells": "furniture", "try": ["canapea"]},
    {"id": "dyfashion", "name": "DyFashion", "url": "https://www.dyfashion.ro/index.php5?module=Frontend&action=search&search_value={q+}", "platform": "generic", "color": "#C62828",
     "sells": "fashion", "try": ["rochie"]},
    {"id": "elefant", "name": "Elefant", "url": "https://www.elefant.ro/search?SearchTerm={q+}", "color": "#E4002B"},
    {"id": "carrefour", "name": "Carrefour", "url": "https://carrefour.ro/catalogsearch/result/?q={q+}", "color": "#004E9F"},
    {"id": "kaufland", "name": "Kaufland", "url": "https://www.kaufland.ro/s/?search_value={q+}", "color": "#E10915"},
    {"id": "leroymerlin", "name": "Leroy Merlin", "url": "https://www.leroymerlin.ro", "color": "#78BE20"},
    {"id": "mathaus", "name": "Mathaus", "url": "https://mathaus.ro", "color": "#E30613"},
    {"id": "decathlon", "name": "Decathlon", "url": "https://www.decathlon.ro", "color": "#0082C3"},
    {"id": "carturesti", "name": "Cărturești", "url": "https://carturesti.ro", "color": "#1A1A1A"},
    {"id": "libris", "name": "Libris", "url": "https://www.libris.ro/search?iv.q={q+}", "platform": "generic", "color": "#C8102E", "sells": "books,toys",
     "try": ["harry potter"]},
    {"id": "quickmobile", "name": "Quickmobile", "url": "https://www.quickmobile.ro", "color": "#FF6600"},
    {"id": "notebook", "name": "Notebook.ro", "url": "https://www.notebook.ro", "color": "#1976D2"},
    {"id": "avstore", "name": "AVStore", "url": "https://www.avstore.ro", "color": "#263238"},
    {"id": "gsmnet", "name": "GSMnet", "url": "https://www.gsmnet.ro", "color": "#E65100"},
    {"id": "hornbach", "name": "Hornbach", "url": "https://www.hornbach.ro", "color": "#F36F21"},
    {"id": "bricodepot", "name": "Brico Depot", "url": "https://www.bricodepot.ro", "color": "#E4002B"},
    {"id": "metro", "name": "Metro", "url": "https://www.metro.ro", "color": "#003C8A"},
    {"id": "jysk", "name": "JYSK", "url": "https://jysk.ro", "color": "#0A3D91"},
]


# Sites whose search address is fixed, whatever was saved in the database (e.g. altex.ro/cauta/?q=SAMSUNG).
FIXED_TEMPLATES = {"altex.ro": "https://altex.ro/cauta/?q={q+}"}


def host_of(url: str) -> str:
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def page_for_people(template: str, q: str, homepage: str | None = None) -> str | None:
    """The search page of a store, to open in the browser of the person: some addresses above answer with data, not with a page."""
    host = host_of(template)
    if template.startswith("feed://"):
        return homepage if re.match(r"https?://", homepage or "") else None
    if host == "fenrir.mediagalaxy.ro":
        return build_url("https://mediagalaxy.ro/cauta/?q={q+}", q)
    base = template.split("/search/suggest.json")[0].split("/api/catalog_system")[0]
    if "/search/suggest.json" in template:
        return build_url(base + "/search?type=product&q={q+}", q)
    if "/api/catalog_system" in template:
        return build_url(base + "/{q}?map=ft&_q={q}", q)
    if "/wp-json/wc/" in template:
        return build_url(template.split("/wp-json/")[0] + "/?s={q+}&post_type=product", q)
    url = build_url(template, q)
    return url if re.match(r"https?://", url) else None


# Publi24 also looks in the text of the ads, newest first: "frigider" gives 24 flats that have one. Its own categories do not.
_PUBLI24_SECTION = (("appliances", "electronice"), ("toys", "mama-si-copilul"), ("baby", "mama-si-copilul"), ("bikes", "timp-liber-sport"), ("fishing", "timp-liber-sport"),
                    ("furniture", "casa-si-gradina"), ("home", "casa-si-gradina"), ("kitchen", "casa-si-gradina"), ("lighting", "casa-si-gradina"))


def _section(template: str, q: str) -> str:
    if "publi24.ro/anunturi/?q=" not in template:
        return template
    found = topics.about(q)
    part = next((path for topic, path in _PUBLI24_SECTION if topic in found), None)
    return template.replace("/anunturi/?", f"/anunturi/{part}/?") if part else template


def build_url(template: str, q: str) -> str:
    template = _section(FIXED_TEMPLATES.get(host_of(template), template), q)
    if "/api/catalog_system/" in template or "ft=" in template:  # VTEX answers "400" to these signs ("ds224+")
        q = " ".join(re.sub(r"[+&#%/\\;:<>\"]+", " ", q).split()) or q
    dashed = "-".join(re.sub(r"[^\w]+", " ", q.lower()).split())  # olx: /oferte/q-iphone-13/
    return template.replace("{q+}", quote_plus(q)).replace("{q-}", quote(dashed)).replace("{q}", quote(q))


def _is_web_link(url) -> bool:
    """Only http(s) links reach the page: a listing could carry "javascript:..." as its address."""
    return isinstance(url, str) and url.lower().startswith(("https://", "http://"))


def is_json(platform: str) -> bool:
    return PLATFORMS.get(platform, {}).get("json", False)


def parse_store(platform: str, body: str, url: str) -> list[dict]:
    """The platform parser, and if it finds nothing in an HTML page, the generic parser."""
    cfg = PLATFORMS.get(platform) or PLATFORMS["generic"]
    items = cfg["parse"](body, url)
    if not items and not cfg.get("json") and cfg["parse"] is not parse_generic:
        items = parse_generic(body, url)
    out, seen = [], set()
    for i in items:
        if not (i.get("title") and i.get("price") and _is_web_link(i.get("url"))) or (i["url"], i["title"], i["price"]) in seen:
            continue  # incomplete, or the same card found twice (a box inside a box)
        seen.add((i["url"], i["title"], i["price"]))
        if i.get("image") and not _is_web_link(i["image"]):
            i["image"] = None
        i["title"] = said_once(unescape(str(i["title"])))  # some stores escape twice: "Hran&#x103;"
        out.append(i)
    return out
