"""Limits written in the search: "iphone 15 sub 2000 lei -pro"."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app as appmod  # noqa: E402
import db  # noqa: E402
from limits import split_limits, with_limits  # noqa: E402


@pytest.mark.parametrize("typed, product, limits", [
    ("iphone 15 sub 2000 lei -pro", "iphone 15", {"max": 2000, "without": ["pro"]}),
    ("iphone 15 sub 2.500", "iphone 15", {"max": 2500}),
    ("laptop gaming intre 3000 si 5000 lei", "laptop gaming", {"min": 3000, "max": 5000}),
    ("laptop 3000-5000 lei", "laptop", {"min": 3000, "max": 5000}),
    ("canon r50 peste 1000", "canon r50", {"min": 1000}),
    ("canon r50 peste 1000 sub 3000", "canon r50", {"min": 1000, "max": 3000}),
    ("ps5 până la 1 999,99 lei", "ps5", {"max": 1999}),
    ("iphone 15 pro max 256gb max 4000 lei", "iphone 15 pro max 256gb", {"max": 4000}),
    ("s24 -ultra -husa -Husă", "s24", {"without": ["ultra", "husa"]}),
    # not limits
    ("iphone 15 pro max 256", "iphone 15 pro max 256", {}),
    ("aer conditionat sub 9000 btu", "aer conditionat sub 9000 btu", {}),
    ("baterie peste 20000 mah", "baterie peste 20000 mah", {}),
    ("sony wh-1000xm5", "sony wh-1000xm5", {}),
    ("canon rf 18-150mm", "canon rf 18-150mm", {}),
    ("cablu usb -c", "cablu usb -c", {}),
    ("sub 2000 lei", "sub 2000 lei", {}),
])
def test_split(typed, product, limits):
    assert split_limits(typed) == (product, limits)
    assert split_limits(with_limits(product, limits)) == (product, limits)


def _item(title, price, n):
    return {"title": title, "url": f"https://a.ro/{n}", "price": price, "store": "A", "store_id": "a", "color": "#000", "image": None,
            "stock": None, "old_price": None}


def test_limits_apply_before_the_per_store_limit():
    items = [_item(f"Canon EOS R50 kit {n}", p, n) for n, p in enumerate((2900, 3000, 3100, 3200, 3300, 3400))] + [_item("Canon EOS R50 body", 3150, 9)]
    opts = {"accessories": False, "refurb": False, "in_stock": False, "per_store": 2, "limit": 30, "limits": {"min": 3050, "max": 3350, "without": ["body"]}}
    d = appmod.aggregate("canon eos r50", {"a": {"items": items}}, opts, db.DEFAULT_SETTINGS, {})
    assert [o["price"] for o in d["offers"]] == [3100, 3200]
    assert d["summary"]["min"] == 3100
    assert d["hidden"]["counts"] == {"outside your price range": 3, "excluded word": 1, "over per-store limit": 1}
