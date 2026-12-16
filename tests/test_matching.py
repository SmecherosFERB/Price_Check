import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from matching import matches  # noqa: E402

Q = "OPPO Enco Buds 5 Pro"


@pytest.mark.parametrize("title", [
    "OPPO Enco Buds 5 Pro, ANC",
    "Casti wireless OPPO Enco Buds 5 Pro, Bluetooth 5.4, Negru",
    "OPPO Enco Buds5 Pro, Alb",
])
def test_right_model_kept(title):
    assert matches(title, Q, False)


@pytest.mark.parametrize("title", [
    "OPPO Enco Buds 3 Pro, Bluetooth 5.4, ANC",      # "5" din Bluetooth 5.4
    "Casti OPPO Enco Buds2 Pro, 5 ore autonomie",    # "5" din 5 ore
    "OPPO Enco Buds 2 Pro, Negru",
    "OPPO Enco Buds 5, Negru",                       # lipseste Pro
    "Husa pentru OPPO Enco Buds 5 Pro",              # accesoriu
    "OPPO Enco Buds 5 Pro+",                         # Pro+ e alt model
])
def test_other_models_dropped(title):
    assert not matches(title, Q, False)


def test_variant_after_number_is_another_model():
    assert matches("Apple iPhone 15, 128GB, Black", "iphone 15", False)
    assert not matches("Apple iPhone 15 Pro, 128GB", "iphone 15", False)
    assert not matches("Apple iPhone 15 Pro Max, 256GB", "iphone 15 pro", False)
    assert matches("Apple iPhone 15 Pro Max, 256GB", "iphone 15 pro max", False)
    assert not matches("Apple iPhone 150", "iphone 15", False)


def test_number_written_together_or_apart():
    assert matches("OPPO Enco Air5 Pro, Alb", "OPPO Enco Air 5 Pro", False)
    assert matches("OPPO Enco Air 5 Pro, Alb", "OPPO Enco Air5 Pro", False)
    assert matches("Samsung Galaxy S24, Dual SIM, 128GB", "samsung galaxy s24 128gb", False)
    assert matches("Samsung Galaxy S24, Dual SIM, 128 GB", "samsung galaxy s24 128gb", False)
    assert not matches("Samsung Galaxy S24 FE, 128GB", "samsung galaxy s24", False)
    assert not matches("Xiaomi 14T, 256GB", "xiaomi 14", False)


def test_accessories_option():
    assert matches("Husa pentru OPPO Enco Buds 5 Pro", Q, True)


def test_relaxed_query_drops_colour_and_capacity():
    from matching import relaxed_query
    assert relaxed_query("samsung galaxy s24 256gb negru") == "samsung galaxy s24"
    assert relaxed_query("iphone 16 pro 256 alb") == "iphone 16 pro"
    assert relaxed_query("oppo enco buds 5 pro") is None
    assert relaxed_query("negru 256gb") is None
