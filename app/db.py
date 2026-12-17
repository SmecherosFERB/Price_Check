"""Baza de date SQLite: magazine, setari globale, istoric cautari, istoric preturi, nume de produse."""
import hashlib
import json
import re
import os
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlparse

DATA_DIR = os.getenv("DATA_DIR", "/data" if os.path.isdir("/data") else os.path.join(os.path.dirname(__file__), "data"))
DB_PATH = os.path.join(DATA_DIR, "pretradar.db")

DEFAULT_SETTINGS = {
    "store_timeout": 12.0,          # secunde de asteptare per magazin
    "search_deadline": 25.0,        # dupa atatea secunde cautarea se termina cu ce avem
    "cache_ttl": 900,               # secunde cat folosim rezultatele unui magazin fara sa-l mai intrebam
    "stale_ttl": 86400,             # cat de vechi pot fi rezultatele folosite cand magazinul nu raspunde
    "per_host_concurrency": 2,      # cereri simultane maxime catre acelasi site
    "per_host_interval": 0.6,       # secunde minime intre doua cereri catre acelasi site
    "retries": 1,                   # reincercari la timeout / eroare temporara (nu la blocari)
    "cooldown_minutes": 15,         # pauza pentru un magazin care ne blocheaza (403/429)
    "failures_before_cooldown": 3,  # erori la rand dupa care punem magazinul pe pauza
    "default_limit": 30,
    "default_per_store": 3,
    "suspect_ratio": 0.5,           # pret sub 50% din mediana = suspect
    "include_accessories": False,
    "include_refurbished": False,
    "hide_out_of_stock": False,
    "extra_accessory_words": "",    # cuvinte in plus, separate prin virgula
    "blocked_words": "",            # titlurile care contin aceste cuvinte nu apar niciodata
    "suggest_from_web": True,       # autocompletare si din ShopMania
    "autocorrect": True,            # corecteaza greselile de tastare ("samsng" -> "samsung")
    "relaxed_retry": True,          # reincearca un magazin fara culoare/capacitate daca nu gaseste nimic
    "api_rate_per_minute": 30,
    "watch_interval_hours": 6.0,    # la cate ore reverificam produsele urmarite (0 = oprit)
    "notify_url": "",               # ntfy.sh/<topic>, webhook Discord sau orice URL care primeste POST
    "notify_drop_percent": 5.0,     # anunta si cand pretul scade cu cel putin atat (%)
    "comparator_fallback": True,    # magazin blocat -> pretul lui de pe ShopMania (marcat "prin ShopMania")
    "comparator_fallback_pages": 3, # cate pagini de produs ShopMania deschidem pentru asta, la o cautare
    "popular_cache_ttl": 3600,      # cautarile facute de 3+ ori in 24h se refolosesc atatea secunde
    "store_max_per_hour": 120,      # cereri maxime pe ora catre acelasi site (0 = fara limita)
    "watch_hours": "",              # ore in care se reverifica produsele urmarite, ex: 1-7 (gol = oricand)
    "keep_history_days": 180,       # cat timp pastram istoricul de preturi si cautari      # cautari pe minut de la acelasi IP (protejeaza serverul); 0 = fara limita
}

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _migrate(_conn)
    return _conn


def q(sql: str, args=()) -> list[sqlite3.Row]:
    with _lock:
        return conn().execute(sql, args).fetchall()


def x(sql: str, args=()) -> int:
    with _lock:
        cur = conn().execute(sql, args)
        return cur.lastrowid or cur.rowcount


