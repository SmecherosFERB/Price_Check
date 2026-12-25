"""Polite requests to the stores, so we do not get limited or blocked.

- at most N simultaneous requests to the same site and a minimum pause between them
- retry only on temporary errors (timeout, 5xx), with growing waits
- on 403/429 the store is paused (Retry-After is honoured) instead of insisting; repeated blocks = longer pauses
- results are cached; if a store does not answer, we fall back on the last good results
- popular searches stay in the cache longer; on re-check we ask "did it change?" (ETag / 304)
- at most N requests per hour to the same site; over the limit we use what we already have
"""
import asyncio
import hashlib
import ipaddress
import re
import time
from collections import OrderedDict, deque
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import httpx

import db
from matching import norm
from stores import UA, __file__ as parser_file, build_url, is_json, parse_store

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
_host_hits: dict[str, deque] = {}     # site -> times of the requests in the last hour
_popular: dict[str, tuple] = {}       # search -> (when we checked, how many times it was searched in 24h)
_page_pause: dict[str, float] = {}    # site whose product/ad pages refused us -> when we may ask again
_inflight: dict = {}                  # same search in progress -> a single request to the store
EVENTS: deque = deque(maxlen=300)     # log for the admin: blocks, pauses, errors


def log_event(store: dict, kind: str, text: str):
    EVENTS.appendleft({"ts": time.time(), "store": store.get("name"), "kind": kind, "text": text})


MAX_PAGE = 12 * 1024 * 1024  # a results page is under 2 MB; without a limit, a wrong address could fill the memory


class TooLarge(httpx.HTTPError):
    pass


