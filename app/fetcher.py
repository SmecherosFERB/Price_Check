"""Cereri catre magazine, politicoase ca sa nu fim limitati sau blocati.

- maxim N cereri simultane catre acelasi site si o pauza minima intre ele
- reincercare doar la erori temporare (timeout, 5xx), cu asteptare crescatoare
- la 403/429 magazinul intra pe pauza (respectam Retry-After) in loc sa insistam
- rezultatele se tin in cache; daca un magazin nu raspunde, folosim ultimele rezultate bune
"""
import asyncio
import re
import time
from collections import OrderedDict, deque
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import httpx

import db
from stores import UA, build_url, is_json, parse_store

HTML_HEADERS = {"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
JSON_HEADERS = {"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
                "Accept": "application/json, text/plain, */*"}
BLOCK_CODES = {403, 429, 511}
TEMPORARY_CODES = {500, 502, 503, 504, 520, 522, 524}

_client: httpx.AsyncClient | None = None
_host_sem: dict[str, asyncio.Semaphore] = {}
_host_last: dict[str, float] = {}
_host_limit: dict[str, int] = {}
_host_lock: dict[str, asyncio.Lock] = {}
_cache: OrderedDict = OrderedDict()   # (store_id, query) -> (ts, items)
_inflight: dict = {}                  # aceeasi cautare in curs -> o singura cerere catre magazin
EVENTS: deque = deque(maxlen=300)     # jurnal pentru admin: blocari, pauze, erori


def log_event(store: dict, kind: str, text: str):
    EVENTS.appendleft({"ts": time.time(), "store": store.get("name"), "kind": kind, "text": text})


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(follow_redirects=True,
                                    limits=httpx.Limits(max_connections=80, max_keepalive_connections=30))
    return _client


def cache_get(key, max_age: float):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit
    return None


def cache_put(key, items):
    _cache[key] = (time.time(), items)
    _cache.move_to_end(key)
    while len(_cache) > 3000:
        _cache.popitem(last=False)


def clear_cache():
    _cache.clear()


async def _polite_slot(host: str, settings: dict):
    """Asteapta randul la acelasi site: limita de cereri simultane + pauza minima intre cereri."""
    limit = max(1, int(settings["per_host_concurrency"]))
    if _host_limit.get(host) != limit:  # setarea s-a schimbat din admin
        _host_sem[host], _host_limit[host] = asyncio.Semaphore(limit), limit
    sem = _host_sem[host]
    await sem.acquire()
    lock = _host_lock.setdefault(host, asyncio.Lock())
    async with lock:
        wait = _host_last.get(host, 0) + float(settings["per_host_interval"]) - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        _host_last[host] = time.time()
    return sem


def _retry_after(resp: httpx.Response, default: float) -> float:
    h = resp.headers.get("retry-after")
    if not h:
        return default
    try:
        return max(60.0, float(h))
    except ValueError:
        try:
            return max(60.0, parsedate_to_datetime(h).timestamp() - time.time())
        except (TypeError, ValueError):
            return default


def explain(status: int | None = None, exc: Exception | None = None) -> str:
    if exc is not None:
        if isinstance(exc, httpx.TimeoutException):
            return "nu a răspuns la timp"
        if isinstance(exc, httpx.ConnectError):
            return "nu se poate conecta"
        if isinstance(exc, httpx.ProxyError):
            return "proxy-ul serverului a refuzat conexiunea"
        if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
            return "conexiune întreruptă de magazin"
        if isinstance(exc, httpx.TooManyRedirects):
            return "prea multe redirecționări"
        if isinstance(exc, ValueError):
            return "răspuns necunoscut"
        return type(exc).__name__
    if status in BLOCK_CODES:
        return f"blocat anti-bot ({status})"
    if status == 404:
        return "adresa de căutare nu există (404)"
    return f"HTTP {status}"


def diagnose(status: int, body: str) -> str | None:
    """Ce fel de pagina am primit: captcha, protectie Cloudflare, pagina goala..."""
    low = body[:20000].lower()
    if "just a moment" in low or "cf-chl" in low or "challenge-platform" in low:
        return "Cloudflare cere verificare de browser (anti-bot)"
    if "captcha" in low or "awswaf" in low:
        return "Magazinul cere captcha (trafic considerat automat)"
    if status == 200 and len(body) < 2000:
        return "Pagina primită e aproape goală (probabil se încarcă din JavaScript)"
    return None


async def probe(store: dict, q: str, settings: dict) -> dict:
    """Pentru butonul Test din admin: o cerere directa, cu tot ce trebuie pentru diagnostic."""
    url = build_url(store["search_url"], q)
    headers = JSON_HEADERS if is_json(store["platform"]) else HTML_HEADERS
    host = urlparse(url).netloc
    t0 = time.time()
    sem = await _polite_slot(host, settings)
    try:
        r = await client().get(url, headers=headers, timeout=float(settings["store_timeout"]))
    except Exception as e:  # noqa: BLE001
        return {"url": url, "status": None, "error": explain(exc=e), "seconds": time.time() - t0, "items": []}
    finally:
        sem.release()
    body = r.text
    out = {"url": url, "final_url": str(r.url), "status": r.status_code, "bytes": len(body),
           "seconds": time.time() - t0, "items": [], "error": None, "hint": diagnose(r.status_code, body)}
    title = re.search(r"<title[^>]*>(.*?)</title>", body[:50000], re.I | re.S)
    out["page_title"] = re.sub(r"\s+", " ", title.group(1)).strip()[:120] if title else None
    if r.status_code not in (200, 206):
        out["error"] = explain(r.status_code)
    else:
        try:
            out["items"] = parse_store(store["platform"], body, str(r.url))
        except Exception as e:  # noqa: BLE001
            out["error"] = explain(exc=ValueError(str(e)))
    db.record_store_result(store["id"], bool(out["items"]) or (out["error"] is None), out["seconds"],
                           found=len(out["items"]), error=out["error"])
    return out


async def fetch(store: dict, q: str, settings: dict, use_cache: bool = True, respect_cooldown: bool = True) -> dict:
    """Intoarce {items, error, seconds, source: live|cache|stale|skipped}.

    Doua cautari identice in acelasi timp impart aceeasi cerere catre magazin."""
    key = (store["id"], q.lower().strip(), use_cache, respect_cooldown)
    if key in _inflight:
        return dict(await asyncio.shield(_inflight[key]))
    task = asyncio.ensure_future(_fetch(store, q, settings, use_cache, respect_cooldown))
    _inflight[key] = task
    try:
        return dict(await asyncio.shield(task))
    finally:
        if task.done():
            _inflight.pop(key, None)
        else:
            task.add_done_callback(lambda _t: _inflight.pop(key, None))


async def _fetch(store: dict, q: str, settings: dict, use_cache: bool, respect_cooldown: bool) -> dict:
    key = (store["id"], q.lower().strip())
    if use_cache:
        hit = cache_get(key, settings["cache_ttl"])
        if hit:
            return {"items": hit[1], "error": None, "seconds": 0.0, "source": "cache", "age": time.time() - hit[0]}

    now = time.time()
    if respect_cooldown and (store.get("cooldown_until") or 0) > now:
        stale = cache_get(key, settings["stale_ttl"])
        until = time.strftime("%H:%M", time.localtime(store["cooldown_until"]))
        return {"items": stale[1] if stale else [], "seconds": 0.0, "source": "stale" if stale else "skipped",
                "error": f"în pauză până la {until} ({store.get('last_error') or 'erori repetate'})",
                "age": time.time() - stale[0] if stale else None}

    url = build_url(store["search_url"], q)
    host = urlparse(url).netloc
    headers = JSON_HEADERS if is_json(store["platform"]) else HTML_HEADERS
    attempts = 1 + max(0, int(settings["retries"]))
    t0 = time.time()
    error, cooldown_until, items = None, None, None
    for attempt in range(attempts):
        sem = await _polite_slot(host, settings)
        r, timed_out = None, False
        try:
            r = await client().get(url, headers=headers, timeout=float(settings["store_timeout"]))
        except httpx.TimeoutException as e:
            error, timed_out = explain(exc=e), True
        except Exception as e:  # noqa: BLE001 - conexiune picata, proxy etc.
            error = explain(exc=e)
        finally:
            sem.release()
        if timed_out:
            break  # dupa un timeout nu mai reincercam: am pierde tot timpul cautarii
        if r is not None:
            if r.status_code in (200, 206):
                try:  # parsarea pe un fir separat, ca sa nu blocheze celelalte magazine
                    items = await asyncio.to_thread(parse_store, store["platform"], r.text, str(r.url))
                    error = None
                except Exception as e:  # noqa: BLE001
                    error = explain(exc=e if isinstance(e, ValueError) else ValueError(str(e)))
                break
            error = explain(r.status_code)
            if r.status_code in BLOCK_CODES:  # nu insistam: punem magazinul pe pauza
                cooldown_until = time.time() + _retry_after(r, settings["cooldown_minutes"] * 60)
                break
            if r.status_code not in TEMPORARY_CODES:
                break
        if attempt + 1 < attempts:
            await asyncio.sleep(0.8 * (attempt + 1))
    seconds = time.time() - t0

    if items is not None:
        for it in items:
            it["store"] = store["name"]
            it["store_id"] = store["id"]
            it["color"] = store["color"]
        cache_put(key, items)
        db.record_store_result(store["id"], True, seconds, found=len(items))
        return {"items": items, "error": None, "seconds": seconds, "source": "live"}

    db.record_store_result(store["id"], False, seconds, error=error, cooldown_until=cooldown_until,
                           streak_limit=int(settings["failures_before_cooldown"]),
                           cooldown_seconds=settings["cooldown_minutes"] * 60)
    after = db.store(store["id"]) or {}
    if (after.get("cooldown_until") or 0) > time.time():
        until = time.strftime("%H:%M", time.localtime(after["cooldown_until"]))
        log_event(store, "pause", f"{error} → pauză până la {until}")
    else:
        log_event(store, "error", f"{error} (căutare: {q})")
    stale = cache_get(key, settings["stale_ttl"])
    if stale:
        return {"items": stale[1], "error": error, "seconds": seconds, "source": "stale", "age": time.time() - stale[0]}
    return {"items": [], "error": error, "seconds": seconds, "source": "live"}