def _migrate(c: sqlite3.Connection):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS stores (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, search_url TEXT NOT NULL, platform TEXT NOT NULL,
        color TEXT DEFAULT '#607D8B', enabled INTEGER DEFAULT 1, builtin INTEGER DEFAULT 0,
        verified INTEGER DEFAULT 0, comparator INTEGER DEFAULT 0, homepage TEXT, notes TEXT,
        created_at REAL, last_ok REAL, last_error TEXT, last_checked REAL, fail_streak INTEGER DEFAULT 0,
        cooldown_until REAL DEFAULT 0, ok_count INTEGER DEFAULT 0, err_count INTEGER DEFAULT 0,
        avg_seconds REAL, last_found INTEGER
    );
    CREATE TABLE IF NOT EXISTS searches (id INTEGER PRIMARY KEY, q TEXT, qn TEXT, ts REAL, results INTEGER);
    CREATE INDEX IF NOT EXISTS searches_qn ON searches(qn);
    CREATE TABLE IF NOT EXISTS prices (url TEXT, day TEXT, store TEXT, title TEXT, price REAL,
                                       PRIMARY KEY (url, day));
    CREATE TABLE IF NOT EXISTS names (key TEXT PRIMARY KEY, name TEXT, hits INTEGER DEFAULT 1, last_seen REAL);
    CREATE TABLE IF NOT EXISTS watches (
        id INTEGER PRIMARY KEY, q TEXT NOT NULL, opts TEXT, target REAL, created REAL, last_run REAL,
        best REAL, best_url TEXT, best_store TEXT, best_title TEXT, prev_best REAL, lowest REAL, offers INTEGER
    );
    CREATE TABLE IF NOT EXISTS watch_points (watch_id INTEGER, ts REAL, best REAL);
    """)
    cols = {r[1] for r in c.execute("PRAGMA table_info(stores)")}
    if "kind" not in cols:  # 'shop' = magazin, 'sh' = second hand (anunturi)
        c.execute("ALTER TABLE stores ADD COLUMN kind TEXT DEFAULT 'shop'")


# ---------- setari ----------

def settings() -> dict:
    out = dict(DEFAULT_SETTINGS)
    for r in q("SELECT key, value FROM settings"):
        if r["key"] in out:
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                pass
    return out


# limite pentru setari, ca o valoare gresita sa nu blocheze aplicatia (ex: timeout 0)
SETTING_LIMITS = {
    "store_timeout": (2, 60), "search_deadline": (5, 120), "cache_ttl": (0, 7 * 86400), "stale_ttl": (0, 30 * 86400),
    "per_host_concurrency": (1, 8), "per_host_interval": (0, 10), "retries": (0, 3), "cooldown_minutes": (1, 1440),
    "failures_before_cooldown": (1, 20), "default_limit": (1, 300), "default_per_store": (0, 100),
    "suspect_ratio": (0, 1), "api_rate_per_minute": (0, 1000), "watch_interval_hours": (0, 168),
    "notify_drop_percent": (0, 90), "keep_history_days": (7, 3650), "comparator_fallback_pages": (0, 6),
    "popular_cache_ttl": (0, 7 * 86400), "store_max_per_hour": (0, 5000),
}


def parse_hours(text: str) -> tuple[int, int] | None:
    """"1-7" -> (1, 7); "22-6" trece peste miezul noptii. None daca e scris gresit."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", text or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 23:
        return None
    return int(m.group(1)), int(m.group(2))


def hour_allowed(text: str, hour: int) -> bool:
    """True daca ora e in interval (capatul de final inclus: 1-7 = de la 1:00 pana la 7:59)."""
    rng = parse_hours(text) if text else None
    if rng is None:
        return True
    a, b = rng
    return a <= hour <= b if a <= b else (hour >= a or hour <= b)


def save_settings(values: dict) -> dict:
    cur, pending = settings(), {}
    for k, v in values.items():
        if k not in DEFAULT_SETTINGS:
            continue
        default = DEFAULT_SETTINGS[k]
        try:
            if isinstance(default, bool):
                v = v in (True, "true", "1", 1, "on")
            elif isinstance(default, int):
                v = int(float(str(v).replace(",", ".")))
            elif isinstance(default, float):
                v = float(str(v).replace(",", "."))
            else:
                v = str(v).strip()
        except (TypeError, ValueError):
            raise ValueError(f"Valoare invalidă pentru {k}: {v!r}") from None
        if k in SETTING_LIMITS and not isinstance(v, bool):
            lo, hi = SETTING_LIMITS[k]
            v = type(v)(min(max(v, lo), hi))
        if k == "notify_url" and v and not v.startswith(("https://", "http://")):
            raise ValueError("URL-ul de notificare trebuie să înceapă cu https://")
        if k == "watch_hours" and v and parse_hours(v) is None:
            raise ValueError("Orele trebuie scrise ca interval, ex: 1-7 sau 22-6 (ore între 0 și 23)")
        cur[k] = v
        pending[k] = v
    for k, v in pending.items():  # salvam doar daca toate valorile sunt valide
        x("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
          (k, json.dumps(v)))
    return cur


def _hash(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def check_admin_password(pw: str) -> bool:
    row = q("SELECT value FROM settings WHERE key='admin_password'")
    if not row:
        return secrets.compare_digest(pw, os.getenv("ADMIN_PASSWORD", "admin"))
    salt, digest = json.loads(row[0]["value"])
    return secrets.compare_digest(_hash(pw, salt), digest)


def set_admin_password(pw: str):
    salt = secrets.token_hex(8)
    x("INSERT INTO settings(key, value) VALUES('admin_password', ?) "
      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps([salt, _hash(pw, salt)]),))


