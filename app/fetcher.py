"""Cereri catre magazine, politicoase ca sa nu fim limitati sau blocati.

- maxim N cereri simultane catre acelasi site si o pauza minima intre ele
- reincercare doar la erori temporare (timeout, 5xx), cu asteptare crescatoare
- la 403/429 magazinul intra pe pauza (respectam Retry-After) in loc sa insistam
- rezultatele se tin in cache; daca un magazin nu raspunde, folosim ultimele rezultate bune
- cautarile populare stau mai mult in cache; la reverificare intrebam "s-a schimbat?" (ETag / 304)
- maxim N cereri pe ora catre acelasi site; peste limita folosim ce avem deja
"""
import asyncio
import re
import time
from collections import OrderedDict, deque
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import httpx

import db
from matching import norm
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
_cache: OrderedDict = OrderedDict()   # (store_id, query) -> (ts, items, validators)
_host_hits: dict[str, deque] = {}     # site -> momentele cererilor din ultima ora
_popular: dict[str, tuple] = {}       # cautare -> (cand am verificat, de cate ori s-a cautat in 24h)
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


def cache_put(key, items, validators: dict | None = None):
    _cache[key] = (time.time(), items, validators or {})
    _cache.move_to_end(key)
    while len(_cache) > 3000:
        _cache.popitem(last=False)


def clear_cache():
    _cache.clear()


def hourly_left(host: str, settings: dict) -> int | None:
    """Cate cereri mai avem voie sa facem la site-ul asta in ora curenta (None = fara limita)."""
    limit = int(settings.get("store_max_per_hour") or 0)
    if limit <= 0:
        return None
    hits = _host_hits.setdefault(host, deque())
    while hits and hits[0] < time.time() - 3600:
        hits.popleft()
    return max(0, limit - len(hits))


def is_popular(q: str) -> bool:
    """Cautata de cel putin 3 ori in ultimele 24h (verificam in baza cel mult o data pe minut)."""
    qn = norm(q)
    hit = _popular.get(qn)
    if not hit or time.time() - hit[0] > 60:
        try:
            hit = (time.time(), db.recent_search_count(qn))
        except Exception:  # noqa: BLE001
            hit = (time.time(), 0)
        _popular[qn] = hit
        if len(_popular) > 2000:
            _popular.clear()
    return hit[1] >= 3


def cache_ttl_for(q: str, settings: dict) -> float:
    ttl = float(settings["cache_ttl"])
    pop = float(settings.get("popular_cache_ttl") or 0)
    return max(ttl, pop) if pop > ttl and is_popular(q) else ttl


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
        _host_hits.setdefault(host, deque()).append(time.time())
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


def explain(status: int | None = None, exc: Exception | None = None, prot: str | None = None) -> str:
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
        return f"blocat anti-bot ({status}, {prot})" if prot else f"blocat anti-bot ({status})"
    if status == 404:
        return "adresa de căutare nu există (404)"
    return f"HTTP {status}"


# Ce protectie anti-bot are magazinul. Doar ca sa stii de ce e blocat; nu incercam sa o ocolim.
PROTECTIONS = (
    ("Cloudflare", ("cf-ray", "cf-mitigated"), ("just a moment", "cf-chl", "challenge-platform", "cf-browser-verification")),
    ("AWS WAF", ("x-amzn-waf-action", "x-amzn-waf"), ("awswaf", "aws-waf-token", "captcha.awswaf")),
    ("DataDome", ("x-datadome", "x-dd-b"), ("captcha-delivery.com", "datadome")),
    ("Akamai", ("akamai-grn", "x-akamai-session-info"), ("_abck", "akamai", "reference&#32;&#35;")),
    ("Imperva", ("x-iinfo",), ("incapsula", "_incapsula_resource", "imperva")),
    ("PerimeterX", ("x-px",), ("perimeterx", "px-captcha", "_pxhd")),
)


def protection(status: int | None, headers=None, body: str = "") -> str | None:
    """Numele protectiei anti-bot care a raspuns (Cloudflare, AWS WAF, DataDome...), daca o recunoastem."""
    if status not in BLOCK_CODES and status not in (202, 503) and "captcha" not in body[:20000].lower():
        return None
    names = {k.lower() for k in (headers or {})}
    server = str((headers or {}).get("server", "")).lower()
    low = body[:20000].lower()
    for name, hdrs, marks in PROTECTIONS:
        if any(h in names for h in hdrs) or name.split()[0].lower() in server or any(m in low for m in marks):
            return name
    if "captcha" in low:
        return "captcha"
    return None


