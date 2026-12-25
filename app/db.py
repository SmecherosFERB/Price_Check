"""SQLite database: stores, global settings, search history, price history, product names."""
import hashlib
import json
import math
import re
import os
import secrets
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DATA_DIR = os.getenv("DATA_DIR", "/data" if os.path.isdir("/data") else os.path.join(os.path.dirname(__file__), "data"))
DB_PATH = os.path.join(DATA_DIR, "pretradar.db")

DEFAULT_SETTINGS = {
    "store_timeout": 12.0,          # seconds to wait per store
    "search_deadline": 25.0,        # after this many seconds the search ends with what we have
    "cache_ttl": 900,               # seconds we reuse a store's results without asking it again
    "stale_ttl": 86400,             # how old the results we fall back on may be when a store does not answer
    "per_host_concurrency": 2,      # maximum simultaneous requests to the same site
    "per_host_interval": 0.6,       # minimum seconds between two requests to the same site
    "retries": 1,                   # retries on timeout / temporary error (never on blocks)
    "cooldown_minutes": 15,         # first pause for a store that blocks us (403/429)
    "cooldown_max_minutes": 1440,   # repeated blocks make the pause longer, up to this (15 min, 1 h, 6 h, 24 h)
    "failures_before_cooldown": 3,  # consecutive errors after which the store is paused
    "default_limit": 30,
    "default_per_store": 3,
    "suspect_ratio": 0.5,           # price under 50% of the median = suspect
    "include_accessories": False,
    "include_refurbished": False,
    "hide_out_of_stock": False,
    "extra_accessory_words": "",    # extra words, comma-separated
    "blocked_words": "",            # titles containing these words never appear
    "suggest_from_web": True,       # autocomplete also from ShopMania
    "autocorrect": True,            # fix typos ("samsng" -> "samsung")
    "relaxed_retry": True,          # retry a store without color/capacity if it finds nothing
    "api_rate_per_minute": 30,
    "watch_interval_hours": 6.0,    # how often watched products are re-checked, in hours (0 = off)
    "notify_url": "",               # ntfy.sh/<topic>, Discord webhook or any URL that accepts POST
    "summary_hour": -1,             # one message a day with all the watched products, at this hour in Romania (-1 = off)
    "delivery_guess": 20.0,         # shopping list: the delivery cost assumed for a store where it is not filled in (RON)
    "notify_drop_percent": 5.0,     # also notify when the price drops by at least this much (%)
    "comparator_fallback": True,    # blocked store -> its price from ShopMania (marked "via ShopMania")
    "comparator_fallback_pages": 3, # how many ShopMania product pages we open for this, per search
    "popular_cache_ttl": 3600,      # searches made 3+ times in 24h are reused for this many seconds
    "store_max_per_hour": 120,      # maximum requests per hour to the same site (0 = no limit)
    "feed_refresh_hours": 12.0,     # how often the product lists of the stores are downloaded again
    "watch_hours": "",              # hours when watched products are re-checked, e.g. 1-7 (empty = any time)
    "keep_history_days": 180,       # how long we keep price and search history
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


@contextmanager
def transaction():
    """Several writes together; on an error everything is undone, so the connection stays usable."""
    with _lock:
        c = conn()
        c.execute("BEGIN")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        c.execute("COMMIT")


def local_time(ts: float | None = None, fmt: str = "%Y-%m-%d") -> str:
    """Time as shown to the user: Romanian time, because a Docker container usually runs on UTC."""
    ts = time.time() if ts is None else ts
    try:
        return datetime.fromtimestamp(ts, ZoneInfo(os.getenv("TZ") or "Europe/Bucharest")).strftime(fmt)
    except (ZoneInfoNotFoundError, ValueError):
        return time.strftime(fmt, time.localtime(ts))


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
    CREATE INDEX IF NOT EXISTS prices_day ON prices(day);
    CREATE TABLE IF NOT EXISTS names (key TEXT PRIMARY KEY, name TEXT, hits INTEGER DEFAULT 1, last_seen REAL);
    CREATE TABLE IF NOT EXISTS watches (
        id INTEGER PRIMARY KEY, q TEXT NOT NULL, opts TEXT, target REAL, created REAL, last_run REAL,
        best REAL, best_url TEXT, best_store TEXT, best_title TEXT, prev_best REAL, lowest REAL, offers INTEGER
    );
    CREATE TABLE IF NOT EXISTS results (store_id TEXT, q TEXT, ts REAL, data BLOB, PRIMARY KEY (store_id, q));
    CREATE INDEX IF NOT EXISTS results_ts ON results(ts);
    CREATE TABLE IF NOT EXISTS watch_points (watch_id INTEGER, ts REAL, best REAL);
    CREATE TABLE IF NOT EXISTS hidden_offers (qn TEXT, url TEXT, title TEXT, store TEXT, ts REAL, PRIMARY KEY (qn, url));
    CREATE TABLE IF NOT EXISTS saved_offers (url TEXT PRIMARY KEY, q TEXT, title TEXT, store TEXT, image TEXT, price REAL, sh INTEGER,
                                             note TEXT, ts REAL);
    CREATE TABLE IF NOT EXISTS best_prices (qn TEXT, kind TEXT, day TEXT, price REAL, store TEXT, PRIMARY KEY (qn, kind, day));
    CREATE TABLE IF NOT EXISTS basket (id INTEGER PRIMARY KEY, q TEXT NOT NULL, qty INTEGER DEFAULT 1, opts TEXT, ts REAL, offers TEXT, silent TEXT);
    CREATE TABLE IF NOT EXISTS watch_ads (watch_id INTEGER, url TEXT, title TEXT, price REAL, store TEXT,
                                          first REAL, last REAL, is_new INTEGER, PRIMARY KEY (watch_id, url));
    """)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS feeds (store_id TEXT PRIMARY KEY, url TEXT, gen INTEGER, count INTEGER DEFAULT 0, tried REAL,
                                      updated REAL, error TEXT, etag TEXT, modified TEXT);
    CREATE TABLE IF NOT EXISTS feed_items (store_id TEXT, gen INTEGER, words TEXT, data TEXT);
    CREATE INDEX IF NOT EXISTS feed_items_store ON feed_items(store_id, gen);
    """)
    if "gone" not in {r[1] for r in c.execute("PRAGMA table_info(saved_offers)")}:  # when the ad was found to be taken down
        c.execute("ALTER TABLE saved_offers ADD COLUMN gone REAL")
    cols = {r[1] for r in c.execute("PRAGMA table_info(stores)")}
    if "kind" not in cols:  # 'shop' = store, 'sh' = second hand (classified ads)
        c.execute("ALTER TABLE stores ADD COLUMN kind TEXT DEFAULT 'shop'")
    if "pause_streak" not in cols:  # how many pauses in a row, without a good answer in between
        c.execute("ALTER TABLE stores ADD COLUMN pause_streak INTEGER DEFAULT 0")
    if "asked" not in cols:  # in how many searches the store answered, and in how many it had the searched product
        c.execute("ALTER TABLE stores ADD COLUMN asked INTEGER DEFAULT 0")
        c.execute("ALTER TABLE stores ADD COLUMN useful INTEGER DEFAULT 0")
    if "sells" not in cols:
        c.execute("ALTER TABLE stores ADD COLUMN sells TEXT")
    if "delivery" not in cols:  # what delivery costs in that store, and the amount from which it is free
        c.execute("ALTER TABLE stores ADD COLUMN delivery REAL")
        c.execute("ALTER TABLE stores ADD COLUMN free_from REAL")
    c.execute("CREATE INDEX IF NOT EXISTS searches_ts ON searches(ts)")
    cols = {r[1] for r in c.execute("PRAGMA table_info(watches)")}
    if "notified" not in cols:  # the last price we sent an alert for, and the stores missing at the last check
        c.execute("ALTER TABLE watches ADD COLUMN notified REAL")
        c.execute("ALTER TABLE watches ADD COLUMN missing TEXT")
    if "split" not in cols:  # the best price in stores and second hand, each with its store and link
        c.execute("ALTER TABLE watches ADD COLUMN split TEXT")
    c.execute("CREATE INDEX IF NOT EXISTS watch_points_watch ON watch_points(watch_id, ts)")


