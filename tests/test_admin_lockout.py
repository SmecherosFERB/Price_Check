import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def test_admin_locks_out_after_many_wrong_passwords(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_AUTH", "on")
    monkeypatch.setattr("time.sleep", lambda s: None)
    from fastapi.testclient import TestClient
    import app as appmod
    appmod._failed_logins.clear()
    c = TestClient(appmod.app)
    for _ in range(appmod.LOGIN_MAX_FAILS):
        assert c.get("/api/admin/settings", auth=("admin", "gresit")).status_code == 401
    r = c.get("/api/admin/settings", auth=("admin", "gresit"))
    assert r.status_code == 429
    # even the right password is blocked until the window expires
    assert c.get("/api/admin/settings", auth=("admin", "admin")).status_code == 429
    appmod._failed_logins.clear()
    assert c.get("/api/admin/settings", auth=("admin", "admin")).status_code == 200


def test_compose_example_password_counts_as_default(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import db
    monkeypatch.setenv("ADMIN_PASSWORD", "schimba-ma")
    assert db.admin_password_is_default()
    monkeypatch.setenv("ADMIN_PASSWORD", "o-parola-lunga-si-buna")
    assert not db.admin_password_is_default()


def test_zero_result_searches(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import db
    db.log_search("model inexistent xyz", "model inexistent xyz", 0)
    db.log_search("model inexistent xyz", "model inexistent xyz", 0)
    db.log_search("iphone 15", "iphone 15", 4)
    zero = [z["q"] for z in db.zero_result_searches()]
    assert "model inexistent xyz" in zero and "iphone 15" not in zero


def test_settings_are_clamped_and_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import pytest
    import db
    out = db.save_settings({"store_timeout": "0", "per_host_concurrency": 50, "suspect_ratio": "0,4"})
    assert out["store_timeout"] == 2 and out["per_host_concurrency"] == 8 and out["suspect_ratio"] == 0.4
    with pytest.raises(ValueError):
        db.save_settings({"default_limit": 10, "retries": "multe"})
    assert db.settings()["default_limit"] != 10   # nothing saved when a value is invalid
    with pytest.raises(ValueError):
        db.save_settings({"notify_url": "ntfy.sh/x"})


def test_store_fields_are_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    appmod._failed_logins.clear()
    c = TestClient(appmod.app)
    auth = ("admin", "admin")
    bad = [{"name": "X", "search_url": "javascript:alert(1)/{q}"},
           {"name": "X", "search_url": "https://x.ro/cauta"},
           {"name": "X", "search_url": "https://x.ro/cauta?q={q}", "color": "red;background:url(x)"}]
    for body in bad:
        assert c.post("/api/admin/stores", json=body, auth=auth).status_code == 400
    r = c.post("/api/admin/stores", json={"name": "Magazin Test", "search_url": "https://x.ro/cauta?q={q}"}, auth=auth)
    assert r.status_code == 200
    sid = r.json()["id"]
    assert c.put(f"/api/admin/stores/{sid}", json={"color": "#12ab34"}, auth=auth).status_code == 200
    assert c.put(f"/api/admin/stores/{sid}", json={"search_url": "ftp://x"}, auth=auth).status_code == 400


def test_export_import_roundtrip_with_watches(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    import db
    appmod._failed_logins.clear()
    c = TestClient(appmod.app)
    auth = ("admin", "admin")
    db.add_watch("canon eos r50 backup", {}, 2900.0)
    r = c.get("/api/admin/export", auth=auth)
    assert r.status_code == 200 and "pretradar-backup-" in r.headers["content-disposition"]
    data = r.json()
    assert any(w["q"] == "canon eos r50 backup" for w in data["watches"])
    data["stores"].append({"id": "rau", "name": "Rau", "search_url": "ftp://x/{q}"})
    res = c.post("/api/admin/import", json=data, auth=auth).json()
    assert res["ok"] and res["skipped"] == 1 and res["watches"] >= 1
    assert c.post("/api/admin/import", json={"settings": {"retries": "x"}}, auth=auth).status_code == 400


def test_health_reports_code_version(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    v = TestClient(appmod.app).get("/api/health").json()["version"]
    assert len(v) == 7 and v == appmod.VERSION


def test_admin_is_open_by_default_on_a_private_server(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ADMIN_AUTH", raising=False)
    from fastapi.testclient import TestClient
    import app as appmod
    c = TestClient(appmod.app)
    assert c.get("/admin").status_code == 200
    ov = c.get("/api/admin/overview").json()
    assert ov["auth"] is False and ov["default_password"] is False
    monkeypatch.setenv("ADMIN_AUTH", "on")
    assert c.get("/api/admin/overview").status_code == 401


def test_watch_target_is_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    import app as appmod
    c = TestClient(appmod.app)
    assert c.post("/api/watches", json={"q": "canon eos r50", "target": "ieftin"}).status_code == 400