def diagnose(status: int, body: str, headers=None) -> str | None:
    """Ce fel de pagina am primit: captcha, protectie anti-bot, pagina goala..."""
    low = body[:20000].lower()
    prot = protection(status, headers, body)
    if prot == "Cloudflare" or "just a moment" in low or "cf-chl" in low:
        return "Cloudflare cere verificare de browser (anti-bot). Magazinul nu vrea cereri automate de la acest server"
    if prot == "captcha" or (prot is None and "captcha" in low):
        return "Magazinul cere captcha (trafic considerat automat)"
    if prot:
        return f"Protecție anti-bot {prot}. Magazinul nu vrea cereri automate de la acest server"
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
           "seconds": time.time() - t0, "items": [], "error": None,
           "hint": diagnose(r.status_code, body, r.headers), "protection": protection(r.status_code, r.headers, body)}
    title = re.search(r"<title[^>]*>(.*?)</title>", body[:50000], re.I | re.S)
    out["page_title"] = re.sub(r"\s+", " ", title.group(1)).strip()[:120] if title else None
    if r.status_code not in (200, 206):
        out["error"] = explain(r.status_code, prot=out["protection"])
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
        hit = cache_get(key, cache_ttl_for(q, settings))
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
    if hourly_left(host, settings) == 0:  # limita pe ora atinsa: nu mai intrebam magazinul, folosim ce avem
        stale = cache_get(key, settings["stale_ttl"])
        return {"items": stale[1] if stale else [], "seconds": 0.0, "source": "stale" if stale else "skipped",
                "error": f"limita de {int(settings['store_max_per_hour'])} cereri pe oră atinsă",
                "age": time.time() - stale[0] if stale else None}
    headers = JSON_HEADERS if is_json(store["platform"]) else HTML_HEADERS
    old = _cache.get(key)  # rezultate mai vechi: intrebam magazinul daca s-a schimbat ceva de atunci
    validators = old[2] if old and len(old) > 2 and time.time() - old[0] < settings["stale_ttl"] else {}
    if validators.get("etag"):
        headers = {**headers, "If-None-Match": validators["etag"]}
    if validators.get("last_modified"):
        headers = {**headers, "If-Modified-Since": validators["last_modified"]}
    attempts = 1 + max(0, int(settings["retries"]))
    t0 = time.time()
    error, cooldown_until, items, new_validators = None, None, None, {}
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
            if r.status_code == 304 and old:  # nu s-a schimbat nimic: refolosim rezultatele, fara descarcare
                cache_put(key, old[1], validators)
                db.record_store_result(store["id"], True, time.time() - t0, found=len(old[1]))
                return {"items": old[1], "error": None, "seconds": time.time() - t0, "source": "cache", "age": 0}
            if r.status_code in (200, 206):
                new_validators = {k: v for k, v in (("etag", r.headers.get("etag")),
                                                    ("last_modified", r.headers.get("last-modified"))) if v}
                try:  # parsarea pe un fir separat, ca sa nu blocheze celelalte magazine
                    items = await asyncio.to_thread(parse_store, store["platform"], r.text, str(r.url))
                    error = None
                except Exception as e:  # noqa: BLE001
                    error = explain(exc=e if isinstance(e, ValueError) else ValueError(str(e)))
                break
            error = explain(r.status_code, prot=protection(r.status_code, r.headers, r.text))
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
        cache_put(key, items, new_validators)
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


async def fetch_page(url: str, settings: dict, parser, timeout: float | None = None):
    """O pagina oarecare (ex: ofertele unui produs ShopMania), cu aceleasi reguli: cache, randul la site,
    limita pe ora. Intoarce ce scoate parserul sau None daca pagina nu s-a putut citi."""
    key = ("page", url)
    hit = cache_get(key, settings["cache_ttl"])
    if hit:
        return hit[1]
    host = urlparse(url).netloc
    if hourly_left(host, settings) == 0:
        return None
    sem = await _polite_slot(host, settings)
    try:
        r = await client().get(url, headers=HTML_HEADERS, timeout=timeout or float(settings["store_timeout"]))
    except Exception:  # noqa: BLE001
        return None
    finally:
        sem.release()
    if r.status_code != 200:
        return None
    try:
        items = await asyncio.to_thread(parser, r.text, str(r.url))
    except Exception:  # noqa: BLE001
        return None
    cache_put(key, items)
    return items