class _Capped(httpx.AsyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    async def __aiter__(self):
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > MAX_PAGE:
                raise TooLarge("the page is too large")
            yield chunk

    async def aclose(self):
        await self.stream.aclose()


def is_private(host: str) -> bool:
    try:
        return not ipaddress.ip_address(host.strip("[]")).is_global
    except ValueError:
        return host == "localhost" or host.endswith((".local", ".internal", ".lan"))


async def _check_response(r: httpx.Response):
    """No page may be endless, and a store may not send us to an address inside the user's own network."""
    if r.next_request is not None and is_private(r.next_request.url.host) and not is_private(r.request.url.host):
        raise httpx.ConnectError("redirected into the local network")
    if not r.request.extensions.get("large"):
        r.stream = _Capped(r.stream)


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(follow_redirects=True, event_hooks={"response": [_check_response]},
                                    limits=httpx.Limits(max_connections=80, max_keepalive_connections=30))
    return _client


NOTHING_TTL = 600  # OLX once answered a common search with an empty page: "nothing" is not believed for hours


def cache_get(key, max_age: float):
    hit = _cache.get(key)
    if hit and not hit[1] and key[0] != "page":
        max_age = min(max_age, NOTHING_TTL)
    if hit and time.time() - hit[0] < max_age:
        return hit
    return None


def cache_put(key, items, validators: dict | None = None):
    _cache[key] = (time.time(), items, validators or {})
    _cache.move_to_end(key)
    while len(_cache) > 3000:
        _cache.popitem(last=False)
    if key[0] != "page" and not key[0].startswith("_test:"):
        try:
            db.save_results(*key, *_cache[key])
        except Exception:  # noqa: BLE001 - a full disk must not stop a search
            pass


def load_cache(max_age: float):
    """At start: the results saved before the restart, so the stores are not all asked again."""
    with open(parser_file, "rb") as f:
        version = hashlib.sha1(f.read()).hexdigest()
    for key, ts, items, validators in db.saved_results(max_age, version):
        _cache[key] = (ts, items, validators)


def forget_store(store_id: str):
    """Its address or platform was changed: the results read the old way no longer count."""
    for key in [k for k in _cache if k[0] == store_id]:
        del _cache[key]
    db.clear_results(store_id)


def clear_cache():
    _cache.clear()
    db.clear_results()
    _page_pause.clear()


def hourly_left(host: str, settings: dict) -> int | None:
    """How many more requests we may make to this site in the current hour (None = no limit)."""
    limit = int(settings.get("store_max_per_hour") or 0)
    if limit <= 0:
        return None
    hits = _host_hits.setdefault(host, deque())
    while hits and hits[0] < time.time() - 3600:
        hits.popleft()
    return max(0, limit - len(hits))


def is_popular(q: str) -> bool:
    """Searched at least 3 times in the last 24h (we check the database at most once a minute)."""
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
    """Wait for our turn at the same site: simultaneous-request limit + minimum pause between requests."""
    limit = max(1, int(settings["per_host_concurrency"]))
    if _host_limit.get(host) != limit:  # the setting was changed from the admin
        _host_sem[host], _host_limit[host] = asyncio.Semaphore(limit), limit
    sem = _host_sem[host]
    await sem.acquire()
    lock = _host_lock.setdefault(host, asyncio.Lock())
    try:
        async with lock:
            wait = _host_last.get(host, 0) + float(settings["per_host_interval"]) - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
            _host_last[host] = time.time()
            _host_hits.setdefault(host, deque()).append(time.time())
    except BaseException:
        sem.release()  # cancelled while waiting: the place must not stay taken
        raise
    return sem


def _retry_after(resp: httpx.Response) -> float:
    """Seconds the store asks us to wait (0 = it did not say); at most one week."""
    h = resp.headers.get("retry-after")
    if not h:
        return 0.0
    try:
        wait = float(h)
    except ValueError:
        try:
            wait = parsedate_to_datetime(h).timestamp() - time.time()
        except (TypeError, ValueError):
            return 0.0
    return min(max(60.0, wait), 7 * 86400.0) if wait == wait else 0.0


def explain(status: int | None = None, exc: Exception | None = None, prot: str | None = None,
            blocked: bool = False) -> str:
    if exc is not None:
        if isinstance(exc, httpx.TimeoutException):
            return "timed out"
        if isinstance(exc, TooLarge):
            return "the page is too large"
        if isinstance(exc, httpx.ConnectError):
            return "cannot connect"
        if isinstance(exc, httpx.ProxyError):
            return "the server proxy refused the connection"
        if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
            return "connection dropped by the store"
        if isinstance(exc, httpx.TooManyRedirects):
            return "too many redirects"
        if isinstance(exc, ValueError):
            return "unrecognized response"
        return type(exc).__name__
    if status in BLOCK_CODES or blocked:
        return f"blocked by anti-bot ({status}, {prot})" if prot else f"blocked by anti-bot ({status})"
    if status == 404:
        return "search address not found (404)"
    return f"HTTP {status}"


# Which anti-bot protection the store uses. Only so you know why it is blocked; we never try to get around it.
PROTECTIONS = (
    ("Cloudflare", ("cf-ray", "cf-mitigated"), ("just a moment", "cf-chl", "challenge-platform", "cf-browser-verification")),
    ("AWS WAF", ("x-amzn-waf-action", "x-amzn-waf"), ("awswaf", "aws-waf-token", "captcha.awswaf")),
    ("DataDome", ("x-datadome", "x-dd-b"), ("captcha-delivery.com", "datadome")),
    ("Akamai", ("akamai-grn", "x-akamai-session-info"), ("_abck", "akamai", "reference&#32;&#35;")),
    ("Imperva", ("x-iinfo",), ("incapsula", "_incapsula_resource", "imperva")),
    ("PerimeterX", ("x-px",), ("perimeterx", "px-captcha", "_pxhd")),
)


def protection(status: int | None, headers=None, body: str = "") -> str | None:
    """Name of the anti-bot protection that answered (Cloudflare, AWS WAF, DataDome...), if we recognise it."""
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


_CHECK_TITLE = re.compile(r"<title[^>]*>[^<]*(just a moment|attention required|access denied|captcha|"
                          r"robot check|(?:not|are you) a robot|are you human|verify you are|security check|"
                          r"un moment,? v[aă] rog|[iî]nc[aă] pu[tțţ]in [sșş]i po[tțţ]i continua)", re.I)  # (the last one: CEL.ro)
_CHECK_MARKS = ("captcha-delivery.com", "awswaf", "px-captcha", "_incapsula_resource", "cf-chl")


def check_page(status: int, headers, body: str, items: bool = False) -> str | None:
    """A "prove you are human" page sent with a normal status (200/202/503) instead of results.
    Without this it would look like the store simply has no such product. Returns the protection name.
    items=True: the page has products too. CEL.ro puts its check over a list of unrelated products, whose prices
    are not an answer to the search, so there the title decides, if it starts with the message of the check."""
    if items:
        title = _CHECK_TITLE.search(body[:20000])
        starts = title and re.fullmatch(r"<title[^>]*>\s*", body[:20000][title.start():title.start(1)], re.I)
        return protection(403, headers, body) or "browser check" if starts else None
    if (headers or {}).get("cf-mitigated") or (headers or {}).get("x-amzn-waf-action") or \
            _CHECK_TITLE.search(body[:20000]) or \
            (len(body) < 20000 and any(m in body.lower() for m in _CHECK_MARKS)):
        return protection(403, headers, body) or "browser check"
    return None


def diagnose(status: int, body: str, headers=None) -> str | None:
    """What kind of page we got: captcha, anti-bot protection, empty page..."""
    low = body[:20000].lower()
    prot = protection(status, headers, body)
    if prot == "Cloudflare" or "just a moment" in low or "cf-chl" in low:
        return "Cloudflare asks for a browser check (anti-bot). The store does not accept automated requests from this server"
    if prot == "captcha" or (prot is None and "captcha" in low):
        return "The store asks for a captcha (traffic considered automated)"
    if prot:
        return f"{prot} anti-bot protection. The store does not accept automated requests from this server"
    if status == 200 and len(body) < 2000:
        return "The page received is almost empty (probably loaded with JavaScript)"
    return None


async def probe(store: dict, q: str, settings: dict) -> dict:
    """For the admin Test button: a direct request, with everything needed for diagnosis."""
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
    if r.status_code in (200, 206):
        try:
            out["items"] = await asyncio.to_thread(parse_store, store["platform"], body, str(r.url))
        except Exception as e:  # noqa: BLE001
            out["error"] = explain(exc=ValueError(str(e)))
    else:
        out["error"] = explain(r.status_code, prot=out["protection"])
    asked = None if r.status_code in BLOCK_CODES else check_page(r.status_code, r.headers, body, bool(out["items"]))
    if asked:
        out["items"] = []
        out["error"], out["protection"] = explain(r.status_code, prot=asked, blocked=True), asked
        out["hint"] = out["hint"] or diagnose(403, body, r.headers)
    db.record_store_result(store["id"], out["error"] is None, out["seconds"], found=len(out["items"]),
                           error=out["error"], streak_limit=10 ** 6)  # a manual test never pauses the store
    return out


async def fetch(store: dict, q: str, settings: dict, use_cache: bool = True, respect_cooldown: bool = True) -> dict:
    """Returns {items, error, seconds, source: live|cache|stale|skipped}.

    Two identical searches running at the same time share the same request to the store."""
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
        until = db.local_time(store["cooldown_until"], "%H:%M")
        return {"items": stale[1] if stale else [], "seconds": 0.0, "source": "stale" if stale else "skipped",
                "error": f"paused until {until} ({store.get('last_error') or 'repeated errors'})",
                "age": time.time() - stale[0] if stale else None}

    url = build_url(store["search_url"], q)
    host = urlparse(url).netloc
    if hourly_left(host, settings) == 0:  # hourly limit reached: we stop asking the store and use what we have
        stale = cache_get(key, settings["stale_ttl"])
        return {"items": stale[1] if stale else [], "seconds": 0.0, "source": "stale" if stale else "skipped",
                "error": f"hourly limit of {int(settings['store_max_per_hour'])} requests reached",
                "age": time.time() - stale[0] if stale else None}
    headers = JSON_HEADERS if is_json(store["platform"]) else HTML_HEADERS
    old = _cache.get(key)  # older results: we ask the store whether anything changed since
    validators = old[2] if old and len(old) > 2 and time.time() - old[0] < settings["stale_ttl"] else {}
    if validators.get("etag"):
        headers = {**headers, "If-None-Match": validators["etag"]}
    if validators.get("last_modified"):
        headers = {**headers, "If-Modified-Since": validators["last_modified"]}
    attempts = 1 + max(0, int(settings["retries"]))
    t0 = time.time()
    error, blocked, wait, items, new_validators = None, False, 0.0, None, {}
    for attempt in range(attempts):
        sem = await _polite_slot(host, settings)
        r, timed_out = None, False
        try:
            r = await client().get(url, headers=headers, timeout=float(settings["store_timeout"]))
        except httpx.TimeoutException as e:
            error, timed_out = explain(exc=e), True
        except Exception as e:  # noqa: BLE001 - dropped connection, proxy etc.
            error = explain(exc=e)
        finally:
            sem.release()
        if timed_out:
            break  # after a timeout we do not retry: we would lose the whole search time
        if r is not None:
            if r.status_code == 304 and old:  # nothing changed: reuse the results, no download
                cache_put(key, old[1], validators)
                db.record_store_result(store["id"], True, time.time() - t0, found=len(old[1]))
                return {"items": old[1], "error": None, "seconds": time.time() - t0, "source": "cache", "age": 0}
            if r.status_code in (200, 206):
                new_validators = {k: v for k, v in (("etag", r.headers.get("etag")),
                                                    ("last_modified", r.headers.get("last-modified"))) if v}
                try:  # parse on a separate thread, so the other stores are not blocked
                    items = await asyncio.to_thread(parse_store, store["platform"], r.text, str(r.url))
                    error = None
                except Exception as e:  # noqa: BLE001
                    error = explain(exc=e if isinstance(e, ValueError) else ValueError(str(e)))
            else:
                error = explain(r.status_code, prot=protection(r.status_code, r.headers, r.text))
            asked = None if r.status_code in BLOCK_CODES else check_page(r.status_code, r.headers, r.text, bool(items))
            if asked:
                error, items = explain(r.status_code, prot=asked, blocked=True), None
            if asked or r.status_code in BLOCK_CODES:  # we do not insist: the store is paused
                blocked, wait = True, _retry_after(r)
                break
            if r.status_code in (200, 206):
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

    db.record_store_result(store["id"], False, seconds, error=error, blocked=blocked, wait=wait,
                           streak_limit=int(settings["failures_before_cooldown"]),
                           cooldown_seconds=settings["cooldown_minutes"] * 60,
                           cooldown_max=settings["cooldown_max_minutes"] * 60)
    after = db.store(store["id"]) or {}
    if (after.get("cooldown_until") or 0) > time.time():
        until = db.local_time(after["cooldown_until"], "%H:%M")
        log_event(store, "pause", f"{error} → paused until {until}")
    else:
        log_event(store, "error", f"{error} (search: {q})")
    stale = cache_get(key, settings["stale_ttl"])
    if stale:
        return {"items": stale[1], "error": error, "seconds": seconds, "source": "stale", "age": time.time() - stale[0]}
    return {"items": [], "error": error, "seconds": seconds, "source": "live", "blocked": blocked}


async def _get_checked(url: str, allow, timeout: float) -> httpx.Response | None:
    """GET that follows redirects one by one, so a page can never send us to a site outside `allow`."""
    for _ in range(6):
        if allow is not None and not allow(url):
            return None
        r = await client().get(url, headers=HTML_HEADERS, timeout=timeout, follow_redirects=False)
        if r.next_request is None:
            return r
        url = str(r.next_request.url)
    return None


async def read_page(url: str, settings: dict, parser, timeout: float | None = None, allow=None) -> tuple:
    """Any page (e.g. the offers of a ShopMania product), with the same rules: cache, turn at the site,
    hourly limit, pause after a block. Returns (what the parser produces, None) or (None, why not)."""
    key = ("page", url)
    hit = cache_get(key, settings["cache_ttl"])
    if hit:
        return hit[1], None
    if key in _inflight:
        return await asyncio.shield(_inflight[key])
    task = asyncio.ensure_future(_read_page(key, url, settings, parser, timeout, allow))
    _inflight[key] = task
    task.add_done_callback(lambda _t: _inflight.pop(key, None))
    return await asyncio.shield(task)


async def _read_page(key, url: str, settings: dict, parser, timeout: float | None, allow) -> tuple:
    host = urlparse(url).netloc
    if _page_pause.get(host, 0) > time.time():
        return None, f"paused until {db.local_time(_page_pause[host], '%H:%M')} (the site refused our last request)"
    if hourly_left(host, settings) == 0:
        return None, f"hourly limit of {int(settings['store_max_per_hour'])} requests reached"
    sem = await _polite_slot(host, settings)
    try:
        r = await _get_checked(url, allow, timeout or float(settings["store_timeout"]))
    except Exception as e:  # noqa: BLE001
        return None, explain(exc=e)
    finally:
        sem.release()
    if r is None:
        return None, "the page leads to another site"
    asked = check_page(r.status_code, r.headers, r.text) if r.status_code not in BLOCK_CODES else None
    if asked or r.status_code in BLOCK_CODES:
        _page_pause[host] = time.time() + max(_retry_after(r), settings["cooldown_minutes"] * 60)
        error = explain(r.status_code, prot=asked or protection(r.status_code, r.headers, r.text), blocked=True)
        log_event({"name": host}, "pause", f"page: {error} → paused until {db.local_time(_page_pause[host], '%H:%M')}")
        return None, error
    if r.status_code != 200:
        return None, "the page no longer exists (404)" if r.status_code in (404, 410) else explain(r.status_code)
    try:
        items = await asyncio.to_thread(parser, r.text, str(r.url))
    except Exception:  # noqa: BLE001
        return None, "unrecognized response"
    cache_put(key, items)
    return items, None


async def fetch_page(url: str, settings: dict, parser, timeout: float | None = None, allow=None):
    """read_page when only the result matters: None if the page could not be read."""
    return (await read_page(url, settings, parser, timeout, allow))[0]
