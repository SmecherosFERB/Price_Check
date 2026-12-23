"""eBay as a second-hand site: both listing layouts, currency conversion and registration."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from stores import BUILTIN_STORES, FX_RON, PLATFORMS, build_url, parse_ebay, parse_store

CLASSIC = """<ul>
<li class="s-item"><div class="s-item__title"><span role="heading">Shop on eBay</span></div>
  <a class="s-item__link" href="https://ebay.com/itm/123456"></a><span class="s-item__price">$20.00</span></li>
<li class="s-item"><a class="s-item__link" href="https://www.ebay.com/itm/111?hash=item1&amp;_trksid=x">
  <div class="s-item__title"><span class="LIGHT_HIGHLIGHT">New Listing</span><span role="heading">Apple iPhone 13 128GB Unlocked</span></div></a>
  <span class="SECONDARY_INFO">Pre-Owned</span><span class="s-item__price">$1,199.50</span>
  <span class="s-item__location s-item__itemLocation">from Germany</span>
  <img class="s-item__image-img" src="https://i.ebayimg.com/a.jpg"></li>
<li class="s-item"><a class="s-item__link" href="https://www.ebay.com/itm/222">
  <div class="s-item__title"><span role="heading">iPhone 13 case</span></div></a>
  <span class="s-item__price">€15,90</span></li>
</ul>"""

NEWER = """<ul><li class="s-card"><a class="s-card__link" href="https://www.ebay.com/itm/333?x=1">
  <div class="s-card__title"><span class="su-styled-text primary default">Apple iPhone 13 mini 256GB</span></div></a>
  <div class="s-card__subtitle"><span>Brand New</span></div>
  <span class="s-card__price">$450.00</span>
  <div class="s-card__attribute-row"><span class="su-styled-text">Located in United States</span></div>
  <img src="https://i.ebayimg.com/b.jpg"></li></ul>"""


def test_classic_layout():
    items = parse_ebay(CLASSIC, "https://www.ebay.com/sch/i.html")
    assert [i["title"] for i in items] == ["Apple iPhone 13 128GB Unlocked", "iPhone 13 case"]
    a = items[0]
    assert a["url"] == "https://www.ebay.com/itm/111"
    assert a["price"] == round(1199.5 * FX_RON["USD"], 2) and a["orig_price"] == "1199.5 USD"
    assert a["sh_state"] == "Used" and a["location"] == "Germany" and a["condition"] == "second-hand"
    assert items[1]["price"] == round(15.9 * FX_RON["EUR"], 2) and items[1]["orig_price"] == "15.9 EUR"


def test_newer_layout():
    (a,) = parse_ebay(NEWER, "https://www.ebay.com/sch/i.html")
    assert a["title"] == "Apple iPhone 13 mini 256GB" and a["url"] == "https://www.ebay.com/itm/333"
    assert a["sh_state"] == "New" and a["location"] == "United States" and a["price"] == round(450 * FX_RON["USD"], 2)


def test_blocked_page_gives_nothing():
    assert parse_ebay("<html><body>Access Denied</body></html>", "https://www.ebay.com/") == []
    assert parse_store("ebay", "<html></html>", "https://www.ebay.com/") == []


def test_registered_as_second_hand_site():
    s = next(x for x in BUILTIN_STORES if x["id"] == "ebay")
    assert s["kind"] == "sh" and s["platform"] in PLATFORMS
    assert build_url(s["search_url"], "iphone 13") == "https://www.ebay.com/sch/i.html?_nkw=iphone+13&_ipg=60"


def test_english_broken_ads_are_filtered():
    from app import sh_reject_reason
    assert sh_reject_reason("iPhone 13 for parts or not working") == "broken / for parts"
    assert sh_reject_reason("iPhone 13 128GB") is None
