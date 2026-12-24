import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

import fetcher  # noqa: E402


def test_detects_cloudflare_from_header_and_page():
    assert fetcher.protection(403, {"cf-ray": "abc", "server": "cloudflare"}, "") == "Cloudflare"
    assert fetcher.protection(503, {}, "<title>Just a moment...</title>") == "Cloudflare"


def test_detects_other_protections():
    assert fetcher.protection(403, {"x-amzn-waf-action": "captcha"}, "") == "AWS WAF"
    assert fetcher.protection(403, {}, '<script src="https://ct.captcha-delivery.com/c.js">') == "DataDome"
    assert fetcher.protection(403, {"server": "AkamaiGHost"}, "Access Denied") == "Akamai"
    assert fetcher.protection(403, {}, "Request unsuccessful. Incapsula incident") == "Imperva"
    assert fetcher.protection(429, {}, "please solve the captcha") == "captcha"


def test_normal_pages_are_not_flagged():
    assert fetcher.protection(200, {"server": "cloudflare", "cf-ray": "x"}, "<html>produse</html>") is None
    assert fetcher.protection(403, {"server": "nginx"}, "Forbidden") is None


def test_error_text_names_the_protection():
    assert fetcher.explain(403, prot="Cloudflare") == "blocked by anti-bot (403, Cloudflare)"
    assert fetcher.explain(403) == "blocked by anti-bot (403)"
    assert "DataDome" in fetcher.diagnose(403, "captcha-delivery.com", {})
    assert "Cloudflare" in fetcher.diagnose(403, "", {"cf-ray": "1"})


def test_a_browser_check_in_romanian_is_a_block():
    from fetcher import check_page
    assert check_page(200, {}, "<html><head><title>Un moment, vă rog…</title></head><body>" + "x" * 12000)
    assert not check_page(200, {}, "<html><head><title>Rezultate pentru: moment</title></head><body>" + "x" * 12000)
