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
    "OPPO Enco Buds 3 Pro, Bluetooth 5.4, ANC",      # the "5" of Bluetooth 5.4
    "Casti OPPO Enco Buds2 Pro, 5 ore autonomie",    # the "5" of "5 ore" (5 hours)
    "OPPO Enco Buds 2 Pro, Negru",
    "OPPO Enco Buds 5, Negru",                       # missing Pro
    "Husa pentru OPPO Enco Buds 5 Pro",              # accessory
    "OPPO Enco Buds 5 Pro+",                         # Pro+ is another model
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


def test_missing_group_explains_variant_and_missing_part():
    from matching import missing_group
    assert missing_group("iPhone 15 Pro 512GB", "iphone 15") == 'is "iphone 15 pro", not "iphone 15"'
    assert missing_group("iPhone 15 256GB Negru", "iphone 15 128gb") == 'missing "128gb"'
    assert missing_group("iPhone 15 128GB Negru", "iphone 15 128gb") is None


def test_generation_phrases_match_plain_number():
    from matching import reject_reason
    for title in ["Apple AirPods Pro (2nd generation) USB-C", "Apple AirPods Pro Gen 2",
                  "Casti AirPods Pro generatia a 2-a", "Casti Apple AirPods Pro 2"]:
        assert reject_reason(title, "airpods pro 2", False) is None, title
    assert reject_reason("Apple AirPods Pro 3", "airpods pro 2", False) == "other model"
    assert reject_reason("Apple iPad 10th gen 64GB", "ipad 10", False) is None


def test_screen_sizes_and_slash_capacity():
    from matching import reject_reason, relaxed_query
    assert reject_reason('Televizor LG 55" OLED', "lg 55 inch", False) is None
    assert reject_reason('Televizor LG 65" OLED', "lg 55 inch", False) == "other model"
    assert reject_reason("Televizor LED Samsung, 139 cm, 4K", "tv samsung 55 inch", False) is None
    assert reject_reason('Laptop ASUS 14" i5', "laptop asus 15.6 inch", False) == "other model"
    assert reject_reason('Laptop ASUS 15.6" i5', "laptop asus 15.6 inch", False) is None
    assert reject_reason("Xiaomi Redmi Note 13 8/256GB", "redmi note 13 8gb 256gb", False) is None
    assert reject_reason("Televizor Samsung 55 inch", "samsung 55", False) is None
    assert reject_reason("Notebook Lenovo IdeaPad", "laptop lenovo ideapad", False) is None
    assert relaxed_query("tv samsung 55 inch negru") == "tv samsung 55"


def test_trailing_case_is_accessory_but_charging_case_is_not():
    from matching import is_accessory
    assert is_accessory("Native Union Airpods Pro 3 Case - Black", "airpods pro")
    assert is_accessory("Samsung Galaxy S24 Clear Case", "samsung galaxy s24")
    assert not is_accessory("Apple AirPods Pro 2 with MagSafe Charging Case (USB-C)", "airpods pro 2")
    assert not is_accessory("Casti Apple AirPods 4 cu carcasa de incarcare", "airpods 4")
    assert not is_accessory("Samsung Galaxy S24 256GB + Husa cadou", "samsung galaxy s24")


def test_suggestions_need_the_important_words():
    from matching import rank_suggestions
    out = rank_suggestions("airpods pro", ["Apple airpods pro", "oppo enco air5 pro", "Cellular Line Pro Urban"])
    assert out == ["Apple airpods pro"]
    assert rank_suggestions("samsng galaxy s24", ["Samsung Galaxy S24"]) == ["Samsung Galaxy S24"]


def test_playstation_aliases_and_games():
    from matching import reject_reason
    assert reject_reason("Consola Sony PlayStation 5 Slim Digital", "ps5", False) is None
    assert reject_reason("Consola Sony PS5 Slim", "playstation 5", False) is None
    assert reject_reason("Consola Sony PlayStation 5 Pro", "ps5", False) == "other model"
    assert reject_reason("Joc EA FC 25 PS5", "ps5", False) == "accessory"
    assert reject_reason("Joc EA FC 25 PS5", "joc fc 25 ps5", False) is None


def test_n_in_1_is_not_a_screen_size():
    from matching import norm
    assert norm("Hub USB-C 7 in 1") == "hub usb c 7 in 1"
    assert norm('TV 55" LG') == "tv 55inch lg"


def test_typo_correction():
    from matching import correct_query
    vocab = {"enco": 5, "buds": 9, "note": 4}
    assert correct_query("samsng galaxi s24", vocab) == "samsung galaxy s24"
    assert correct_query("oppo enko buds 5 pro", vocab) == "oppo enco buds 5 pro"
    assert correct_query("redmi nota 13", vocab) == "redmi note 13"
    assert correct_query("canon eos r50", vocab) == "canon eos r50"      # nothing to correct
    assert correct_query("husa iphone 15", vocab) == "husa iphone 15"    # unknown words with no close neighbour stay


def test_brand_may_be_missing_from_title():
    from matching import reject_reason
    assert reject_reason("iPhone 16 128GB Negru", "apple iphone 16", False) is None
    assert reject_reason("Galaxy S24 128GB", "samsung galaxy s24", False) is None
    assert reject_reason("Xiaomi Galaxy S24 clone", "samsung galaxy s24", False) == "other model"
    assert reject_reason("iPhone 15 128GB", "apple iphone 16", False) == "other model"


def test_category_words_are_optional_with_a_model():
    from matching import fallback_queries, reject_reason
    assert reject_reason("Samsung Galaxy S24 256GB", "telefon samsung galaxy s24", False) is None
    assert reject_reason("Sony WH-1000XM5 negru", "casti sony wh-1000xm5", False) is None
    assert reject_reason("Samsung Galaxy S24", "casti samsung", False) == "other model"   # no model: stays strict
    assert fallback_queries("telefon samsung galaxy s24") == ["samsung galaxy s24", "galaxy s24"]
    assert fallback_queries("casti sony wh-1000xm5") == ["sony wh-1000xm5", "wh-1000xm5"]


def test_did_you_mean_offers_close_models():
    from matching import did_you_mean
    assert "OPPO Enco Air5 Pro" in did_you_mean("oppo enco buds 5 pro", ["OPPO Enco Air5 Pro"])


def test_did_you_mean_keeps_the_brand():
    from matching import did_you_mean
    out = did_you_mean("oppo enco buds 5 pro", ["OPPO Enco Air5 Pro", 'iPad Pro 11" M5'])
    assert out == ["OPPO Enco Air5 Pro"]
