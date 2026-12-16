import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import detect  # noqa: E402


def test_template_from_search_link():
    assert detect.template_from_search_url("https://www.itgalaxy.ro/cauta/?q=laptop") == "https://www.itgalaxy.ro/cauta/?q={q+}"
    assert detect.template_from_search_url("https://shop.ro/cautare/laptop-asus") == "https://shop.ro/cautare/{q}"
    assert detect.template_from_search_url("https://shop.ro/produse?categ=2&search=asus") == "https://shop.ro/produse?categ=2&search={q+}"
    assert detect.template_from_search_url("https://shop.ro/") is None


def test_platform_and_form():
    assert detect.detect_platform('<script src="https://cdn.shopify.com/x.js">') == "shopify"
    assert detect.detect_platform('<link href="/wp-content/plugins/woocommerce/a.css">') == "woocommerce"
    html = '<form action="/catalog" method="get"><input type="hidden" name="lang" value="ro"><input name="q"></form>'
    assert detect.template_from_form(html, "https://x.ro") == "https://x.ro/catalog?lang=ro&q={q+}"