WEAK_PASSWORDS = {"", "admin", "schimba-ma", "password", "parola", "1234", "12345", "123456", "pretradar"}


def admin_password_is_default() -> bool:
    """Parola e cea implicita sau cea din exemplul de compose ("schimba-ma")."""
    if q("SELECT 1 FROM settings WHERE key='admin_password'"):
        return False
    return os.getenv("ADMIN_PASSWORD", "admin").strip().lower() in WEAK_PASSWORDS


# ---------- magazine ----------

STORE_FIELDS = ("name", "search_url", "platform", "color", "enabled", "verified", "comparator", "homepage", "notes",
                "kind")


# adrese vechi ale magazinelor incorporate, inlocuite automat la pornire (doar daca adminul nu le-a schimbat)
OUTDATED_URLS = {
    "altex": {"https://fenrir.altex.ro/v2/catalog/search/{q}?size=48"},
}


def seed_stores(builtin: list[dict], fixed: dict | None = None):
    """Adauga magazinele incorporate care lipsesc (nu le suprascrie pe cele editate de admin).
    Site-urile din `fixed` (host -> adresa) primesc mereu adresa corecta, chiar daca a fost salvata gresit."""
    by_id = {s["id"]: s for s in builtin}
    for r in q("SELECT id, search_url, homepage FROM stores"):
        for url in (r["search_url"], r["homepage"]):
            host = urlparse(url if url and "://" in url else "https://" + (url or "")).netloc.lower()
            host = host[4:] if host.startswith("www.") else host
            if fixed and host in fixed:
                if r["search_url"] != fixed[host]:
                    plat = next((b["platform"] for b in builtin if b["search_url"] == fixed[host]), None)
                    x("UPDATE stores SET search_url=?, platform=COALESCE(?, platform), cooldown_until=0, "
                      "fail_streak=0 WHERE id=?", (fixed[host], plat, r["id"]))
                break
    for sid, old_urls in OUTDATED_URLS.items():
        new = by_id.get(sid)
        row = q("SELECT search_url FROM stores WHERE id=?", (sid,))
        if new and row and row[0]["search_url"] in old_urls:
            x("UPDATE stores SET search_url=?, platform=?, cooldown_until=0, fail_streak=0 WHERE id=?",
              (new["search_url"], new["platform"], sid))
    existing = {r["id"] for r in q("SELECT id FROM stores")}
    for s in builtin:
        if s["id"] in existing:
            continue
        x("INSERT INTO stores(id, name, search_url, platform, color, enabled, builtin, verified, comparator, "
          "homepage, created_at, kind) VALUES(?,?,?,?,?,?,1,?,?,?,?,?)",
          (s["id"], s["name"], s["search_url"], s["platform"], s["color"], int(s.get("enabled", True)),
           int(s.get("verified", False)), int(s.get("comparator", False)), s.get("homepage"), time.time(),
           s.get("kind", "shop")))


