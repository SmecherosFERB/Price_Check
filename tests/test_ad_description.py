"""The description drawer of second-hand ads: parsing the ad page, and the /api/ad endpoint."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from stores import parse_ad_description


def _olx(desc):
    state = json.dumps({"ad": {"ad": {"description": desc}}})
    return f"<html><head><meta name='description' content='800 lei: short'></head><script>window.__PRERENDERED_STATE__ = {json.dumps(state)};</script></html>"


def test_olx_state_description_keeps_line_breaks():
    d = parse_ad_description(_olx("Line one\nLine two\n\n\n\nLine three"))
    assert d == "Line one\nLine two\n\nLine three"


def test_lajumate_html_description_becomes_text_and_beats_cut_json_ld():
    data = {"props": {"pageProps": {"adData": {"description": "<ol><li>Sells well</li></ol><ul><li><strong>Battery:</strong> 85%</li></ul><p>Call me<br>after 5</p>"}}}}
    html = ('<script type="application/ld+json">{"@type":"Product","description":"Sells"}</script>'
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>')
    d = parse_ad_description(html)
    assert "Sells well" in d and "Battery: 85%" in d and "Call me\nafter 5" in d and "<" not in d


def test_falls_back_to_meta_and_to_empty():
    assert parse_ad_description('<meta property="og:description" content="Only the meta text">') == "Only the meta text"
    assert parse_ad_description("<html><body>nothing here</body></html>") == ""


def test_description_is_capped():
    d = parse_ad_description(_olx("x" * 20000))
    assert len(d) <= 6001 and d.endswith("…")


def _client(monkeypatch, tmp_path, page):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    import fetcher

    async def fake_read_page(url, settings, parser, timeout=None, allow=None):
        return (parser(page, url), None) if page is not None else (None, "blocked by anti-bot (403)")

    monkeypatch.setattr(fetcher, "read_page", fake_read_page)
    appmod.db.seed_stores(appmod.BUILTIN_STORES)
    return TestClient(appmod.app)


def test_api_ad_returns_the_description(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, _olx("Great phone, battery 90%"))
    r = c.get("/api/ad", params={"url": "https://www.olx.ro/d/oferta/iphone-IDabc.html"})
    assert r.status_code == 200 and r.json()["description"] == "Great phone, battery 90%"


def test_api_ad_refuses_other_sites_and_shops(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, _olx("x"))
    for bad in ("https://evil.example/ad", "http://www.olx.ro/d/oferta/x.html", "https://www.emag.ro/x/pd/1/",
                "https://www.olx.ro.evil.example/x", "file:///etc/passwd"):
        assert c.get("/api/ad", params={"url": bad}).status_code == 400, bad


def test_api_ad_reports_unreadable_page(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, None)
    r = c.get("/api/ad", params={"url": "https://www.olx.ro/d/oferta/iphone-IDabc.html"})
    assert r.status_code == 502 and "could not be read" in r.json()["detail"]
