import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def test_admin_locks_out_after_many_wrong_passwords(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda s: None)
    from fastapi.testclient import TestClient
    import app as appmod
    appmod._failed_logins.clear()
    c = TestClient(appmod.app)
    for _ in range(appmod.LOGIN_MAX_FAILS):
        assert c.get("/api/admin/settings", auth=("admin", "gresit")).status_code == 401
    r = c.get("/api/admin/settings", auth=("admin", "gresit"))
    assert r.status_code == 429
    # chiar si parola buna e blocata pana expira fereastra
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