# ---------- settings ----------

def settings() -> dict:
    out = dict(DEFAULT_SETTINGS)
    for r in q("SELECT key, value FROM settings"):
        if r["key"] in out:
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                pass
    return out


def get_value(key: str):
    """Internal values kept next to the settings (never shown in the settings form)."""
    row = q("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(row[0]["value"]) if row else None


def set_value(key: str, value):
    x("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, json.dumps(value)))


# limits for the settings, so a wrong value cannot break the app (e.g. timeout 0)
SETTING_LIMITS = {
    "store_timeout": (2, 60), "search_deadline": (5, 120), "cache_ttl": (0, 7 * 86400), "stale_ttl": (0, 30 * 86400),
    "per_host_concurrency": (1, 8), "per_host_interval": (0, 10), "retries": (0, 3), "cooldown_minutes": (1, 1440),
    "cooldown_max_minutes": (1, 7 * 1440),
    "failures_before_cooldown": (1, 20), "default_limit": (1, 300), "default_per_store": (0, 100),
    "suspect_ratio": (0, 1), "api_rate_per_minute": (0, 1000), "watch_interval_hours": (0, 168), "summary_hour": (-1, 23),
    "notify_drop_percent": (0, 90), "delivery_guess": (0, 200), "keep_history_days": (7, 3650), "comparator_fallback_pages": (0, 6),
    "popular_cache_ttl": (0, 7 * 86400), "store_max_per_hour": (0, 5000), "feed_refresh_hours": (1, 168),
}


def parse_hours(text: str) -> tuple[int, int] | None:
    """"1-7" -> (1, 7); "22-6" wraps around midnight. None if written wrongly."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", text or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 23:
        return None
    return int(m.group(1)), int(m.group(2))


def hour_allowed(text: str, hour: int) -> bool:
    """True if the hour is in the range (end included: 1-7 = from 1:00 to 7:59)."""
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
            if isinstance(v, float) and not math.isfinite(v):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Invalid value for {k}: {v!r}") from None
        if k in SETTING_LIMITS and not isinstance(v, bool):
            lo, hi = SETTING_LIMITS[k]
            v = type(v)(min(max(v, lo), hi))
        if k == "notify_url" and v and not v.startswith(("https://", "http://")):
            raise ValueError("The notification URL must start with https://")
        if k == "watch_hours" and v and parse_hours(v) is None:
            raise ValueError("Hours must be written as a range, e.g. 1-7 or 22-6 (hours from 0 to 23)")
        cur[k] = v
        pending[k] = v
    for k, v in pending.items():  # save only if all the values are valid
        x("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
          (k, json.dumps(v)))
    return cur


def _hash(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def check_admin_password(pw: str) -> bool:
    row = q("SELECT value FROM settings WHERE key='admin_password'")
    if not row:
        return secrets.compare_digest(pw.encode(), os.getenv("ADMIN_PASSWORD", "admin").encode())
    salt, digest = json.loads(row[0]["value"])
    return secrets.compare_digest(_hash(pw, salt), digest)


def set_admin_password(pw: str):
    salt = secrets.token_hex(8)
    x("INSERT INTO settings(key, value) VALUES('admin_password', ?) "
      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps([salt, _hash(pw, salt)]),))


WEAK_PASSWORDS = {"", "admin", "change-me", "schimba-ma", "password", "parola", "1234", "12345", "123456", "pretradar"}


def admin_password_is_default() -> bool:
    """The password is the default one or the one from the compose example ("change-me")."""
    if q("SELECT 1 FROM settings WHERE key='admin_password'"):
        return False
    return os.getenv("ADMIN_PASSWORD", "admin").strip().lower() in WEAK_PASSWORDS


# ---------- stores ----------

STORE_FIELDS = ("name", "search_url", "platform", "color", "enabled", "verified", "comparator", "homepage", "notes",
                "kind", "delivery", "free_from", "sells")


# old addresses of the built-in stores, replaced automatically at startup (only if the admin did not change them)
OUTDATED_URLS = {
    "altex": {"https://fenrir.altex.ro/v2/catalog/search/{q}?size=48"},
}


def seed_stores(builtin: list[dict], fixed: dict | None = None):
    """Add the built-in stores that are missing (never overwrites the ones edited by the admin).
    Sites in `fixed` (host -> address) always get the correct address, even if a wrong one was saved."""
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
    for sid, before in {"jocurinoi": "games"}.items():  # it sells headphones too
        if by_id.get(sid, {}).get("sells"):
            x("UPDATE stores SET sells=? WHERE id=? AND sells=?", (by_id[sid]["sells"], sid, before))
    if by_id.get("jocurinoi", {}).get("platform") == "jocurinoi":
        x("UPDATE stores SET platform='jocurinoi' WHERE id='jocurinoi' AND platform='opencart'")
    existing = {r["id"] for r in q("SELECT id FROM stores")}
    for s in builtin:
        if s["id"] in existing:
            continue
        x("INSERT INTO stores(id, name, search_url, platform, color, enabled, builtin, verified, comparator, "
          "homepage, created_at, kind, notes, sells) VALUES(?,?,?,?,?,?,1,?,?,?,?,?,?,?)",
          (s["id"], s["name"], s["search_url"], s["platform"], s["color"], int(s.get("enabled", True)),
           int(s.get("verified", False)), int(s.get("comparator", False)), s.get("homepage"), time.time(),
           s.get("kind", "shop"), s.get("notes"), s.get("sells")))


def forget_wrong_prices():
    """Once: Dedeman prices used to be misread (2049 lei as 90), which left false lows in the history."""
    if get_value("fixed_dedeman_prices"):
        return
    x("DELETE FROM prices WHERE store='Dedeman'")
    x("UPDATE watches SET best=NULL, prev_best=NULL, lowest=NULL, best_url=NULL, best_store=NULL, best_title=NULL "
      "WHERE best_store='Dedeman'")
    set_value("fixed_dedeman_prices", True)


def stores(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM stores" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY builtin DESC, name"
    return [dict(r) for r in q(sql)]


def store(store_id: str) -> dict | None:
    r = q("SELECT * FROM stores WHERE id=?", (store_id,))
    return dict(r[0]) if r else None


def add_store(data: dict) -> dict:
    base = "".join(ch if ch.isalnum() else "-" for ch in data["name"].lower()).strip("-") or "store"
    sid, n = base, 2
    while store(sid):
        sid, n = f"{base}-{n}", n + 1
    x("INSERT INTO stores(id, name, search_url, platform, color, enabled, builtin, verified, comparator, homepage, "
      "notes, created_at, kind) VALUES(?,?,?,?,?,1,0,?,?,?,?,?,?)",
      (sid, data["name"], data["search_url"], data["platform"], data.get("color") or "#607D8B",
       int(data.get("verified", False)), int(data.get("comparator", False)), data.get("homepage"),
       data.get("notes"), time.time(), "sh" if data.get("kind") == "sh" else "shop"))
    return update_store(sid, {k: data[k] for k in ("delivery", "free_from", "sells") if k in data})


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


def pause_seconds(base: float, streak: int, longest: float) -> float:
    """Each new pause without a good answer in between is longer: x1, x4, x24, x96 (15 min, 1 h, 6 h, 24 h)."""
    return max(base, min(base * (1, 4, 24, 96)[min(max(streak, 0), 3)], longest))


def record_store_result(store_id: str, ok: bool, seconds: float, found: int | None = None,
                        error: str | None = None, blocked: bool = False, wait: float = 0, streak_limit: int = 3,
                        cooldown_seconds: float = 900, cooldown_max: float = 86400):
    """`blocked` pauses the store right away (at least `wait` seconds, if the store asked for that);
    other errors pause it only after `streak_limit` in a row."""
    now = time.time()
    if ok:
        x("UPDATE stores SET last_ok=?, last_checked=?, last_error=NULL, fail_streak=0, cooldown_until=0, pause_streak=0, "
          "ok_count=ok_count+1, last_found=?, avg_seconds=CASE WHEN avg_seconds IS NULL THEN ? "
          "ELSE avg_seconds*0.8+?*0.2 END WHERE id=?", (now, now, found, seconds, seconds, store_id))
        return
    x("UPDATE stores SET last_checked=?, last_error=?, fail_streak=fail_streak+1, err_count=err_count+1 WHERE id=?",
      (now, error, store_id))
    s = store(store_id)
    if s and (blocked or s["fail_streak"] >= streak_limit):
        pause = max(wait, pause_seconds(cooldown_seconds, s["pause_streak"] or 0, cooldown_max))
        x("UPDATE stores SET cooldown_until=?, pause_streak=pause_streak+1 WHERE id=?", (now + pause, store_id))


def record_useful(had_product: dict[str, bool]):
    """After a search: which of the stores that answered really had the product."""
    with transaction() as c:
        c.executemany("UPDATE stores SET asked=asked+1, useful=useful+? WHERE id=?",
                      [(int(ok), sid) for sid, ok in had_product.items()])


def reset_store(store_id: str):
    x("UPDATE stores SET cooldown_until=0, fail_streak=0, pause_streak=0, last_error=NULL WHERE id=?", (store_id,))


# ---------- saved store results (so a restart does not mean asking every store again) ----------

MAX_SAVED_RESULTS = 1500


def save_results(store_id: str, qtext: str, ts: float, items: list, validators: dict):
    data = zlib.compress(json.dumps([items, validators], ensure_ascii=False).encode(), 3)
    with transaction() as c:
        c.execute("INSERT OR REPLACE INTO results(store_id, q, ts, data) VALUES(?,?,?,?)", (store_id, qtext, ts, data))
        c.execute("DELETE FROM results WHERE ts < (SELECT ts FROM results ORDER BY ts DESC LIMIT 1 OFFSET ?)",
                  (MAX_SAVED_RESULTS - 1,))


def saved_results(max_age: float, parser_version: str):
    """The saved results, oldest first. If the code that reads the stores has changed they are dropped:
    they may hold the very mistake the new code repairs."""
    if get_value("results_version") != parser_version:
        clear_results()
        set_value("results_version", parser_version)
    x("DELETE FROM results WHERE ts<?", (time.time() - max_age,))
    for r in q("SELECT store_id, q, ts, data FROM results ORDER BY ts"):
        try:
            items, validators = json.loads(zlib.decompress(r["data"]))
        except (ValueError, zlib.error):
            continue
        yield (r["store_id"], r["q"]), r["ts"], items, validators


def clear_results(store_id: str | None = None):
    if store_id is None:
        x("DELETE FROM results")
    else:
        x("DELETE FROM results WHERE store_id=?", (store_id,))


# ---------- history ----------

def log_search(qtext: str, qn: str, results: int):
    x("INSERT INTO searches(q, qn, ts, results) VALUES(?,?,?,?)", (qtext, qn, time.time(), results))


def recent_search_count(qn: str, seconds: float = 86400) -> int:
    return q("SELECT COUNT(*) AS n FROM searches WHERE qn=? AND ts>?", (qn, time.time() - seconds))[0]["n"]


def popular_searches(limit: int = 20, with_results: bool = False) -> list[dict]:
    """`with_results` leaves out the searches that never found anything (mistyped ones, for example)."""
    return [dict(r) for r in q(
        "SELECT MAX(q) AS q, COUNT(*) AS n, MAX(ts) AS last, MAX(results) AS results FROM searches "
        f"GROUP BY qn {'HAVING MAX(results)>0' if with_results else ''} ORDER BY n DESC, last DESC LIMIT ?", (limit,))]


def clear_searches():
    x("DELETE FROM searches")


def zero_result_searches(limit: int = 15, days: int = 30) -> list[dict]:
    """Searches that never found an offer (not even later): where stores or models are missing."""
    return [dict(r) for r in q(
        "SELECT MAX(q) AS q, COUNT(*) AS n, MAX(ts) AS last FROM searches WHERE ts>? "
        "GROUP BY qn HAVING MAX(results)=0 ORDER BY n DESC, last DESC LIMIT ?",
        (time.time() - days * 86400, limit))]


def recent_searches(limit: int = 30) -> list[dict]:
    return [dict(r) for r in q("SELECT q, ts, results FROM searches ORDER BY ts DESC LIMIT ?", (limit,))]


def record_prices(offers: list[dict]):
    day = local_time()
    with transaction() as c:
        c.executemany("INSERT INTO prices(url, day, store, title, price) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(url, day) DO UPDATE SET price=MIN(price, excluded.price)",
                      [(o["url"], day, o["store"], o["title"], o["price"]) for o in offers])


def known_new_price(qn: str, days: int = 60) -> float | None:
    """The lowest price of this search in stores, on the last day it was searched there."""
    rows = q("SELECT price FROM best_prices WHERE qn=? AND kind='shop' AND day>=? ORDER BY day DESC LIMIT 1", (qn, local_time(time.time() - days * 86400)))
    return rows[0]["price"] if rows else None


def price_history(urls: list[str], days: int = 30) -> dict[str, dict]:
    if not urls:
        return {}
    since = local_time(time.time() - days * 86400)
    out = {}
    for i in range(0, len(urls), 400):
        chunk = urls[i:i + 400]
        marks = ",".join("?" * len(chunk))
        for r in q(f"SELECT url, MIN(price) AS lo, MAX(price) AS hi, COUNT(*) AS days FROM prices "
                   f"WHERE day>=? AND url IN ({marks}) GROUP BY url", (since, *chunk)):
            out[r["url"]] = {"min": r["lo"], "max": r["hi"], "days": r["days"]}
    return out


def price_drops(percent: float = 8, days: int = 60, fresh_days: int = 3) -> list[dict]:
    """What is now clearly cheaper than its usual price (the middle one of the earlier days), not than a crossed out one."""
    now = time.time()
    seen: dict[str, list] = {}
    for r in q("SELECT url, day, price, title, store FROM prices WHERE day>=? AND url IN (SELECT url FROM prices WHERE day>=?) ORDER BY url, day",
               (local_time(now - days * 86400), local_time(now - (fresh_days - 1) * 86400))):
        seen.setdefault(r["url"], []).append(r)
    out = []
    for url, rows in seen.items():
        last, before = rows[-1], sorted(r["price"] for r in rows[:-1])
        if len(before) < 3:
            continue
        usual = before[len(before) // 2]
        cut = (1 - last["price"] / usual) * 100
        if percent <= cut < 65 and usual - last["price"] >= 5:  # a bigger one is most often another product at the same address
            out.append({"url": url, "title": last["title"], "store": last["store"], "price": last["price"], "usual": usual,
                        "lowest": last["price"] <= before[0], "days": len(rows), "percent": round(cut), "day": last["day"]})
    return sorted(out, key=lambda o: -o["percent"])


def record_best(qn: str, best: dict[str, tuple[float, str]]):
    """The best price of the day for a search: 'shop' (new) and 'sh' (second hand)."""
    day = local_time()
    with transaction() as c:
        c.executemany("INSERT INTO best_prices(qn, kind, day, price, store) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(qn, kind, day) DO UPDATE SET store=CASE WHEN excluded.price<price THEN excluded.store ELSE store END, "
                      "price=MIN(price, excluded.price)", [(qn, kind, day, p, store) for kind, (p, store) in best.items()])


def best_points(qn: str, days: int = 90) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in q("SELECT kind, day, price, store FROM best_prices WHERE qn=? AND day>=? ORDER BY day", (qn, local_time(time.time() - days * 86400))):
        out.setdefault(r["kind"], []).append({"day": r["day"], "price": r["price"], "store": r["store"]})
    return out


def first_seen(urls: list[str]) -> dict[str, str]:
    """The first day each of these offers was seen."""
    out = {}
    for i in range(0, len(urls), 400):
        chunk = urls[i:i + 400]
        out.update({r["url"]: r["d"] for r in q(f"SELECT url, MIN(day) AS d FROM prices WHERE url IN ({','.join('?' * len(chunk))}) GROUP BY url", tuple(chunk))})
    return out


def title_of(url: str) -> str | None:
    row = q("SELECT title FROM prices WHERE url=? ORDER BY day DESC LIMIT 1", (url,))
    return row[0]["title"] if row else None


def history_points(url: str, days: int = 90) -> list[dict]:
    since = local_time(time.time() - days * 86400)
    return [dict(r) for r in q("SELECT day, price FROM prices WHERE url=? AND day>=? ORDER BY day", (url, since))]


def remember_names(pairs: list[tuple[str, str]]):
    now = time.time()
    with transaction() as c:
        c.executemany("INSERT INTO names(key, name, hits, last_seen) VALUES(?,?,1,?) "
                      "ON CONFLICT(key) DO UPDATE SET hits=hits+1, last_seen=excluded.last_seen",
                      [(key, name, now) for key, name in pairs])


_vocab_cache: tuple[float, dict[str, int]] = (0.0, {})


def vocabulary(max_age: float = 600) -> dict[str, int]:
    """The words from the product names seen so far (used to correct typos)."""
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


# ---------- offers hidden by the user ----------

MAX_HIDDEN = 5000


def hide_offer(qn: str, url: str, title: str, store: str):
    x("INSERT OR REPLACE INTO hidden_offers(qn, url, title, store, ts) VALUES(?,?,?,?,?)", (qn, url, title, store, time.time()))
    x("DELETE FROM hidden_offers WHERE rowid NOT IN (SELECT rowid FROM hidden_offers ORDER BY ts DESC LIMIT ?)", (MAX_HIDDEN,))


def unhide_offer(qn: str, url: str):
    x("DELETE FROM hidden_offers WHERE qn=? AND url=?", (qn, url))


# ---------- offers saved by the user ----------

MAX_SAVED = 500


def save_offer(o: dict):
    x("INSERT INTO saved_offers(url, q, title, store, image, price, sh, note, ts) VALUES(:url,:q,:title,:store,:image,:price,:sh,:note,:ts) "
      "ON CONFLICT(url) DO UPDATE SET note=excluded.note", {**o, "ts": time.time()})


def set_gone(url: str, gone: bool):
    x("UPDATE saved_offers SET gone=? WHERE url=?", (time.time() if gone else None, url))


def unsave_offer(url: str):
    x("DELETE FROM saved_offers WHERE url=?", (url,))


def saved_offers() -> list[dict]:
    """With the last price seen in any search since, and the day it was seen."""
    out = []
    for r in q("SELECT s.*, p.price AS now, p.day AS seen FROM saved_offers s LEFT JOIN prices p ON p.url=s.url "
               "AND p.day=(SELECT MAX(day) FROM prices WHERE url=s.url) ORDER BY s.ts DESC"):
        o = dict(r)
        o["sh"] = bool(o["sh"])
        out.append(o)
    return out


def hidden_urls(qn: str) -> set[str]:
    return {r["url"] for r in q("SELECT url FROM hidden_offers WHERE qn=?", (qn,))}


def hidden_offers(limit: int = 500) -> list[dict]:
    return [dict(r) for r in q("SELECT qn, url, title, store, ts FROM hidden_offers ORDER BY ts DESC LIMIT ?", (limit,))]


def clear_hidden():
    x("DELETE FROM hidden_offers")


# ---------- the shopping list ----------

MAX_BASKET = 40


def basket() -> list[dict]:
    return [{**dict(r), "opts": json.loads(r["opts"] or "{}"), "offers": json.loads(r["offers"] or "[]")} for r in q("SELECT * FROM basket ORDER BY id")]


def basket_add(text: str, qty: int, opts: dict) -> int:
    row = q("SELECT id FROM basket WHERE lower(q)=lower(?)", (text,))
    if row:
        x("UPDATE basket SET qty=?, opts=? WHERE id=?", (qty, json.dumps(opts), row[0]["id"]))
        return row[0]["id"]
    x("INSERT INTO basket(q, qty, opts) VALUES(?,?,?)", (text, qty, json.dumps(opts)))
    return q("SELECT id FROM basket WHERE lower(q)=lower(?)", (text,))[0]["id"]


def basket_offers(item_id: int, offers: list[dict], silent: str):
    x("UPDATE basket SET offers=?, silent=?, ts=? WHERE id=?", (json.dumps(offers, ensure_ascii=False), silent, time.time(), item_id))


def basket_qty(item_id: int, qty: int):
    x("UPDATE basket SET qty=? WHERE id=?", (qty, item_id))


def basket_remove(item_id: int | None = None):
    x("DELETE FROM basket") if item_id is None else x("DELETE FROM basket WHERE id=?", (item_id,))


# ---------- watched products ----------

NEW_AD_DAYS = 3  # how long an ad is shown as new


def watches() -> list[dict]:
    out = []
    for r in q("SELECT * FROM watches ORDER BY created DESC"):
        w = dict(r)
        w["opts"] = json.loads(w["opts"] or "{}")
        w["split"] = json.loads(w["split"] or "{}")
        w["points"] = [dict(p) for p in q("SELECT ts, best FROM watch_points WHERE watch_id=? ORDER BY ts DESC LIMIT 60",
                                          (w["id"],))][::-1]
        w["new_ads"] = [dict(a) for a in q("SELECT url, title, price, store, first FROM watch_ads WHERE watch_id=? AND is_new=1 "
                                           "AND first>? ORDER BY first DESC, price LIMIT 5", (w["id"], time.time() - NEW_AD_DAYS * 86400))]
        out.append(w)
    return out


def add_watch(qtext: str, opts: dict, target: float | None) -> int:
    row = q("SELECT id, target FROM watches WHERE lower(q)=lower(?)", (qtext,))
    if row:
        if row[0]["target"] != target:
            forget_ads(row[0]["id"])
        x("UPDATE watches SET opts=?, target=?, notified=NULL WHERE id=?", (json.dumps(opts), target, row[0]["id"]))
        return row[0]["id"]
    return x("INSERT INTO watches(q, opts, target, created) VALUES(?,?,?,?)", (qtext, json.dumps(opts), target, time.time()))


def set_watch_opts(watch_id: int, opts: dict):
    x("UPDATE watches SET opts=? WHERE id=?", (json.dumps(opts), watch_id))


def new_ads(watch_id: int, ads: list[dict], sites: set[str]) -> list[dict]:
    """Remember the ads of a watched product and return those never seen before.
    The first answer of each site only fills the list: those ads were there already."""
    now, news = time.time(), []
    known = {r["url"] for r in q("SELECT url FROM watch_ads WHERE watch_id=?", (watch_id,))}
    for ad in ads:
        fresh = ad["url"] not in known and f"site:{ad['store_id']}" in known
        x("INSERT INTO watch_ads(watch_id, url, title, price, store, first, last, is_new) VALUES(?,?,?,?,?,?,?,?) "
          "ON CONFLICT(watch_id, url) DO UPDATE SET last=excluded.last, price=excluded.price",
          (watch_id, ad["url"], ad["title"], ad["price"], ad["store"], now, now, int(fresh)))
        if fresh:
            news.append(ad)
    for site in sites:
        x("INSERT INTO watch_ads(watch_id, url, first, last, is_new) VALUES(?,?,?,?,0) "
          "ON CONFLICT(watch_id, url) DO UPDATE SET last=excluded.last", (watch_id, f"site:{site}", now, now))
    return news


def set_split(watch_id: int, split: dict):
    x("UPDATE watches SET split=? WHERE id=?", (json.dumps(split), watch_id))


def forget_ads(watch_id: int):
    x("DELETE FROM watch_ads WHERE watch_id=?", (watch_id,))


def delete_watch(watch_id: int):
    forget_ads(watch_id)
    x("DELETE FROM watches WHERE id=?", (watch_id,))
    x("DELETE FROM watch_points WHERE watch_id=?", (watch_id,))


def set_target(watch_id: int, target: float | None):
    x("UPDATE watches SET target=?, notified=NULL WHERE id=?", (target, watch_id))


def watch_notified(watch_id: int, price: float | None):
    x("UPDATE watches SET notified=? WHERE id=?", (price, watch_id))


def update_watch(watch_id: int, best: dict | None, offers: int | None, missing: str = ""):
    """offers=None: too many stores did not answer, so we do not know whether it is still on sale."""
    w = q("SELECT best, lowest FROM watches WHERE id=?", (watch_id,))
    if not w:
        return
    now = time.time()
    x("UPDATE watches SET last_run=?, missing=?, offers=COALESCE(?, offers) WHERE id=?", (now, missing, offers, watch_id))
    if best is None:
        return
    prev, lowest = w[0]["best"], w[0]["lowest"]
    x("UPDATE watches SET prev_best=?, best=?, best_url=?, best_store=?, best_title=?, lowest=? WHERE id=?",
      (prev, best["price"], best["url"], best["store"], best["title"],
       min(lowest, best["price"]) if lowest else best["price"], watch_id))
    x("INSERT INTO watch_points(watch_id, ts, best) VALUES(?,?,?)", (watch_id, now, best["price"]))


def cleanup(days: int):
    cutoff = time.time() - days * 86400
    day = local_time(cutoff)
    x("DELETE FROM prices WHERE day < ?", (day,))
    x("DELETE FROM best_prices WHERE day < ?", (day,))
    x("DELETE FROM searches WHERE ts < ?", (cutoff,))
    x("DELETE FROM watch_points WHERE ts < ?", (cutoff,))
    x("DELETE FROM watch_ads WHERE last < ?", (cutoff,))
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