def stores(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM stores" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY builtin DESC, name"
    return [dict(r) for r in q(sql)]


def store(store_id: str) -> dict | None:
    r = q("SELECT * FROM stores WHERE id=?", (store_id,))
    return dict(r[0]) if r else None


def add_store(data: dict) -> dict:
    base = "".join(ch if ch.isalnum() else "-" for ch in data["name"].lower()).strip("-") or "magazin"
    sid, n = base, 2
    while store(sid):
        sid, n = f"{base}-{n}", n + 1
    x("INSERT INTO stores(id, name, search_url, platform, color, enabled, builtin, verified, comparator, homepage, "
      "notes, created_at, kind) VALUES(?,?,?,?,?,1,0,?,?,?,?,?,?)",
      (sid, data["name"], data["search_url"], data["platform"], data.get("color") or "#607D8B",
       int(data.get("verified", False)), int(data.get("comparator", False)), data.get("homepage"),
       data.get("notes"), time.time(), "sh" if data.get("kind") == "sh" else "shop"))
    return store(sid)


def update_store(store_id: str, data: dict) -> dict | None:
    sets, args = [], []
    for k in STORE_FIELDS:
        if k in data:
            v = data[k]
            if k in ("enabled", "verified", "comparator"):
                v = int(v in (True, 1, "1", "true", "on"))
            sets.append(f"{k}=?")
            args.append(v)
    if sets:
        x(f"UPDATE stores SET {', '.join(sets)} WHERE id=?", (*args, store_id))
    return store(store_id)


def delete_store(store_id: str):
    x("DELETE FROM stores WHERE id=? AND builtin=0", (store_id,))


def record_store_result(store_id: str, ok: bool, seconds: float, found: int | None = None,
                        error: str | None = None, cooldown_until: float | None = None, streak_limit: int = 3,
                        cooldown_seconds: float = 900):
    now = time.time()
    if ok:
        x("UPDATE stores SET last_ok=?, last_checked=?, last_error=NULL, fail_streak=0, cooldown_until=0, "
          "ok_count=ok_count+1, last_found=?, avg_seconds=CASE WHEN avg_seconds IS NULL THEN ? "
          "ELSE avg_seconds*0.8+?*0.2 END WHERE id=?", (now, now, found, seconds, seconds, store_id))
        return
    x("UPDATE stores SET last_checked=?, last_error=?, fail_streak=fail_streak+1, err_count=err_count+1 WHERE id=?",
      (now, error, store_id))
    s = store(store_id)
    if cooldown_until is None and s and s["fail_streak"] >= streak_limit:
        cooldown_until = now + cooldown_seconds
    if cooldown_until:
        x("UPDATE stores SET cooldown_until=? WHERE id=?", (cooldown_until, store_id))


def reset_store(store_id: str):
    x("UPDATE stores SET cooldown_until=0, fail_streak=0, last_error=NULL WHERE id=?", (store_id,))


# ---------- istoric ----------

def log_search(qtext: str, qn: str, results: int):
    x("INSERT INTO searches(q, qn, ts, results) VALUES(?,?,?,?)", (qtext, qn, time.time(), results))


def recent_search_count(qn: str, seconds: float = 86400) -> int:
    return q("SELECT COUNT(*) AS n FROM searches WHERE qn=? AND ts>?", (qn, time.time() - seconds))[0]["n"]


def popular_searches(limit: int = 20) -> list[dict]:
    return [dict(r) for r in q(
        "SELECT MAX(q) AS q, COUNT(*) AS n, MAX(ts) AS last, MAX(results) AS results FROM searches "
        "GROUP BY qn ORDER BY n DESC, last DESC LIMIT ?", (limit,))]


def zero_result_searches(limit: int = 15, days: int = 30) -> list[dict]:
    """Cautari care nu au gasit nicio oferta (si nici mai tarziu): unde lipsesc magazine sau modele."""
    return [dict(r) for r in q(
        "SELECT MAX(q) AS q, COUNT(*) AS n, MAX(ts) AS last FROM searches WHERE ts>? "
        "GROUP BY qn HAVING MAX(results)=0 ORDER BY n DESC, last DESC LIMIT ?",
        (time.time() - days * 86400, limit))]


def recent_searches(limit: int = 30) -> list[dict]:
    return [dict(r) for r in q("SELECT q, ts, results FROM searches ORDER BY ts DESC LIMIT ?", (limit,))]


def record_prices(offers: list[dict]):
    day = time.strftime("%Y-%m-%d")
    with _lock:
        c = conn()
        c.execute("BEGIN")
        for o in offers:
            c.execute("INSERT INTO prices(url, day, store, title, price) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(url, day) DO UPDATE SET price=MIN(price, excluded.price)",
                      (o["url"], day, o["store"], o["title"], o["price"]))
        c.execute("COMMIT")


def price_history(urls: list[str], days: int = 30) -> dict[str, dict]:
    if not urls:
        return {}
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    out = {}
    for i in range(0, len(urls), 400):
        chunk = urls[i:i + 400]
        marks = ",".join("?" * len(chunk))
        for r in q(f"SELECT url, MIN(price) AS lo, MAX(price) AS hi, COUNT(*) AS days FROM prices "
                   f"WHERE day>=? AND url IN ({marks}) GROUP BY url", (since, *chunk)):
            out[r["url"]] = {"min": r["lo"], "max": r["hi"], "days": r["days"]}
    return out


def history_points(url: str, days: int = 90) -> list[dict]:
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    return [dict(r) for r in q("SELECT day, price FROM prices WHERE url=? AND day>=? ORDER BY day", (url, since))]


def remember_names(pairs: list[tuple[str, str]]):
    now = time.time()
    with _lock:
        c = conn()
        c.execute("BEGIN")
        for key, name in pairs:
            c.execute("INSERT INTO names(key, name, hits, last_seen) VALUES(?,?,1,?) "
                      "ON CONFLICT(key) DO UPDATE SET hits=hits+1, last_seen=excluded.last_seen", (key, name, now))
        c.execute("COMMIT")


_vocab_cache: tuple[float, dict[str, int]] = (0.0, {})


def vocabulary(max_age: float = 600) -> dict[str, int]:
    """Cuvintele din numele de produse vazute (pentru corectarea greselilor de tastare)."""
    global _vocab_cache
    if time.time() - _vocab_cache[0] < max_age:
        return _vocab_cache[1]
    counts: dict[str, int] = {}
    for r in q("SELECT key, hits FROM names ORDER BY last_seen DESC LIMIT 20000"):
        for w in set(r["key"].split()):
            if len(w) >= 3 and not any(ch.isdigit() for ch in w):
                counts[w] = counts.get(w, 0) + r["hits"]
    _vocab_cache = (time.time(), counts)
    return counts


def names_like(words: list[str], limit: int = 400) -> list[str]:
    if not words:
        return []
    cond = " AND ".join("key LIKE ?" for _ in words)
    return [r["name"] for r in q(f"SELECT name FROM names WHERE {cond} ORDER BY hits DESC, last_seen DESC LIMIT ?",
                                 (*[f"%{w}%" for w in words], limit))]


# ---------- produse urmarite ----------

def watches() -> list[dict]:
    out = []
    for r in q("SELECT * FROM watches ORDER BY created DESC"):
        w = dict(r)
        w["opts"] = json.loads(w["opts"] or "{}")
        w["points"] = [dict(p) for p in q("SELECT ts, best FROM watch_points WHERE watch_id=? ORDER BY ts DESC LIMIT 60",
                                          (w["id"],))][::-1]
        out.append(w)
    return out


def add_watch(qtext: str, opts: dict, target: float | None) -> int:
    row = q("SELECT id FROM watches WHERE lower(q)=lower(?)", (qtext,))
    if row:
        x("UPDATE watches SET opts=?, target=? WHERE id=?", (json.dumps(opts), target, row[0]["id"]))
        return row[0]["id"]
    return x("INSERT INTO watches(q, opts, target, created) VALUES(?,?,?,?)", (qtext, json.dumps(opts), target, time.time()))


def delete_watch(watch_id: int):
    x("DELETE FROM watches WHERE id=?", (watch_id,))
    x("DELETE FROM watch_points WHERE watch_id=?", (watch_id,))


def update_watch(watch_id: int, best: dict | None, offers: int):
    w = q("SELECT best, lowest FROM watches WHERE id=?", (watch_id,))
    if not w:
        return
    now = time.time()
    if best is None:
        x("UPDATE watches SET last_run=?, offers=? WHERE id=?", (now, offers, watch_id))
        return
    prev, lowest = w[0]["best"], w[0]["lowest"]
    x("UPDATE watches SET last_run=?, prev_best=?, best=?, best_url=?, best_store=?, best_title=?, lowest=?, offers=? "
      "WHERE id=?", (now, prev, best["price"], best["url"], best["store"], best["title"],
                     min(lowest, best["price"]) if lowest else best["price"], offers, watch_id))
    x("INSERT INTO watch_points(watch_id, ts, best) VALUES(?,?,?)", (watch_id, now, best["price"]))


def cleanup(days: int):
    cutoff = time.time() - days * 86400
    day = time.strftime("%Y-%m-%d", time.localtime(cutoff))
    x("DELETE FROM prices WHERE day < ?", (day,))
    x("DELETE FROM searches WHERE ts < ?", (cutoff,))
    x("DELETE FROM watch_points WHERE ts < ?", (cutoff,))
    x("DELETE FROM names WHERE last_seen < ? AND hits < 3", (cutoff,))


def stats() -> dict:
    return {
        "searches": q("SELECT COUNT(*) AS n FROM searches")[0]["n"],
        "searches_24h": q("SELECT COUNT(*) AS n FROM searches WHERE ts>?", (time.time() - 86400,))[0]["n"],
        "prices": q("SELECT COUNT(*) AS n FROM prices")[0]["n"],
        "names": q("SELECT COUNT(*) AS n FROM names")[0]["n"],
        "db_path": DB_PATH,
        "db_size_kb": round(sum(os.path.getsize(DB_PATH + ext) for ext in ("", "-wal", "-shm")
                                if os.path.exists(DB_PATH + ext)) / 1024),
    }
