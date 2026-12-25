"""PretRadar - searches for a product in Romanian online stores and shows the cheapest offers."""
import asyncio
import gzip
import hashlib
import json
import math
import os
import random
import re
import statistics
import time
import unicodedata
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl, quote_plus, urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

import barcodes
import basket
import db
import detect
import feeds
import models
import fetcher
import fx
import topics
import twins
from links import IS_LINK, name_from_link
from limits import limit_reason, outside, split_limits, with_limits
from matching import (COLOR_OF, clean_query, complete, correct_query, did_you_mean, fallback_queries, full_names, is_accessory, is_out_of_stock, other_name,
                      is_refurbished, lists_models, missing_group, model_name, names_a_model, often_copied, norm, parse_price, searched_accessory, rank_suggestions, reject_reason,
                      relaxed_query, relevance, is_code, variant_tags, word_set)
from units import add_unit_prices
from stores import (page_for_people, BUILTIN_STORES, FIXED_TEMPLATES, FX_RON, PLATFORMS, SUGGESTED_STORES, host_of, parse_ad_description,
                    parse_shopmania, parse_shopmania_offers, stock_en)

HERE = os.path.dirname(os.path.abspath(__file__))
REASON_ORDER = {"over per-store limit": 0, "other color": 0, "other size": 0, "refurbished / used": 1, "accessory": 2, "other model": 3,
                "duplicate": 4, "blocked word": 5, "out of stock": 1, "wanted-to-buy ad": 6,
                "outside your price range": 0, "excluded word": 1, "hidden by you": 1, "broken / for parts": 6, "not original": 6, "computer that contains it": 2,
                "comes with another product": 2}

app = FastAPI(title="PretRadar", docs_url=None, redoc_url=None)


def _code_version() -> str:
    """Code fingerprint (first 7 characters): changes on every update from Dockge."""
    h = hashlib.sha1()
    base = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(os.listdir(base)):
        if name.endswith((".py", ".html")):
            with open(os.path.join(base, name), "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:7]


VERSION = _code_version()
STARTED = time.time()
_hits: dict[str, list[float]] = {}


def rate_limited(ip: str, per_minute: int) -> bool:
    """Simple per-IP limit on searches, so the server cannot be abused."""
    if per_minute <= 0:
        return False
    now = time.time()
    hits = [t for t in _hits.get(ip, []) if now - t < 60]
    limited = len(hits) >= per_minute
    if not limited:
        hits.append(now)
    _hits[ip] = hits
    if len(_hits) > 5000:
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            _hits.pop(k, None)
    return limited


security = HTTPBasic(realm="PretRadar admin", auto_error=False)


@asynccontextmanager
async def lifespan(_app):
    db.seed_stores(BUILTIN_STORES, FIXED_TEMPLATES)
    db.forget_wrong_prices()
    fx.load()
    fetcher.load_cache(float(db.settings()["stale_ttl"]))
    tasks = [asyncio.create_task(watch_loop()), asyncio.create_task(fx_loop()), asyncio.create_task(feeds.loop())]
    yield
    for t in tasks:
        t.cancel()


app.router.lifespan_context = lifespan


# the pages use only their own code; product images come from any store
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src * data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def from_another_site(request: Request) -> bool:
    """A page on another site must not change settings or delete stores through your browser (there is no password)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    site = request.headers.get("sec-fetch-site")
    if site:
        return site == "cross-site"
    origin = request.headers.get("origin")
    if not origin:  # not a browser (curl, scripts)
        return False
    hosts = {request.headers.get("host", ""), *request.headers.get("x-forwarded-host", "").replace(" ", "").split(",")}
    return urlparse(origin).hostname not in {urlparse("//" + h).hostname for h in hosts if h}


@app.exception_handler(RequestValidationError)
async def wrong_request(request: Request, exc: RequestValidationError):
    """One readable sentence for the page (the default answer is a list, and fails on numbers like Infinity)."""
    e = (exc.errors() or [{}])[0]
    where = ".".join(str(p) for p in e.get("loc", ())[1:])
    return JSONResponse({"detail": f"Wrong request{f' ({where})' if where else ''}: {e.get('msg', 'not understood')}"[:300]}, status_code=422)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if from_another_site(request):
        return JSONResponse({"detail": "This request came from another site."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api/admin") or request.url.path == "/admin":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# "hd9880/90": many stores find nothing with the slash; "hd9880" finds it, and what is shown is still checked with the whole code
VARIANT_OF_CODE = re.compile(r"\b((?=[a-z-]*\d{3})[a-z]{1,4}-?\d{3,}[a-z]{0,4})/[a-z0-9]{1,4}\b", re.I)


async def fetch_store(s: dict, q: str, settings: dict, use_cache: bool = True) -> dict:
    """Search one store; if the full text finds nothing, retry with shorter variants (at most 2)."""
    q = topics.for_store(s, q)

    async def ask(text: str) -> dict:  # a store with a product list is searched there, not on its site
        text = PLATFORMS.get(s.get("platform"), {}).get("ask", str)(VARIANT_OF_CODE.sub(r"\1", text))
        return await feeds.answer(s, text) or await fetcher.fetch(s, text, settings, use_cache=use_cache)
    res = await ask(q)
    if not settings.get("relaxed_retry", True):
        return res
    other = other_name(q) if s.get("kind") != "sh" and not res.get("error") and not twins.codes(q.upper()) else None
    if other and not any(reject_reason(i["title"], q, False) is None for i in res.get("items") or []):
        again = await ask(other)  # "bormasina" here is "masina de gaurit" there
        if again.get("items"):
            return {**again, "relaxed": other, "seconds": round(res.get("seconds", 0) + again.get("seconds", 0), 2),
                    "items": (res.get("items") or []) + again["items"]}
    seconds = res.get("seconds", 0)
    for short in fallback_queries(q, 1 if other else 2):  # never more than two extra requests to a store
        if res.get("items") or res.get("error") or res.get("source") not in ("live", "cache", "list"):
            break
        again = await ask(short)
        seconds += again.get("seconds", 0)
        if again.get("items"):
            again["relaxed"] = short
            again["seconds"] = round(seconds, 2)
            return again
        res = again if not again.get("error") else res
    return res


def merchant_key(name: str) -> str:
    """"eMAG.ro", "www.emag.ro", "eMAG" -> "emag"; "PC Garage" / "pcgarage.ro" -> "pcgarage"."""
    s = (name or "").lower().strip()
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s).split("/")[0]
    s = re.sub(r"\.(ro|com|eu|net|shop)\b", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


async def comparator_fallback(q: str, results: dict, chosen: list[dict], settings: dict, deadline: float):
    """Stores that did not answer (blocked, paused, slow) get their prices from ShopMania instead.

    1) ShopMania products sold by a single store name that store directly;
    2) for the first matching products with several offers we open the offers page (at most N pages).
    Offers found this way are marked "via ShopMania"; the link goes to the product's ShopMania page."""
    if not settings.get("comparator_fallback", True):
        return
    by_id = {s["id"]: s for s in chosen}
    missing = {sid: by_id[sid] for sid, r in results.items()
               if sid in by_id and not r.get("items") and r.get("error")
               and not by_id[sid].get("comparator") and by_id[sid].get("kind") != "sh"}
    sm_ids = [sid for sid in results if by_id.get(sid, {}).get("platform") == "shopmania"]
    if not missing or not sm_ids:
        return
    want = {}
    for st in missing.values():
        want[merchant_key(st["name"])] = st
        want[merchant_key(st.get("homepage") or st["search_url"])] = st
    want.pop("", None)
    extra_acc, blocked = word_set(settings["extra_accessory_words"]), word_set(settings["blocked_words"])
    ok = lambda title: reject_reason(title, q, False, extra_acc, blocked) is None  # noqa: E731
    found: dict[str, list] = {}

    def add(st, item):
        found.setdefault(st["id"], []).append({**item, "store": st["name"], "store_id": st["id"],
                                               "color": st["color"], "via": "ShopMania", "seller": None,
                                               "price_from": False})

    matching = [it for sid in sm_ids for it in results[sid].get("items") or [] if ok(it["title"])]
    for it in matching:  # 1) a single-store offer: ShopMania says which store
        st = want.get(merchant_key(it.get("seller") or "")) if not it.get("price_from") else None
        if st:
            add(st, {k: it.get(k) for k in ("title", "price", "url", "image", "stock")})
    pages = sorted((it for it in matching if it.get("price_from") and re.search(r"shopmania\.ro/.+/p-", it["url"])),
                   key=lambda it: -relevance(it["title"], q))[:int(settings.get("comparator_fallback_pages") or 0)]
    left = deadline - time.time()
    if pages and left > 1.5:  # 2) the offers pages, only if there is time left
        lists = await asyncio.gather(*(fetcher.fetch_page(it["url"], settings, parse_shopmania_offers,
                                                          timeout=min(float(settings["store_timeout"]), left))
                                       for it in pages))
        for it, offers in zip(pages, lists):
            for o in offers or []:
                st = want.get(merchant_key(o.get("store") or ""))
                if st and ok(o["title"]):
                    add(st, {"title": o["title"], "price": o["price"], "url": it["url"], "image": it.get("image"),
                             "stock": o.get("stock")})
    for sid, items in found.items():
        seen, uniq = set(), []
        for i in sorted(items, key=lambda i: i["price"]):
            k = (norm(i["title"]), i["price"])
            if k not in seen:
                seen.add(k)
                uniq.append(i)
        results[sid] = {**results[sid], "items": uniq, "source": "comparator", "via": "ShopMania"}


async def run_search(q: str, opts: dict, settings: dict, store_ids: set | None = None,
                     sh_ids: set | None = None) -> dict:
    """Full search (no streaming), used by watched products."""
    chosen = choose_stores(",".join(store_ids or []), bool(opts.get("sh")), ",".join(sh_ids or []),
                           opts.get("shops") is not False)
    chosen, _ = topics.split(chosen, q)
    opts = {**opts, "chosen": chosen, "sh_ids": {s["id"] for s in chosen if s.get("kind") == "sh"}}
    names = {s["id"]: s["name"] for s in chosen}

    async def one(s):
        try:
            return await fetch_store(s, q, settings)
        except Exception as e:  # noqa: BLE001 - one broken store must not stop the check of a price
            fetcher.log_event(s, "error", f"internal error: {type(e).__name__}: {e}")
            return {"items": [], "error": f"internal error ({type(e).__name__})", "seconds": 0, "source": "live"}
    res = await asyncio.gather(*(one(s) for s in chosen))
    results = {s["id"]: r for s, r in zip(chosen, res)}
    await comparator_fallback(q, results, chosen, settings, time.time() + float(settings["store_timeout"]))
    data = aggregate(q, results, opts, settings, names)
    data.pop("_all_titles", None)
    return data


NOTIFY_RETRY = 5  # seconds before the second and last attempt


def norm_header(text: str) -> str:
    """HTTP headers take only plain characters on one line: "Căști" -> "Casti"."""
    return " ".join(unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().split())


async def notify(settings: dict, title: str, message: str, url: str | None = None):
    """Send a notification: ntfy (plain text), Discord, Telegram and Gotify (JSON) or any webhook (text)."""
    target = (settings.get("notify_url") or "").strip()
    if not target.startswith("http"):
        return False
    if "discord.com/api/webhooks" in target or "discordapp.com/api/webhooks" in target:
        what = {"json": {"content": f"**{title}**\n{message}\n{url or ''}", "allowed_mentions": {"parse": []}}}
    elif "api.telegram.org/bot" in target:  # .../bot<token>/sendMessage?chat_id=<id>
        target, _, args = target.partition("?")
        what = {"json": {**dict(parse_qsl(args)), "text": f"{title}\n{message}" + (f"\n{url}" if url and url not in message else "")}}
    elif urlparse(target).path.endswith("/message") and "token=" in target:  # Gotify
        what = {"json": {"title": title, "message": message, "priority": 5,
                         **({"extras": {"client::notification": {"click": {"url": url}}}} if url else {})}}
    else:
        headers = {"Title": norm_header(title), "Tags": "moneybag"}
        if url:
            headers["Click"] = norm_header(url)
        what = {"content": message.encode(), "headers": headers}
    problem = ""
    for attempt in range(2):
        try:
            r = await fetcher.client().post(target, timeout=10, **what)
            if r.status_code < 400:
                return True
            problem = f"the server answered {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break  # a wrong address stays wrong
        except Exception as e:  # noqa: BLE001
            problem = fetcher.explain(exc=e)
        if not attempt:
            await asyncio.sleep(NOTIFY_RETRY)
    fetcher.log_event({"name": "Notifications"}, "error", f"could not be sent: {problem}")
    return False


def watch_opts(o) -> dict:
    """The options kept with a watched product, whatever was sent: one wrong value would break every later check."""
    o = o if isinstance(o, dict) else {}
    ids = {k: [i for i in o[k] if isinstance(i, str)][:200] for k in ("stores", "sh_stores") if isinstance(o.get(k), list)}
    flags = {k: bool(o[k]) for k in ("accessories", "refurb", "sh", "shops", "new_ads", "target_new") if o.get(k) is not None}
    try:
        per_store = {"per_store": int(o["per_store"])} if o.get("per_store") is not None else {}
    except (TypeError, ValueError, OverflowError):
        per_store = {}
    return {**ids, **flags, **per_store}


def ad_key(url: str) -> str:
    """The address of an ad without the part that says how it was found (it changes from one search to the next)."""
    return re.sub(r"[?&](?:search_)?reason=[^&#]*", "", url.split("#")[0])


async def tell_new_ads(w: dict, data: dict, settings: dict, told: str | None):
    """Second-hand ads never seen before for a watched product; with a target price, only those at or below it."""
    target = w.get("target")
    ads = [a for a in data["_ads"] if not target or a["price"] <= target]
    answered = {s["id"] for s in data["stores"] if s.get("sh") and not s["error"]}
    news = sorted((a for a in db.new_ads(w["id"], ads, answered) if a["url"] != told), key=lambda a: a["price"])
    if not news:
        return
    lines = [f"{a['price']:.2f} RON, {a['store']}: {a['title']}\n{a['url']}" for a in news[:5]]
    if len(news) > 5:
        lines.append(f"and {len(news) - 5} more")
    await notify(settings, f"PretRadar: {len(news)} new ad{'s' if len(news) > 1 else ''} for {w['q']}", "\n".join(lines), news[0]["url"])


async def refresh_watch(w: dict, settings: dict):
    data, told = await check_price(w, settings)
    o = watch_opts(w["opts"])
    if o.get("sh") and o.get("shops") is not False:
        await follow_stores(w, data, settings, told)
    if o.get("new_ads") and o.get("sh"):
        await tell_new_ads(w, data, settings, told)


def target_is_for_new(w: dict) -> bool:
    """The target is about the new product in stores: a used one is below it from the first day."""
    o = watch_opts(w["opts"])
    return bool(o.get("target_new") and o.get("sh") and o.get("shops") is not False)


def target_reached(w: dict) -> bool:
    price = ((w.get("split") or {}).get("shop") or {}).get("price") if target_is_for_new(w) else w.get("best")
    return bool(w.get("target") and price and price <= w["target"] and w.get("offers") != 0)


async def follow_stores(w: dict, data: dict, settings: dict, told: str | None):
    """With second hand on, an ad is nearly always the cheapest: a drop of the new product in stores would go unseen."""
    stores = {o["url"]: o["store"] for o in data["offers"]}
    old = (w.get("split") or {}).get("shop") or {}
    split = {k: {"price": b["price"], "url": b["url"], "store": stores.get(b["url"], "")} for k, b in (data.get("best") or {}).items()}
    new = split.get("shop")
    if not new:
        if old:
            split["shop"] = old  # no store has it now, or none answered: the last known price stays the reference
        db.set_split(w["id"], split)
        return
    silent = {s["store"] for s in data["stores"] if s["error"] and not s["found"]}
    said = old.get("said")  # the price already told: a store that misses one check and comes back is not a new drop
    if said and new["price"] > said * 1.01 and old.get("store") not in silent:
        said = None
    drop = old and (old["price"] - new["price"]) / old["price"] * 100 >= max(0.1, float(settings["notify_drop_percent"]))
    target = w.get("target") if target_is_for_new(w) else None
    hit = target and new["price"] <= target and not (old and old["price"] <= target)
    if (drop or hit) and new["url"] != told and not (said and new["price"] >= said * 0.999):
        said = new["price"]
        await notify(settings, f"PretRadar: {w['q']}", f"{w['q']}, new in stores: {new['price']:.2f} RON at {new['store']} "
                     + (f"(reached your target of {target:.2f} RON)." if hit else f"(dropped from {old['price']:.2f} RON)."), new["url"])
    if said:
        new["said"] = said
    db.set_split(w["id"], split)


async def check_price(w: dict, settings: dict) -> tuple[dict, str | None]:
    """Search again and record the price; also returns the address of the offer a notification was sent for."""
    o = watch_opts(w["opts"])
    opts = parse_opts(5, o.get("per_store"), o.get("accessories"), o.get("refurb"), True, settings)
    q, limits = split_limits(w["q"])
    data = await run_search(q, {**opts, "limits": limits, "sh": bool(o.get("sh")), "shops": o.get("shops")}, settings, set(o.get("stores") or []),
                            set(o.get("sh_stores") or []))
    record_best(q, data, opts)
    best = next((x for x in data["offers"] if x["url"] == data["best_url"]), None)
    old = w.get("best")
    # stores that did not answer: "no offers" then says nothing about the product
    silent = [s["store"] for s in data["stores"] if s["error"] and not s["found"]]
    known = data["total"] > 0 or (w.get("best_store") not in silent and len(silent) * 2 < max(1, len(data["stores"])))
    db.update_watch(w["id"], best, data["total"] if known else None, ", ".join(silent))
    if not best:
        return data, None
    db.record_prices([o for o in data["offers"] if not o.get("price_from") and not o.get("via") and (o is best or not o.get("suspect"))])
    price, target, notified = best["price"], None if target_is_for_new(w) else w.get("target"), w.get("notified")
    if notified and price > notified * 1.01 and w.get("best_store") not in silent:
        notified = None  # the price really went up, so the next drop is news again
        db.watch_notified(w["id"], None)
    hit_now = target and price <= target and not (old is not None and old <= target)
    drop = old and price < old and (old - price) / old * 100 >= float(settings["notify_drop_percent"])
    back = bool(w.get("last_run")) and w.get("offers") == 0  # at the previous check it was in stock nowhere
    # the cheapest store can be missing at one check and back at the next: the same price is not a new drop
    if notified and price >= notified * 0.999 and not back:
        return data, None
    if hit_now or drop or back:
        db.watch_notified(w["id"], price)
        why = (f"reached your target of {target:.2f} RON" if hit_now else
               f"dropped from {old:.2f} RON" if drop else "is available again")
        await notify(settings, f"PretRadar: {w['q']}",
                     f"{w['q']}: {price:.2f} RON at {best['store']} ({why}).", best["url"])
        return data, best["url"]
    return data, None


def local_hour() -> int:
    """Current hour in Romania (a Docker server is usually on UTC)."""
    return int(db.local_time(fmt="%H"))


async def fx_loop():
    while True:
        await fx.refresh(fetcher.client())
        await asyncio.sleep(3600)


def daily_summary(watches: list[dict], now: float) -> str:
    """One line for each watched product: the best price and how it moved since the day before."""
    lines = []
    for w in watches:
        if w.get("best") is None or not w.get("last_run"):
            lines.append(f"{w['q']}: no offer yet")
            continue
        before = next((p["best"] for p in reversed(w["points"]) if p["ts"] <= now - 20 * 3600), None)
        change = w["best"] - before if before else 0
        lines.append(f"{w['q']}: " + (f"{w['best']:.2f} RON at {w['best_store']}" if w.get("offers") != 0 else f"not on sale now (last {w['best']:.2f} RON)")
                     + (f" ({'down' if change < 0 else 'up'} {abs(change):.2f})" if abs(change) >= 0.01 else "")
                     + (" - target reached" if target_reached(w) else ""))
    return "\n".join(lines[:40] + ([f"and {len(lines) - 40} more"] if len(lines) > 40 else []))


async def send_summary(settings: dict):
    """Once a day, at the chosen hour."""
    today = db.local_time()
    if settings["summary_hour"] != local_hour() or not settings.get("notify_url") or db.get_value("summary_sent") == today:
        return
    watches = db.watches()
    if watches:
        db.set_value("summary_sent", today)  # before sending: a failed message is not repeated all hour long
        await notify(settings, "PretRadar: your watched products", daily_summary(watches, time.time()))


async def watch_loop():
    """In the background: re-check watched products one at a time, with pauses (polite to the stores)."""
    await asyncio.sleep(30)
    while True:
        try:
            daily_backup()
        except Exception as e:  # noqa: BLE001 - a full disk must not stop the price checks
            fetcher.log_event({"name": "Daily backup"}, "error", f"{type(e).__name__}: {e}")
        try:
            settings = db.settings()
            hours = float(settings["watch_interval_hours"])
            db.cleanup(int(settings["keep_history_days"]))
            await send_summary(settings)
            if hours > 0 and db.hour_allowed(settings.get("watch_hours", ""), local_hour()):
                for w in db.watches():
                    if time.time() - (w["last_run"] or 0) >= hours * 3600:
                        try:
                            await refresh_watch(w, settings)
                        except Exception as e:  # noqa: BLE001 - one broken product must not hold back the others
                            db.x("UPDATE watches SET last_run=? WHERE id=?", (time.time(), w["id"]))
                            fetcher.log_event({"name": "Watched products"}, "error", f"{w['q']}: {type(e).__name__}: {e}")
                        await asyncio.sleep(random.uniform(20, 60))  # spaced out, not in a burst
        except Exception:  # noqa: BLE001 - the loop must never stop
            pass
        await asyncio.sleep(300)


_failed_logins: dict[str, list[float]] = {}
LOGIN_MAX_FAILS, LOGIN_WINDOW = 10, 600


def auth_enabled() -> bool:
    """The admin is open by default (the app runs on a private server). A password is required only with ADMIN_AUTH=on."""
    return os.getenv("ADMIN_AUTH", "off").strip().lower() in ("1", "on", "true", "yes", "da")


def require_admin(request: Request, cred: HTTPBasicCredentials | None = Depends(security)):
    if not auth_enabled():
        return True
    ip = request.client.host if request.client else "?"
    now = time.time()
    fails = [t for t in _failed_logins.get(ip, []) if now - t < LOGIN_WINDOW]
    if len(fails) >= LOGIN_MAX_FAILS:
        wait = int(LOGIN_WINDOW - (now - fails[0])) // 60 + 1
        raise HTTPException(429, f"Too many wrong passwords. Try again in {wait} min.")
    if cred is None or not db.check_admin_password(cred.password):
        fails.append(now)
        _failed_logins[ip] = fails
        fetcher.log_event({"name": "Admin"}, "warn", f"wrong password from {ip} ({len(fails)}/{LOGIN_MAX_FAILS})")
        time.sleep(0.5)
        raise HTTPException(401, "Wrong password", headers={"WWW-Authenticate": 'Basic realm="PretRadar admin"'})
    _failed_logins.pop(ip, None)
    return True


# ---------- search ----------

HIDDEN_KEYS = ("title", "url", "price", "store", "store_id", "reason", "missing")


def aggregate(q: str, results: dict, opts: dict, settings: dict, store_names: dict, final: bool = True) -> dict:
    """Raw store results -> filtered, sorted offers without duplicates."""
    extra_acc = word_set(settings["extra_accessory_words"])
    blocked = word_set(settings["blocked_words"])
    limits = opts.get("limits") or {}
    by_user = db.hidden_urls(norm(q))
    offers, hidden, all_titles, status = [], [], [], []
    sh_ids = opts.get("sh_ids") or set()
    asked = {s["id"]: topics.for_store(s, q) for s in opts.get("chosen") or ()}
    pages = {s["id"]: (s["search_url"], VARIANT_OF_CODE.sub(r"\1", q), s.get("homepage")) for s in opts.get("chosen") or ()}
    for sid, res in results.items():
        matched = 0
        is_sh = sid in sh_ids
        for raw in res["items"]:
            it = dict(raw)
            if not is_sh:  # ad titles stay out of autocomplete (anyone can write them)
                all_titles.append(it["title"])
            it["sh"] = is_sh
            if is_sh:
                it["url"] = ad_key(it["url"])  # one ad = one address, or hiding it and "New ad" would not hold
            it["refurbished"] = it.get("condition") == "second-hand" or is_refurbished(it["title"], q)
            it["out_of_stock"] = is_out_of_stock(it.get("stock"))
            it["stock"] = stock_en(it.get("stock"))
            reason = reject_reason(it["title"], asked.get(sid, q), opts["accessories"], extra_acc, blocked) or ("other model" if not is_sh and topics.is_a_book(it["title"], q) else None)
            if reason is None:
                reason = "hidden by you" if it["url"] in by_user else limit_reason(it["title"], limits)
            if reason is None and is_sh:
                reason = sh_reject_reason(it["title"], it.get("url"))
            if reason is None and it["refurbished"] and not opts["refurb"] and not is_sh:
                reason = "refurbished / used"
            if reason is None and it["out_of_stock"] and opts["in_stock"]:
                reason = "out of stock"
            if reason:
                extra = {"missing": missing_group(it["title"], q)} if reason == "other model" else {}
                hidden.append({**it, "reason": reason, **extra})
            else:
                it["score"] = relevance(it["title"], asked.get(sid, q))
                offers.append(it)
                matched += 1
        status.append({"id": sid, "store": store_names.get(sid, sid), "found": len(res["items"]),
                       "matched": matched, "error": res.get("error"), "seconds": round(res.get("seconds") or 0, 1),
                       "source": res.get("source"), "age": round(res["age"]) if res.get("age") else None,
                       "open": page_for_people(*pages[sid]) if res.get("error") and not res["items"] and sid in pages else None,
                       "relaxed": res.get("relaxed"), "via": res.get("via"), "sh": is_sh})

    # the suspect price is computed before de-duplication, so the credible offer is kept for the same title
    # (second-hand ads are naturally cheaper, so they stay out of this median)
    ref = sorted({(o["url"], o["price"]) for o in offers
                  if not o["out_of_stock"] and not o.get("price_from") and not o["sh"]})
    med = statistics.median([p for _, p in ref]) if len(ref) >= 3 else None
    # second-hand ads are compared with each other: an "iPhone 13 case" at 80 RON among 1000 RON phones
    sh_ref = sorted({(o["url"], o["price"]) for o in offers if o["sh"]})
    sh_med = statistics.median([p for _, p in sh_ref]) if len(sh_ref) >= 4 else None
    ratio = float(settings["suspect_ratio"])
    if not names_a_model(q):  # "lego technic": many products with many prices, so a cheap one is not suspicious
        ratio *= 0.5 if "parfum" in norm(q).split() else 0.1  # a perfume at a fifth of its price is a copy
    # the lowest believable price of a used one, next to the new price. Little is known with one or two stores, and
    # a "ThinkPad T14" is also a five year old laptop: there only what is nearly given away is doubtful
    floor = 0.08 if not often_copied(q) else 0.18 if med else 0.12
    # what the product costs new; with one or two stores, the lowest of them
    new_price = (med or (ref and min(p for _, p in ref)) or None) if names_a_model(q) and not searched_accessory(q) else None
    known = med
    if new_price is None and sh_ref and not ref and names_a_model(q) and not searched_accessory(q):
        new_price = known = db.known_new_price(norm(q))  # only ads are searched now: what the stores asked last time
        floor = 0.18 if known and often_copied(q) else floor
    sh_usual = statistics.median([p for _, p in sh_ref]) if len(sh_ref) >= 3 else None
    # one litre of oil next to cans of five: there the price of a litre is compared, not that of the can
    packs = [dict(o) for o in offers if not o["sh"] and not o["out_of_stock"] and not o.get("price_from")]
    add_unit_prices(packs)
    per_unit = {o["url"]: o["unit"]["price"] for o in packs if o.get("unit")}
    unit_med = statistics.median(per_unit.values()) if len(per_unit) >= 3 else None
    for o in offers:
        m = sh_med if o["sh"] else med
        o["suspect"] = bool(m and o["price"] < m * ratio) and not (unit_med and per_unit.get(o["url"], 0) >= unit_med * ratio)
        # copies: "AirPods Pro 3" at 90 RON when stores ask 1190. The ads around it are just as false, so stores decide.
        # A used product may be cheap, a sealed one is not
        if o["sh"] and new_price and o["price"] < new_price * ((0.25 if known else 0.15) if SEALED.search(o["title"]) else floor):
            o["suspect"] = True
        # nothing new to compare with, but the used ones cost ten times more: "Xiaomi Buds 5" at 19 RON
        if not o["sh"] and not med and sh_usual and o["price"] < sh_usual * 0.3 and names_a_model(q) and not searched_accessory(q):
            o["suspect"] = True
        if lists_models(o["title"], q):
            o["several"] = o["suspect"] = True

    # after the usual price is known (it needs all the offers), before the per-store limit keeps only the cheapest
    if limits.get("min") or limits.get("max"):
        hidden += [{**o, "reason": "outside your price range"} for o in offers if outside(o["price"], limits)]
        offers = [o for o in offers if not outside(o["price"], limits)]

    offers.sort(key=lambda o: (o["out_of_stock"], o["suspect"], o["price"]))
    seen, uniq = set(), []
    # the comparator repeats what the store itself told us: "iPon 1292.89" and "ShopMania 1292.89", with the same name
    comparators = {s["id"] for s in opts.get("chosen") or [] if s.get("comparator")}
    direct = {(norm(o["title"]), o["price"]) for o in offers if o["store_id"] not in comparators}
    for o in offers:
        keys = {("u", o["url"]), ("t", o["store_id"], norm(o["title"]))}
        if keys & seen or o["store_id"] in comparators and (norm(o["title"]), o["price"]) in direct:
            hidden.append({**o, "reason": "duplicate"})
            continue
        seen |= keys
        uniq.append(o)

    ads = [o for o in uniq if o["sh"] and not o["out_of_stock"] and not o["suspect"]]

    # the same offer in other sizes or colors (same store and price): keep one, with "+N colors"
    if not CLOTHES_SIZE.search(q):
        by_key, merged = {}, []
        for o in uniq:
            size = None if o["sh"] else CLOTHES_SIZE.search(o["title"])
            first = by_key.setdefault((o["store_id"], o["price"], " ".join(CLOTHES_SIZE.sub(" ", o["title"]).split()).lower()), o) if size else o
            if size:
                first.setdefault("sizes", []).append(re.sub(r"(?i)^.*m[aă]rim\w+|[^\w.,/-]|^\W+|\W+$", "", size[0].strip(" (),:-")).upper())
            if first is o:
                merged.append(o)
            else:
                hidden.append({**o, "reason": "other size"})
        for o in merged:
            if len(o.get("sizes") or ()) > 1:
                o["title"] = CLOTHES_SIZE.sub(" ", o["title"]).strip()
        uniq = merged
    if not any(w in COLOR_OF for w in norm(q).split()):
        by_key, merged = {}, []
        for o in uniq:
            key = (o["store_id"], o["price"], STRAP_SIZE.sub("", " ".join(w for w in norm(CLOTHES_SIZE.sub(" ", o["title"])).split() if w not in COLOR_OF)))
            first = by_key.get(key)
            if first is not None:
                first["colors"] = first.get("colors", 1) + 1
                hidden.append({**o, "reason": "other color"})
                continue
            by_key[key] = o
            merged.append(o)
        uniq = merged

    # per-store slots go first to in-stock offers with a credible price
    # (ads from the user's own city are always shown)
    near = [" " + n for n in (norm(x) for x in str(opts.get("near") or "").split(",")[:10]) if len(n) >= 3]
    for o in uniq if near else ():
        if o["sh"] and any(n in " " + norm(o.get("location") or "") for n in near):
            o["near"] = True
    # packs of different sizes: the big pack is dearer but cheaper per piece, so it takes one of the places of its store
    add_unit_prices(uniq)
    value: dict[str, dict] = {}
    for o in uniq if opts["per_store"] != 1 else ():
        if o.get("unit") and not o["out_of_stock"] and not o["suspect"]:
            if o["unit"]["price"] < value.get(o["store_id"], o)["unit"]["price"] or o["store_id"] not in value:
                value[o["store_id"]] = o
    per, capped = {}, []
    for o in sorted(uniq, key=lambda o: (o["out_of_stock"], o["suspect"], value.get(o["store_id"]) is not o, o["price"])):
        if o.get("near"):
            capped.append(o)
            continue
        per[o["store_id"]] = per.get(o["store_id"], 0) + 1
        if opts["per_store"] and per[o["store_id"]] > opts["per_store"]:
            hidden.append({**o, "reason": "over per-store limit"})
        else:
            capped.append(o)
    capped.sort(key=lambda o: (o["out_of_stock"], o["price"]))

    best = next((o for o in capped if not o["out_of_stock"] and not o["suspect"]), None)
    counts: dict[str, int] = {}
    for h in hidden:
        counts[h["reason"]] = counts.get(h["reason"], 0) + 1
    hidden.sort(key=lambda h: (REASON_ORDER.get(h["reason"], 9), h["price"]))
    prices = [o["price"] for o in capped if not o["out_of_stock"]]
    # new products and second-hand ads side by side: the best and the usual price of each
    split = {}
    for kind, is_sh in (("shop", False), ("sh", True)):
        mine = [o for o in capped if o["sh"] == is_sh and not o["out_of_stock"]]
        top = next((o for o in mine if not o["suspect"]), None)
        if top:
            split[kind] = {"url": top["url"], "price": top["price"], "offers": len(mine),
                           "median": statistics.median([o["price"] for o in mine if not o["suspect"]])}
    if not twins.codes(q.upper()):  # when the code itself is searched, every offer is the same model
        twins.mark(uniq, capped)
    asked_tags, by_brand = variant_tags(q), not models.has_brand(q)
    for o in capped:
        o["tags"] = {k: v for k, v in variant_tags(o["title"]).items() if k not in asked_tags}
        if o.get("sh_state"):
            o["tags"]["cond"] = o["sh_state"]
        if o.get("near"):
            o["tags"]["near"] = "Near you"
        if by_brand and (brand := models.brand_of(o["title"])):
            o["tags"]["brand"] = brand
    broader = relaxed_query(q) or (" ".join(q.split()[:-1]) if len(q.split()) >= 3 else None)
    shown = capped[:opts["limit"]]
    tops = {v["url"] for v in split.values()}
    missing = [o for o in capped[opts["limit"]:] if o["url"] in tops]
    if missing:  # many cheap offers must not push the best ones out of the list
        others = [o for o in shown if o["url"] not in tops]
        drop = {id(o) for o in others[max(0, len(others) - len(missing)):]}
        shown = [o for o in shown if id(o) not in drop] + missing
    return {
        "query": q, "asked": with_limits(q, limits), "limits": limits, "total": len(capped), "offers": shown, "stores": status, "not_asked": opts.get("not_asked") or [],
        "best_url": best["url"] if best else None, "best": split,
        "summary": {"min": min(prices) if prices else None, "max": max(prices) if prices else None,
                    "median": statistics.median(prices) if prices else None, "offers": len(capped),
                    "stores_with_offers": len({o["store_id"] for o in capped})},
        "hidden": {"counts": counts, "items": [{k: h.get(k) for k in HIDDEN_KEYS if h.get(k) is not None}
                                               for h in hidden[:200]]},
        "did_you_mean": [with_limits(n, limits) for n in did_you_mean(q, all_titles + db.names_like(norm(q).split()[:1], 300))]
        if final and not capped and not counts.get("outside your price range") else [],
        "broader": with_limits(broader, limits) if final and not capped and broader and not counts.get("outside your price range") else None,
        "models": [{**m, "q": with_limits(m["name"].lower(), limits)} for m in models.summary(uniq, q)] if final else [],
        "_all_titles": all_titles, "_ads": ads,
    }


STRAP_SIZE = re.compile(r" (?:s m|m l)\b")  # "Sport Band - S/M" and "- M/L": the same watch
# "(SELECTATI MARIMEA: XL)", "marimea 42", ", M": the same jacket on another hanger
CLOTHES_SIZE = re.compile(r"\(?\s*(?:selecta[tț]i\s+)?m[aă]rim(?:ea|e|i)\s*:?\s*(?:\d{0,2}X{0,3}[SML]|\d{2}(?:[.,]5)?)\b(?:\s*[-/]\s*(?:\d{0,2}X{0,3}[SML]|\d{2}(?:[.,]5)?)\b)?\s*\)?|[,(-]\s*(?:X{0,3}[SL]|M|[2-5]XL)\s*\)?\s*$", re.I)
SEALED = re.compile(r"\bsigilat\w*|\bnou[aăe]?\b|\bnoi\b", re.I)
SH_FAKE = re.compile(r"^\W*alternativ[aă]\b|\bc[aă][sșş]ti\b[^,]{0,20}\btip\s+(?:apple|samsung|airpods|jbl|sony|beats)\b|\b(?:nu\s+(?:sunt|e|este)\s+original\w*|neoriginal\w*|replic[aă]|model\s+compatibil\b|copie\b(?!\s+(?:dup|factur|bon|garan|act|ci\b|buletin))|"
                     r"fake|contraf[aă]cut\w*)\b", re.I)
SH_WANTED = re.compile(r"^\W*(cump[aă]r(?:[aă]m)?|caut|achizi[tț]ion(?:ez|[aă]m)|schimb(?!\W+(?:sau\W+)?v[aâ]nd))\b", re.I)
NO_DEFECTS = re.compile(r"\b(?:f[aă]r[aă]|nu\s+are|niciun|nici\s+un|zero|0)\s+(?:\w+\s+){0,2}defect\w*|\b(?:mici|minore|mic|minor)\s+defect\w*|\bdefect\w*\s+(?:estetic|cosmetic|minor|mic)\w*", re.I)
SH_BROKEN = re.compile(r"\b(pentru|pt\.?|doar pt\.?|doar pentru)\s+piese\b|\bdefect(?:[aăe]|i)?\b|\bspart[aă]?\b|\bavariat[aă]?\b|\bfisurat[aă]?\b|\bcr[aă]pat[aă]?\b|"
                       r"\brecarosar\w*|\bbypass\b|(?<!\d )\bpiese\s*$|(?<!\d )\bpiese\s+(?:originale|de\s+schimb)\b|(?<!\d )\bde\s+piese\b|\bde[zs]mem?br\w*|\bnu\s+(?:mai\s+)?(?:func[tțţ]ioneaz[aă]|afi[sșş]eaz[aă]|se\s+aprinde|[iî]ncarc[aă])\b|\bfreezing\b|icloud\s+blocat|blocat\s+(?:in\s+)?icloud|\bnu\s+porne[sș]te\b|"
                       r"\b(?:pentru|pt\.?|de)\s+repara(?:[tțţ]ii|t|[tțţ]ie)\s*$|\bfor\s+parts\b|\bparts\s+only\b|\bnot\s+working\b|\bicloud\s+locked\b", re.I)


def sh_reject_reason(title: str, url: str | None = None) -> str | None:
    """Ads that are not for sale ("Cumpar iPhone", i.e. wanted-to-buy) or broken products."""
    if SH_WANTED.search(title) or (url and "/achizitii/" in url):
        return "wanted-to-buy ad"
    if SH_BROKEN.search(NO_DEFECTS.sub(" ", title)):
        return "broken / for parts"
    if SH_FAKE.search(title):
        return "not original"
    return None


def record_best(q: str, data: dict, opts: dict):
    """Only complete searches count: limits, accessories or missing sites would write another product's price."""
    if data.get("limits") or opts.get("accessories"):
        return
    stores = {o["url"]: o["store"] for o in data["offers"]}
    db.record_best(norm(q), {kind: (b["price"], stores.get(b["url"], "")) for kind, b in (data.get("best") or {}).items()})


def mark_new_ads(offers: list[dict]):
    """Ads seen today for the first time, on a site where this search already found ads on an earlier day."""
    today = db.local_time()
    ads = [o for o in offers if o.get("sh")]
    first = db.first_seen([o["url"] for o in ads])
    known_sites = {o["store_id"] for o in ads if first.get(o["url"], today) < today}
    for o in ads:
        if o["store_id"] in known_sites and first.get(o["url"], today) == today:
            o["is_new"] = True
            o.setdefault("tags", {})["ad"] = "New since last time"


def price_trend(q: str, best: dict) -> dict:
    """How the best price of today stands among those of the last 90 days: {"shop": {"low", "day", "store", "days"}}."""
    out = {}
    for kind, points in db.best_points(norm(q)).items():
        past = [p for p in points if p["day"] != db.local_time()]
        if kind in best and len(past) >= 2:
            low = min(past, key=lambda p: (p["price"], p["day"]))
            out[kind] = {"low": low["price"], "day": low["day"], "store": low["store"], "days": len(points)}
            if len(past) >= 4:  # with fewer days, "usual" says little
                out[kind]["usual"] = round(statistics.median(p["price"] for p in past), 2)
    return out


def finish(q: str, data: dict, opts: dict):
    """At the end: price history, names for autocomplete, search log."""
    words = [w for w in norm(q).split() if len(w) >= 3 and not w.isdigit()]
    # some stores answer with anything they have: names that share no word with the search are not worth suggesting
    data.pop("_ads", None)
    titles = [t for t in data.pop("_all_titles", []) if any(w in norm(t) for w in words)]
    try:
        hist = db.price_history([o["url"] for o in data["offers"]])
        for o in data["offers"]:
            h = hist.get(o["url"])
            if h and h["days"] >= 2:
                o["history"] = h
        mark_new_ads(data["offers"])
        db.record_prices([o for o in data["offers"] if not o.get("price_from") and not o.get("via")])
        names = [model_name(t) for t in [o["title"] for o in data["offers"] if not o.get("sh")] + titles[:300]
                 if not is_accessory(t, q)]
        db.remember_names([(norm(n), n) for n in names if len(norm(n)) >= 4])
        db.log_search(q, norm(q), data["total"])
        record_best(q, data, opts)
        if not data.get("limits"):
            data["trend"] = price_trend(q, data.get("best") or {})
        db.record_useful({s["id"]: s["matched"] > 0 for s in data["stores"] if not s["error"]})
    except Exception:  # noqa: BLE001 - history must never break the search
        pass
    return data


def choose_stores(stores: str = "", sh: bool = False, sh_stores: str = "", shops: bool = True) -> list[dict]:
    """The stores (all or the ticked ones) + second-hand sites, only when the SH switch is on."""
    wanted = {x for x in (stores or "").split(",") if x}
    wanted_sh = {x for x in (sh_stores or "").split(",") if x}
    out = []
    for s in db.stores(enabled_only=True):
        if s.get("kind") == "sh":
            if sh and (not wanted_sh or s["id"] in wanted_sh):
                out.append(s)
        elif shops and (not wanted or s["id"] in wanted):
            out.append(s)
    return out


def parse_opts(limit, per_store, accessories, refurb, in_stock, settings) -> dict:
    return {"limit": max(1, min(limit or settings["default_limit"], 300)),
            "per_store": max(0, min(settings["default_per_store"] if per_store is None else per_store, 100)),
            "accessories": settings["include_accessories"] if accessories is None else accessories,
            "refurb": settings["include_refurbished"] if refurb is None else refurb,
            "in_stock": settings["hide_out_of_stock"] if in_stock is None else in_stock}


@app.get("/api/link")
async def api_link(url: str = Query(..., max_length=2000), title: str = Query("", max_length=500), price: str = Query("", max_length=40)):
    """The product of a link pasted in the search box: its known name, or the one written in the address,
    or in the title of the page (sent by the bookmark button and by phones that share a page).
    The bookmark button also sends the price written in the page, so it can be compared with the ones found."""
    if not IS_LINK.match(url):
        raise HTTPException(400, "This is not a link")
    url = url.strip()
    known = db.title_of(url) or db.title_of(url.split("?")[0].split("#")[0])
    name = (model_name(known) if known else None) or name_from_link(url) or model_name(title.split(" : ")[0])
    if len(name) < 2:
        raise HTTPException(422, "The product's name is not written in this link. Type the name instead.")
    host = (urlparse(url if "://" in url else "https://" + url).hostname or "").removeprefix("www.")
    seen = parse_price(price) if price else None
    # the version is not searched for, but only the price of the same one can be compared
    tags = variant_tags(known or title or re.sub(r"[-_/+]", " ", urlparse(url).path))
    name, asked = clean_query(name)[:120], variant_tags(name)
    return {"q": name, "site": host, "price": seen if seen and 0 < seen < 10_000_000 else None,
            "version": {k: v for k, v in tags.items() if k in ("storage", "size") and k not in asked}}


_codes: dict[str, str | None] = {}


async def barcode_name(code: str, settings: dict) -> str | None:
    """The product of a barcode. Titles do not contain it, but ShopMania finds products by it: one request for each new code."""
    if code not in _codes:
        shop = db.store("shopmania")
        if not shop:
            return None
        res = await fetcher.fetch(shop, code, settings)
        if res.get("error"):
            return None  # not remembered: it may answer later
        if len(_codes) > 2000:
            _codes.clear()
        _codes[code] = barcodes.name_from([i["title"] for i in res["items"]])
    return _codes[code]


@app.get("/api/barcode")
async def api_barcode(request: Request, code: str = Query(..., max_length=30)):
    number = barcodes.read(code)
    if not number:
        raise HTTPException(400, "This is not a barcode")
    check_watch_rate(request, "barcode")
    name = await barcode_name(number, db.settings())
    if not name:
        raise HTTPException(404, "This barcode is not known. Type the product's name instead.")
    return {"code": number, "q": name}


@app.get("/api/search")
async def api_search(request: Request, q: str = Query(..., min_length=2, max_length=120), limit: int | None = None,
                     per_store: int | None = None, accessories: bool | None = None, refurb: bool | None = None,
                     in_stock: bool | None = None, stores: str = "", stream: bool = False, fresh: bool = False,
                     exact: bool = False, sh: bool = False, sh_stores: str = "", shops: bool = True, near: str = Query("", max_length=200)):
    q, limits = split_limits(q)
    typed = clean_query(q, expand=False)
    q = typed if exact else clean_query(q)
    settings = db.settings()
    if not exact and settings.get("autocorrect", True):
        q = await correct_online(q, settings)
    corrected_from = with_limits(typed, limits) if q != typed else None
    ip = request.client.host if request.client else "?"
    if rate_limited(ip, int(settings["api_rate_per_minute"])):
        raise HTTPException(429, "Too many searches in a minute. Please try again a little later.")
    opts = parse_opts(limit, per_store, accessories, refurb, in_stock, settings)
    opts["limits"] = limits
    opts["near"] = near
    chosen = choose_stores(stores, sh, sh_stores, shops)
    if not chosen:
        raise HTTPException(400, "No store or second-hand site is selected.")
    chosen, left_out = topics.split(chosen, q)
    opts["not_asked"] = [s["name"] for s in left_out]
    opts["chosen"] = chosen
    opts["sh_ids"] = {s["id"] for s in chosen if s.get("kind") == "sh"}
    names = {s["id"]: s["name"] for s in chosen}

    async def run_one(s):
        try:
            return s["id"], await fetch_store(s, q, settings, use_cache=not fresh)
        except Exception as e:  # noqa: BLE001 - one broken store must not stop the whole search
            fetcher.log_event(s, "error", f"internal error: {type(e).__name__}: {e}")
            return s["id"], {"items": [], "error": f"internal error ({type(e).__name__})", "seconds": 0, "source": "live"}

    tasks = [asyncio.create_task(run_one(s)) for s in chosen]
    deadline = time.time() + float(settings["search_deadline"])

    async def collect(on_update=None):
        results = {}
        pending = set(tasks)
        while pending:
            done, pending = await asyncio.wait(pending, timeout=max(0.1, deadline - time.time()),
                                               return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                sid, res = t.result()
                results[sid] = res
            if on_update and done:
                await on_update(results, len(pending))
            if time.time() >= deadline:
                for t in pending:
                    t.cancel()
                for s in chosen:
                    if s["id"] not in results:
                        results[s["id"]] = {"items": [], "error": "too slow (stopped)", "seconds": 0, "source": "live"}
                break
        return results

    async def collect_all(on_update=None):
        results = await collect(on_update)
        # blocked stores get their prices from ShopMania (with a small margin beyond the search time)
        await comparator_fallback(q, results, chosen, settings, max(deadline, time.time() + 4))
        return results

    if not stream:
        results = await collect_all()
        return {**finish(q, aggregate(q, results, opts, settings, names), opts), "corrected_from": corrected_from}

    queue: asyncio.Queue = asyncio.Queue()
    latest: dict = {}
    changed = asyncio.Event()

    async def on_update(results, remaining):
        latest.update(results=dict(results), remaining=remaining)
        changed.set()

    async def send_partials():
        """Several stores often answer at once: at most 4 updates per second are enough."""
        while True:
            await changed.wait()
            changed.clear()
            await send_partial(latest["results"], latest["remaining"])
            await asyncio.sleep(0.25)

    async def send_partial(results, remaining):
        data = aggregate(q, results, opts, settings, names, final=False)
        data.pop("_all_titles", None)
        data.pop("_ads", None)
        data["hidden"]["items"] = []  # the full list comes at the end; only the counts here
        await queue.put({"type": "partial", "remaining": remaining, "total_stores": len(chosen), **data,
                         "corrected_from": corrected_from})

    async def producer():
        partials = asyncio.create_task(send_partials())
        try:
            results = await collect_all(on_update)
            partials.cancel()
            data = finish(q, aggregate(q, results, opts, settings, names), opts)
            await queue.put({"type": "final", "remaining": 0, "total_stores": len(chosen), **data,
                             "corrected_from": corrected_from})
        except Exception as e:  # noqa: BLE001 - tell the page, otherwise it would wait forever
            fetcher.log_event({"name": "Search"}, "error", f"{q}: {type(e).__name__}: {e}")
            await queue.put({"type": "error", "message": "The search stopped because of an internal error. Please try again."})
        finally:
            partials.cancel()
            await queue.put(None)

    async def gen():
        task = asyncio.create_task(producer())
        yield json.dumps({"type": "start", "total_stores": len(chosen), "stores": list(names.values()), "query": q,
                          "corrected_from": corrected_from}, ensure_ascii=False) + "\n"
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield json.dumps(item, ensure_ascii=False) + "\n"
        finally:
            for t in (task, *tasks):  # the page was closed: stop asking the stores
                if not t.done():
                    t.cancel()

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def web_suggestions(q: str, settings: dict) -> list[str] | None:
    """Product names from ShopMania, under the same rules as searches (turn, hourly limit, pause after a block).
    None = no answer, so it is worth asking again later."""
    s = next((s for s in db.stores(enabled_only=True) if s["platform"] == "shopmania"), None)
    if not s or (s.get("cooldown_until") or 0) > time.time():
        return None

    def names(text, _url):
        return [str(x.get("text") or "") for x in json.loads(text) if isinstance(x, dict)]

    def titles(text, url):
        return [i["title"] for i in parse_shopmania(text, url)]

    found = await fetcher.fetch_page(f"https://www.shopmania.ro/autocomplete?q={quote_plus(q)}", settings, names, timeout=3.5)
    if found is not None and len(found) < 4 and len(q) >= 5:  # few names: look at the products too
        found = found + (await fetcher.fetch_page(f"https://www.shopmania.ro/shopping?q={quote_plus(q)}", settings, titles,
                                                  timeout=3.5) or [])
    return found


_real_words: dict[str, tuple[float, bool]] = {}


async def is_real_word(w: str, settings: dict) -> bool | None:
    """Several product names have exactly this word. None = no answer."""
    asked = _real_words.get(w)
    if not asked or time.time() - asked[0] > 86400:
        names = await web_suggestions(w, settings)
        if names is None:
            return None
        if len(_real_words) > 2000:
            _real_words.clear()
        asked = _real_words[w] = (time.time(), sum(w in norm(n).split() for n in names) >= 3)
    return asked[1]


async def correct_online(q: str, settings: dict) -> str:
    """correct_query, but a word we have never seen is first looked up on ShopMania: "celestron" is a maker of telescopes,
    not a misspelled "celeron". Each word is asked about once."""
    known = db.vocabulary()
    fixed = correct_query(q, known)
    if fixed == q or not settings.get("suggest_from_web", True):
        return fixed
    real = set(db.get_value("real_words") or [])
    words = [w for w in norm(q).split() if len(w) >= 4 and w not in norm(fixed).split() and w not in real][:2]
    if words:
        tasks = {w: asyncio.ensure_future(is_real_word(w, settings)) for w in words}
        await asyncio.wait(tasks.values(), timeout=2.5)  # a slow answer does not hold the search; it is known next time
        found = {w for w, t in tasks.items() if t.done() and not t.cancelled() and not t.exception() and t.result()}
        if found:
            real |= found
            db.set_value("real_words", sorted(real)[-3000:])
    return correct_query(q, {**known, **{w: 1 for w in real}}) if real else fixed


SITE_NAME = re.compile(r"\.(?:ro|com|eu)\b", re.I)  # "Laptop-direct.ro" among ShopMania's names
_suggest_cache: dict[str, tuple[float, list]] = {}


@app.get("/api/suggest")
async def api_suggest(request: Request, q: str = Query("", max_length=100), local: bool = False):
    """`local` answers at once from the names seen so far; without it ShopMania is asked too."""
    q, limits = split_limits(q)
    q = full_names(q.strip())
    settings = db.settings()
    if settings.get("autocorrect", True) and len(q.split()) > 1:
        # correct the words already typed in full; the last one may still be half-typed
        head, last = q.rsplit(" ", 1)
        q = f"{correct_query(head, db.vocabulary())} {last}"
    words = norm(q).split()
    if not words or len("".join(words)) < 2:
        popular = [p["q"] for p in db.popular_searches(8, with_results=True)]
        return {"query": q, "suggestions": [], "popular": popular}
    known = db.names_like(words[:-1] + ([words[-1]] if len(words[-1]) >= 2 else []))
    # "huse iphone 16" was searched before, but who types "iphone 16" wants the phone
    searched = [p["q"] for p in db.popular_searches(200, with_results=True) if not is_accessory(p["q"], q)]
    known += searched
    best = complete(q, searched)
    remote = []
    # enough good names already: no need to bother ShopMania
    if settings["suggest_from_web"] and not local and len(best) < 6 and len("".join(words)) >= 3:
        key = " ".join(words)
        hit = _suggest_cache.get(key)
        if hit and time.time() - hit[0] < 3600:
            remote = hit[1]
        elif not rate_limited("suggest:" + (request.client.host if request.client else "?"), 40):
            remote = await web_suggestions(q, settings) or []
            if remote:
                _suggest_cache[key] = (time.time(), remote)
            if len(_suggest_cache) > 2000:
                _suggest_cache.pop(next(iter(_suggest_cache)))
    pool = [n for n in known + remote if not is_accessory(n, q)]
    have = {norm(b) for b in best}
    more = [n for n in rank_suggestions(q, pool, limit=16) if norm(n) not in have and not SITE_NAME.search(n)
            and not (len(best) >= 3 and any(is_code(w) and norm(w) not in q.lower() for w in n.split()))]
    return {"query": q, "suggestions": [with_limits(s, limits) for s in (best + more)[:8]]}


def _hidden_key(body: dict) -> tuple[str, str]:
    q, url = norm(str(body.get("q") or "")[:200]), str(body.get("url") or "")
    if not q or not re.match(r"https?://", url) or len(url) > 2000:
        raise HTTPException(400, "The search or the link of the offer is missing")
    return q, url


@app.post("/api/hide")
async def api_hide(body: dict = Body(...)):
    """An offer that is not the searched product: it stays out of this search (and of the watched product) from now on."""
    q, url = _hidden_key(body)
    db.hide_offer(q, url, str(body.get("title") or "")[:300], str(body.get("store") or "")[:80])
    return {"ok": True}


@app.post("/api/unhide")
async def api_unhide(body: dict = Body(...)):
    db.unhide_offer(*_hidden_key(body))
    return {"ok": True}


@app.get("/api/saved")
async def api_saved():
    return db.saved_offers()


@app.post("/api/saved")
async def api_save(body: dict = Body(...)):
    """Keep an offer aside, with an optional note; sent again, it changes the note."""
    q, url = _hidden_key(body)
    price = body.get("price")
    if not isinstance(price, (int, float)) or not 0 < price < 1e9:
        raise HTTPException(400, "The price is missing")
    saved = {o["url"] for o in db.saved_offers()}
    if len(saved) >= db.MAX_SAVED and url not in saved:
        raise HTTPException(400, f"At most {db.MAX_SAVED} offers can be saved. Remove some first.")
    text = {k: str(body.get(k) or "")[:n] for k, n in (("title", 300), ("store", 80), ("note", 300), ("image", 2000))}
    if not text["image"].startswith("https://"):
        text["image"] = ""
    db.save_offer({"q": str(body["q"])[:200], "url": url, "price": float(price), "sh": int(bool(body.get("sh"))), **text})
    return {"ok": True}


@app.post("/api/saved/remove")
async def api_unsave(body: dict = Body(...)):
    db.unsave_offer(str(body.get("url") or ""))
    return {"ok": True}


# ---------- shopping list ----------

async def basket_answer() -> dict:
    items = db.basket()
    stores = {s["id"]: s for s in db.stores()}
    for i in items:
        i["offers"] = [o for o in i["offers"] if o["store_id"] in stores]  # a store removed since then
    guess = float(db.settings()["delivery_guess"])
    out = await asyncio.to_thread(basket.plan, items, stores, guess)  # a long list takes a moment
    return {"items": [{"id": i["id"], "q": i["q"], "qty": i["qty"], "ts": i["ts"], "stores": len({o["store_id"] for o in i["offers"]}),
                       "best": min((o["price"] for o in i["offers"]), default=None), "silent": i["silent"] or ""} for i in items],
            "guess": guess, **out}


async def refresh_basket(item: dict, settings: dict):
    """Search one product of the list again; keep the cheapest offer of each store that has it."""
    o = item["opts"]
    opts = parse_opts(300, 0, o.get("accessories"), o.get("refurb"), True, settings)
    q, limits = split_limits(item["q"])
    data = await run_search(q, {**opts, "limits": limits, "sh": False}, settings, set(o.get("stores") or []))
    comparators = {s["id"] for s in db.stores() if s.get("comparator")}
    offers = []
    for o in sorted(data["offers"], key=lambda o: o["price"]):
        if o["suspect"] or o["out_of_stock"] or o["store_id"] not in comparators and any(o["store_id"] == k["store_id"] for k in offers):
            continue
        seller = o.get("seller") if o["store_id"] in comparators and not o.get("price_from") else None
        offers.append({**{k: o[k] for k in ("title", "url", "price", "store", "store_id")}, "comparator": o["store_id"] in comparators,
                       "free": o.get("stock") == "Free delivery", **({"store": f"{seller} via {o['store']}"} if seller else {})})
    silent = [s["store"] for s in data["stores"] if s["error"] and not s["found"]]
    if not offers and item["offers"] and len(silent) * 2 >= max(1, len(data["stores"])):
        return  # hardly any store answered: the prices known before stay
    db.basket_offers(item["id"], offers[:60], ", ".join(silent))


def quantity(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 99:
        raise HTTPException(400, "The quantity must be between 1 and 99")
    return value


def basket_item(item_id: int) -> dict:
    item = next((i for i in db.basket() if i["id"] == item_id), None)
    if not item:
        raise HTTPException(404, "Not found")
    return item


@app.get("/api/basket")
async def api_basket():
    return await basket_answer()


@app.post("/api/basket")
async def api_basket_add(request: Request, body: dict = Body(...)):
    check_watch_rate(request, "basket")
    q, limits = split_limits(str(body.get("q") or "")[:200])
    q = clean_query(q)[:120]
    if len(q) < 2:
        raise HTTPException(400, "Search is too short")
    qty = quantity(body.get("qty", 1))
    settings = db.settings()
    code = barcodes.read(q)
    if code:
        q = await barcode_name(code, settings) or q
    elif not body.get("exact") and settings.get("autocorrect", True):
        q = await correct_online(q, settings)
    q = with_limits(q, limits)
    have = db.basket()
    if len(have) >= db.MAX_BASKET and q.lower() not in {i["q"].lower() for i in have}:
        raise HTTPException(400, f"At most {db.MAX_BASKET} products fit in the list. Remove one first.")
    item = basket_item(db.basket_add(q, qty, {k: v for k, v in watch_opts(body).items() if k in ("stores", "accessories", "refurb")}))
    if body.get("search", True):
        await refresh_basket(item, settings)
    return await basket_answer()


@app.post("/api/basket/{item_id}/refresh")
async def api_basket_refresh(item_id: int, request: Request):
    check_watch_rate(request, "basket")
    await refresh_basket(basket_item(item_id), db.settings())
    return await basket_answer()


@app.patch("/api/basket/{item_id}")
async def api_basket_change(item_id: int, body: dict = Body(...)):
    basket_item(item_id)
    db.basket_qty(item_id, quantity(body.get("qty")))
    return await basket_answer()


@app.delete("/api/basket/{item_id}")
async def api_basket_remove(item_id: int):
    db.basket_remove(item_id)
    return await basket_answer()


@app.delete("/api/basket")
async def api_basket_clear():
    db.basket_remove()
    return await basket_answer()


MAX_WATCHES = 200


def check_watch_rate(request: Request, what: str):
    """Each of these asks the stores, so they count like searches do."""
    ip = request.client.host if request.client else "?"
    if rate_limited(f"{what}:{ip}", int(db.settings()["api_rate_per_minute"])):
        raise HTTPException(429, "Too many requests in a minute. Please try again a little later.")


@app.get("/api/watches")
async def api_watches():
    return db.watches()


def target_price(value) -> float | None:
    """The target as people write it: 2500, 2.500, "2 499,99 lei". Empty or 0 = no target."""
    if value in (None, "", 0) or str(value).strip() in {"0", ""}:
        return None
    text = str(value).strip()
    if len(text) > 30 or not re.fullmatch(r"\d[\d.,\s]*(?:lei|ron)?", text, re.I):
        raise HTTPException(400, "The target price must be a number (e.g. 2500)")
    return parse_price(text)


@app.patch("/api/watches/{watch_id}")
async def api_change_watch(watch_id: int, body: dict = Body(...)):
    """Change the target price or the alert about new ads; the stores are not asked again."""
    w = next((w for w in db.watches() if w["id"] == watch_id), None)
    if not w:
        raise HTTPException(404, "Not found")
    target = target_price(body.get("target")) if "target" in body else w["target"]
    if target != w["target"]:
        db.set_target(watch_id, target)
    changed = {k: bool(body[k]) for k in ("new_ads", "target_new") if k in body}
    if changed:
        db.set_watch_opts(watch_id, {**watch_opts(w["opts"]), **changed})
    if target != w["target"] or not body.get("new_ads", True):
        db.forget_ads(watch_id)  # the ads already there under another limit are not news: start again
    return next(w for w in db.watches() if w["id"] == watch_id)


@app.post("/api/watches")
async def api_add_watch(request: Request, body: dict = Body(...)):
    check_watch_rate(request, "watch")
    q, limits = split_limits(str(body.get("q") or "")[:200])
    q = clean_query(q)[:120]
    if len(q) < 2:
        raise HTTPException(400, "Search is too short")
    settings = db.settings()
    if not body.get("exact") and settings.get("autocorrect", True):
        q = await correct_online(q, settings)
    q = with_limits(q, limits)
    target = target_price(body.get("target"))
    if len(db.watches()) >= MAX_WATCHES:
        raise HTTPException(400, f"At most {MAX_WATCHES} products can be watched. Remove one first.")
    opts = watch_opts(body)
    wid = db.add_watch(q, opts, target)
    w = next(x for x in db.watches() if x["id"] == wid)
    await refresh_watch(w, db.settings())
    return next(x for x in db.watches() if x["id"] == wid)


@app.post("/api/watches/{watch_id}/refresh")
async def api_refresh_watch(watch_id: int, request: Request):
    check_watch_rate(request, "watch")
    w = next((x for x in db.watches() if x["id"] == watch_id), None)
    if not w:
        raise HTTPException(404, "Not found")
    await refresh_watch(w, db.settings())
    return next(x for x in db.watches() if x["id"] == watch_id)


@app.delete("/api/watches/{watch_id}")
async def api_delete_watch(watch_id: int):
    db.delete_watch(watch_id)
    return {"ok": True}


@app.get("/api/offers")
async def api_offers(request: Request, url: str, q: str = ""):
    """The individual offers of a ShopMania product ("from X RON, N offers"), with shipping."""
    if urlparse(url).scheme != "https" or host_of(url) != "shopmania.ro":
        raise HTTPException(400, "Only ShopMania product pages")
    check_watch_rate(request, "offers")
    settings = db.settings()
    offers = await fetcher.fetch_page(url, settings, parse_shopmania_offers,
                                      allow=lambda u: host_of(u) == "shopmania.ro")
    if offers is None:
        raise HTTPException(502, "ShopMania did not respond. Please try again a little later.")
    offers = [dict(o) for o in offers]
    for o in offers:
        o["match"] = not q or reject_reason(o["title"], q, False, word_set(settings["extra_accessory_words"])) is None
        o["out_of_stock"] = is_out_of_stock(o.get("stock"))
        o["stock"] = stock_en(o.get("stock"))
    offers.sort(key=lambda o: (not o["match"], o["out_of_stock"], o["total"] if o["total"] is not None else o["price"]))
    return {"url": url, "offers": offers}


AD_GONE = "The ad was taken down or has expired."


@app.post("/api/saved/check")
async def api_check_saved(request: Request, body: dict = Body(...)):
    """Is a saved second-hand ad still there? Asked only when the button is pressed."""
    url = str(body.get("url") or "")
    if url not in {o["url"] for o in db.saved_offers()}:
        raise HTTPException(404, "Not found")
    try:
        await api_ad(request, url)
        gone = False
    except HTTPException as e:
        if e.detail != AD_GONE:
            raise
        gone = True
    db.set_gone(url, gone)
    return {"gone": gone}


@app.get("/api/ad")
async def api_ad(request: Request, url: str):
    """The full description of one second-hand ad, read from the ad page itself (drawer under each ad)."""
    settings = db.settings()
    ip = request.client.host if request.client else "?"
    if rate_limited("ad:" + ip, int(settings["api_rate_per_minute"]) * 2):
        raise HTTPException(429, "Too many requests. Please try again a little later.")
    allowed = {host_of(s["homepage"] or s["search_url"]) for s in db.stores(enabled_only=True) if s.get("kind") == "sh"}
    if urlparse(url).scheme != "https" or host_of(url) not in allowed:
        raise HTTPException(400, "Only ads from the configured second-hand sites")

    text, error = await fetcher.read_page(url, settings, parse_ad_description, allow=lambda u: host_of(u) in allowed)
    if text is None and "no longer exists" in (error or "") or (text or "").startswith("Vinzi, cumperi, ne întâlnim la jumate"):
        raise HTTPException(410, AD_GONE)  # Lajumate answers with its general page instead of "404"
    if text is None:
        raise HTTPException(502, f"The ad page could not be read: {error}.")
    return {"url": url, "description": text}


@app.get("/api/drops")
async def api_drops():
    """Real price drops, from the prices this app has seen itself on different days."""
    known = {s["name"]: s for s in db.stores()}
    drops, titles = [], set()
    for d in db.price_drops():
        key = (d["store"], norm(d["title"]))
        if d["store"] not in known or key in titles:
            continue
        titles.add(key)
        drops.append({**d, "sh": known[d["store"]].get("kind") == "sh", "color": known[d["store"]]["color"]})
    return drops[:40]


@app.get("/api/history")
async def api_history(url: str):
    return {"url": url, "points": db.history_points(url)}


@app.get("/api/trend")
async def api_trend(q: str = Query(..., max_length=120)):
    """The best price of each day for a search, in stores and second hand."""
    return {"query": q, "points": db.best_points(norm(q))}


@app.get("/api/stores")
async def api_stores():
    return [{"id": s["id"], "name": s["name"], "color": s["color"], "verified": bool(s["verified"]),
             "comparator": bool(s["comparator"]), "kind": s.get("kind") or "shop",
             "delivery": s.get("delivery"), "free_from": s.get("free_from"),
             "paused": (s["cooldown_until"] or 0) > time.time()} for s in db.stores(enabled_only=True)]


@app.get("/api/config")
async def api_config():
    s = db.settings()
    return {k: s[k] for k in ("default_limit", "default_per_store", "include_accessories", "include_refurbished",
                              "hide_out_of_stock")}


@app.get("/api/health")
async def health():
    return {"ok": True, "stores": len(db.stores(enabled_only=True)), "version": VERSION, "started": STARTED}


# ---------- admin ----------

@app.get("/api/admin/overview", dependencies=[Depends(require_admin)])
async def admin_overview():
    return {"stats": db.stats(), "popular": db.popular_searches(15), "recent": db.recent_searches(20),
            "zero": db.zero_result_searches(15), "fx": {"rates": FX_RON, **fx.info}, "version": VERSION, "started": STARTED,
            "auth": auth_enabled(), "default_password": auth_enabled() and db.admin_password_is_default(), "events": list(fetcher.EVENTS)[:60]}


@app.get("/api/admin/settings/info", dependencies=[Depends(require_admin)])
async def admin_settings_info():
    return {"defaults": db.DEFAULT_SETTINGS, "limits": db.SETTING_LIMITS}


@app.get("/api/admin/settings", dependencies=[Depends(require_admin)])
async def admin_settings():
    return db.settings()


@app.put("/api/admin/settings", dependencies=[Depends(require_admin)])
async def admin_save_settings(values: dict = Body(...)):
    try:
        return db.save_settings(values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/admin/notify-test", dependencies=[Depends(require_admin)])
async def admin_notify_test():
    ok = await notify(db.settings(), "PretRadar", "Test: notifications work.", None)
    if not ok:
        raise HTTPException(400, "Could not send. Check the notification address in the settings.")
    return {"ok": True}


@app.post("/api/admin/stores/disable-blocked", dependencies=[Depends(require_admin)])
async def admin_disable_blocked():
    n = 0
    for s in db.stores(enabled_only=True):
        # "blocat" / "în pauză" are the messages older versions saved in the database
        if (s["last_error"] or "").startswith(("blocked", "paused", "blocat", "în pauză")) and not s["last_ok"]:
            db.update_store(s["id"], {"enabled": False})
            n += 1
    return {"disabled": n}


@app.post("/api/admin/password", dependencies=[Depends(require_admin)])
async def admin_password(body: dict = Body(...)):
    pw = str(body.get("password") or "")
    if len(pw) < 6:
        raise HTTPException(400, "The password must be at least 6 characters long")
    db.set_admin_password(pw)
    return {"ok": True}


@app.get("/api/admin/stores", dependencies=[Depends(require_admin)])
async def admin_stores():
    now = time.time()
    lists = {f["store_id"] for f in feeds.everything() if f["count"]}
    return {"stores": [{**s, "paused": (s["cooldown_until"] or 0) > now and s["id"] not in lists, "list": s["id"] in lists} for s in db.stores()],
            "platforms": {k: v["label"] for k, v in PLATFORMS.items()}, "topics": {k: v[0] for k, v in topics.TOPICS.items()}}


def check_store_fields(body: dict, new: bool):
    """Search address: http(s) with {q}; color: #rrggbb (it ends up in the page, so we validate it)."""
    for k in db.STORE_FIELDS:
        if isinstance(body.get(k), (dict, list)):
            raise HTTPException(400, f'"{k}" should be a text')
    if new or "name" in body:
        body["name"] = str(body.get("name") or "").strip()[:60]
        if not body["name"]:
            raise HTTPException(400, "The store must have a name")
    if str(body.get("search_url") or "").startswith("feed://") and body.get("platform") == "feed":
        if not re.fullmatch(r"feed://[\w.-]{1,80}/\{q\}", body["search_url"]):
            raise HTTPException(400, "Not a product list")
    elif new or "search_url" in body:
        url = detect.normalize_search_url(str(body.get("search_url") or "")) or ""
        if not url.startswith(("https://", "http://")) or "{q" not in url:
            raise HTTPException(400, "Paste the address of a search, e.g. https://store.ro/search?q=samsung "
                                     "(or write {q} in place of the search word)")
        body["search_url"] = url
    if "sells" in body:
        body["sells"] = ",".join(topics.parse(str(body["sells"] or ""))) or None
    if "kind" in body:
        body["kind"] = "sh" if body["kind"] == "sh" else "shop"
    for k, text in (("delivery", "The delivery cost"), ("free_from", "The amount for free delivery")):
        if k in body:
            value = str(body[k] if body[k] is not None else "").strip().replace(",", ".")
            try:
                body[k] = round(float(value), 2) if value else None
            except ValueError:
                raise HTTPException(400, f"{text} should be a number") from None
            if body[k] is not None and not 0 <= body[k] <= 100000:
                raise HTTPException(400, f"{text} should be between 0 and 100000")
    if body.get("color") and not re.fullmatch(r"#[0-9a-fA-F]{3,8}", str(body["color"])):
        raise HTTPException(400, "The color must look like #1A73E8")


@app.post("/api/admin/stores", dependencies=[Depends(require_admin)])
async def admin_add_store(body: dict = Body(...)):
    check_store_fields(body, new=True)
    if body.get("platform") not in PLATFORMS:
        body["platform"] = "generic"
    return db.add_store(body)


def site_key(url: str) -> str:
    return detect.base_of(url).replace("www.", "").lower()


def _known_hosts() -> set:
    return {site_key(s["homepage"] or s["search_url"]) for s in db.stores()}


def trial_store(info: dict, color: str = "#607D8B") -> dict:
    """A store not saved yet. Its own id, so stores tested at the same time never share a request or the cache."""
    return {"color": color, **info, "id": "_test:" + site_key(info["homepage"]) + ":" + info["search_url"]}


async def try_new_store(info: dict, terms: tuple, settings: dict, color: str = "#607D8B") -> tuple[dict, dict]:
    """Test a store before it is saved: every search address found on its site, until one brings products.
    Returns the details that worked (or the first ones) and the answer of the store."""
    others, guess = info.pop("others", None) or [], info.pop("try", None) or ()
    terms = tuple(dict.fromkeys((*terms, *guess)))
    first = None
    for platform, address in [(info["platform"], info["search_url"]), *others]:
        tried = {**info, "platform": platform, "search_url": address}
        for term in terms:  # a store may not sell the first one
            res = await fetcher.fetch(trial_store(tried, color), term, settings, use_cache=False, respect_cooldown=False)
            first = first or (tried, res)
            if any(norm(term) in norm(i["title"]) for i in res["items"]):
                return tried, res
            if res["items"] and not first[1]["items"]:
                first = (tried, res)  # products, but maybe only the "New products" box of the page
            if res.get("blocked"):  # it said no: we do not insist
                return first
            if res.get("error"):
                break
    return first


@app.get("/api/admin/stores/suggested", dependencies=[Depends(require_admin)])
async def admin_suggested():
    """The suggested Romanian stores, and which of them are already in the list."""
    have = _known_hosts()
    return [{"id": s["id"], "name": s["name"], "url": s["url"],
             "exists": site_key(s["url"].split("{")[0]) in have} for s in SUGGESTED_STORES]


@app.post("/api/admin/stores/suggested/{sid}", dependencies=[Depends(require_admin)])
async def admin_test_suggested(sid: str):
    """Test one suggested store from THIS server and add it only if it returns products.

    A store that answers with a block or a captcha is reported as such and left out; nothing is done to get around it."""
    sug = next((s for s in SUGGESTED_STORES if s["id"] == sid), None)
    if not sug:
        raise HTTPException(404, "Unknown suggestion")
    if site_key(sug["url"].split("{")[0]) in _known_hosts():
        return {"id": sid, "status": "exists"}
    settings = db.settings()
    try:
        info = {"name": sug["name"], "homepage": detect.base_of(sug["url"]), "platform": sug["platform"], "search_url": sug["url"], "notes": None,
                "sells": sug.get("sells")} if sug.get("platform") else await detect.analyse(fetcher.client(), sug["url"], fetcher.HTML_HEADERS)
    except Exception as e:  # noqa: BLE001
        return {"id": sid, "status": "failed", "error": f"could not open the site ({type(e).__name__})"}
    info, res = await try_new_store({**info, "name": sug["name"]}, tuple(sug.get("try") or ("samsung", "televizor")), settings, sug["color"])
    if not res["items"]:
        return {"id": sid, "status": "failed", "search_url": info["search_url"],
                "error": res["error"] or "no products found (the search address may be different)"}
    if site_key(sug["url"].split("{")[0]) in _known_hosts():  # pressed twice: the other test was faster
        return {"id": sid, "status": "exists"}
    saved = db.add_store({**info, "name": sug["name"], "color": sug["color"], "verified": True, "kind": "shop"})
    return {"id": sid, "status": "added", "found": len(res["items"]), "search_url": saved["search_url"],
            "sample": [{k: i.get(k) for k in ("title", "price")} for i in res["items"][:2]]}


@app.post("/api/admin/stores/detect", dependencies=[Depends(require_admin)])
async def admin_detect(body: dict = Body(...)):
    """Takes pasted links (one per line), detects the platform, tests and saves the stores."""
    test_q = str(body.get("test_query") or "samsung").strip()[:120]
    urls = [u.strip() for u in str(body.get("urls") or "").replace(",", "\n").splitlines() if u.strip()][:30]
    settings = db.settings()
    existing = _known_hosts()

    async def one(url):
        try:
            info = await detect.analyse(fetcher.client(), url, fetcher.HTML_HEADERS)
        except Exception as e:  # noqa: BLE001
            return {"url": url, "error": f"could not analyse the link ({type(e).__name__})"}
        if site_key(info["homepage"]) in existing:
            return {"url": url, **info, "error": "the store is already in the list"}
        existing.add(site_key(info["homepage"]))  # the same site pasted twice is added once
        info, res = await try_new_store(info, (test_q,), settings)
        saved = None
        if body.get("save", True):
            kind = "sh" if body.get("kind") == "sh" or info.get("kind") == "sh" else "shop"
            saved = db.add_store({**info, "verified": bool(res["items"]), "kind": kind,
                                  "notes": info.get("notes")})
            if not res["items"]:
                db.update_store(saved["id"], {"enabled": False})
                saved["enabled"] = 0
        return {"url": url, **info, "found": len(res["items"]), "error": res["error"],
                "sample": [{k: i.get(k) for k in ("title", "price", "url")} for i in res["items"][:3]],
                "saved": saved}

    return {"results": await asyncio.gather(*(one(u) for u in urls))}


@app.put("/api/admin/stores/{store_id}", dependencies=[Depends(require_admin)])
async def admin_update_store(store_id: str, body: dict = Body(...)):
    check_store_fields(body, new=False)
    if "platform" in body and body["platform"] not in PLATFORMS:
        raise HTTPException(400, "Unknown platform")
    s = db.update_store(store_id, body)
    if not s:
        raise HTTPException(404, "Store not found")
    if {"search_url", "platform", "name", "color"} & set(body):
        fetcher.forget_store(store_id)
    return s


@app.delete("/api/admin/stores/{store_id}", dependencies=[Depends(require_admin)])
async def admin_delete_store(store_id: str):
    db.delete_store(store_id)
    if not db.store(store_id):
        feeds.detach(store_id)
    fetcher.forget_store(store_id)
    return {"ok": True}


@app.post("/api/admin/stores/{store_id}/test", dependencies=[Depends(require_admin)])
async def admin_test_store(store_id: str, body: dict = Body(default={})):
    s = db.store(store_id)
    if not s:
        raise HTTPException(404, "Store not found")
    q = str(body.get("q") or "").strip()[:120] or topics.test_word(s)
    res = await feeds.answer(s, q)
    if res:
        return {"q": q, "found": len(res["items"]), "error": res["error"], "seconds": round(res["seconds"], 2), "list": True,
                "sample": [{k: i.get(k) for k in ("title", "price", "old_price", "stock", "url")} for i in res["items"][:5]]}
    res = await fetcher.probe(s, q, db.settings())
    if res["items"]:
        db.update_store(store_id, {"verified": True})
        db.reset_store(store_id)
    return {"q": q, "found": len(res["items"]), "error": res["error"], "seconds": round(res["seconds"], 2),
            "status": res.get("status"), "url": res["url"], "final_url": res.get("final_url"),
            "page_title": res.get("page_title"), "bytes": res.get("bytes"), "hint": res.get("hint"), "protection": res.get("protection"),
            "sample": [{k: i.get(k) for k in ("title", "price", "old_price", "stock", "url")} for i in res["items"][:5]]}


@app.post("/api/admin/stores/{store_id}/reset", dependencies=[Depends(require_admin)])
async def admin_reset_store(store_id: str):
    db.reset_store(store_id)
    return {"ok": True}


# ---------- product lists (CSV / XML published by the stores) ----------

def feed_info(f: dict) -> dict:
    return {k: f.get(k) for k in ("store_id", "name", "color", "url", "count", "tried", "updated", "error")} | {"busy": feeds.busy(f["store_id"])}


def feed_address(value) -> str | None:
    url = str(value or "").strip()
    if not url:
        return None
    if len(url) > 2000 or not re.match(r"https?://[^\s/]+", url):
        raise HTTPException(400, "The address of the list should start with https://")
    return url


_feed_tasks: set = set()


def read_feed_soon(store_id: str):
    task = asyncio.create_task(feeds.refresh(store_id))
    _feed_tasks.add(task)
    task.add_done_callback(_feed_tasks.discard)


@app.get("/api/admin/feeds", dependencies=[Depends(require_admin)])
async def admin_feeds():
    return [feed_info(f) for f in feeds.everything()]


@app.post("/api/admin/feeds", dependencies=[Depends(require_admin)])
async def admin_add_feed(body: dict = Body(...)):
    """A product list for a store that is already here (`store_id`) or for a new one (`name`)."""
    url = feed_address(body.get("url"))
    s = db.store(str(body.get("store_id") or ""))
    if body.get("store_id") and not s:
        raise HTTPException(404, "Store not found")
    if not s:
        name = str(body.get("name") or "").strip()[:60]
        if not name:
            raise HTTPException(400, "Write the name of the store")
        s = next((x for x in db.stores() if merchant_key(x["name"]) == merchant_key(name) and x["kind"] != "sh"), None)
    if not s:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "store"
        s = db.add_store({"name": name, "search_url": f"feed://{slug}/{{q}}", "platform": "feed", "verified": True})
    feeds.attach(s["id"], url)
    if url:
        read_feed_soon(s["id"])
    return {"store_id": s["id"], "name": s["name"]}


def known_feed(store_id: str) -> dict:
    f = feeds.get(store_id)
    if not f:
        raise HTTPException(404, "This store has no product list")
    return f


@app.post("/api/admin/feeds/{store_id}/refresh", dependencies=[Depends(require_admin)])
async def admin_refresh_feed(store_id: str):
    if not known_feed(store_id)["url"]:
        raise HTTPException(400, "This list was uploaded from a file; upload it again to update it")
    read_feed_soon(store_id)
    return {"ok": True}


@app.put("/api/admin/feeds/{store_id}/file", dependencies=[Depends(require_admin)])
async def admin_upload_feed(store_id: str, request: Request):
    known_feed(store_id)
    try:
        return {"count": await feeds.upload(store_id, request.stream())}
    except feeds.FeedError as e:
        db.x("UPDATE feeds SET error=? WHERE store_id=?", (str(e), store_id))
        raise HTTPException(400, f"The list was not read: {e}") from None


@app.delete("/api/admin/feeds/{store_id}", dependencies=[Depends(require_admin)])
async def admin_delete_feed(store_id: str):
    """Forget the list. A store that existed only through it goes too; any other is searched on its site again."""
    known_feed(store_id)
    feeds.detach(store_id)
    fetcher.forget_store(store_id)
    if (db.store(store_id) or {}).get("platform") == "feed":
        db.delete_store(store_id)
    return {"ok": True}


@app.get("/api/admin/hidden", dependencies=[Depends(require_admin)])
async def admin_hidden():
    return db.hidden_offers()


@app.post("/api/admin/hidden/clear", dependencies=[Depends(require_admin)])
async def admin_clear_hidden():
    db.clear_hidden()
    return {"ok": True}


@app.post("/api/admin/cache/clear", dependencies=[Depends(require_admin)])
async def admin_clear_cache():
    fetcher.clear_cache()
    return {"ok": True}


@app.post("/api/admin/searches/clear", dependencies=[Depends(require_admin)])
async def admin_clear_searches():
    db.clear_searches()
    return {"ok": True}


def backup_data() -> dict:
    keep = ("id", "name", "search_url", "platform", "color", "enabled", "comparator", "homepage", "notes", "builtin",
            "kind", "verified", "delivery", "free_from", "sells")
    return {"settings": db.settings(), "stores": [{k: s[k] for k in keep} for s in db.stores()],
            "feeds": [{"store_id": f["store_id"], "url": f["url"]} for f in feeds.everything()],
            "watches": [{"q": w["q"], "opts": w["opts"], "target": w["target"]} for w in db.watches()],
            "basket": [{k: i[k] for k in ("q", "qty", "opts")} for i in db.basket()],
            "saved_offers": [{k: o[k] for k in ("q", "url", "title", "store", "image", "price", "sh", "note")} for o in db.saved_offers()],
            "hidden_offers": [{"q": h["qn"], **{k: h[k] for k in ("url", "title", "store")}} for h in db.hidden_offers(db.MAX_HIDDEN)]}


BACKUP_DIR = os.path.join(db.DATA_DIR, "backups")
BACKUP_NAME = re.compile(r"pretradar-(\d{4}-\d\d-\d\d)\.json")
KEEP_BACKUPS = 7


def backups() -> list[dict]:
    """The daily backups, newest first."""
    if not os.path.isdir(BACKUP_DIR):
        return []
    names = sorted((n for n in os.listdir(BACKUP_DIR) if BACKUP_NAME.fullmatch(n)), reverse=True)
    return [{"name": n, "day": BACKUP_NAME.fullmatch(n)[1], "kb": max(1, round(os.path.getsize(os.path.join(BACKUP_DIR, n)) / 1024))} for n in names]


def daily_backup():
    """A copy of the settings, stores, watched, saved and hidden offers, once a day, next to the database."""
    path = os.path.join(BACKUP_DIR, f"pretradar-{db.local_time()}.json")
    if os.path.exists(path):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(backup_data(), f, ensure_ascii=False)
    os.replace(path + ".tmp", path)  # never a half-written backup
    for old in backups()[KEEP_BACKUPS:]:
        os.remove(os.path.join(BACKUP_DIR, old["name"]))


@app.get("/api/admin/backups", dependencies=[Depends(require_admin)])
async def admin_backups():
    return backups()


@app.post("/api/admin/backups/restore", dependencies=[Depends(require_admin)])
async def admin_restore(body: dict = Body(...)):
    name = str(body.get("name"))
    if name not in {b["name"] for b in backups()}:
        raise HTTPException(404, "This backup does not exist any more")
    try:
        with open(os.path.join(BACKUP_DIR, name), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise HTTPException(400, "This backup cannot be read") from None
    return await admin_import(data)


@app.get("/api/admin/export", dependencies=[Depends(require_admin)])
async def admin_export():
    data = backup_data()
    name = time.strftime("pretradar-backup-%Y-%m-%d.json")
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.post("/api/admin/import", dependencies=[Depends(require_admin)])
async def admin_import(body: dict = Body(...)):
    for part in ("stores", "watches", "hidden_offers", "saved_offers", "feeds", "basket"):
        if not isinstance(body.get(part) or [], list):
            raise HTTPException(400, f'The file is not a PretRadar export: "{part}" should be a list')
    if isinstance(body.get("settings"), dict):
        try:
            db.save_settings(body["settings"])
        except ValueError as e:
            raise HTTPException(400, f"The file has invalid settings: {e}") from None
    added, skipped, watches = 0, 0, 0
    have = {s["id"] for s in db.stores()}
    same_url = {s["search_url"]: s["id"] for s in db.stores()}
    ids = {sid: sid for sid in have}  # the id in the file -> the id here
    for s in body.get("stores") or []:
        try:
            if not isinstance(s, dict):
                raise HTTPException(400, "Not a store")
            was = str(s.get("id"))
            if s.get("id") not in have and s.get("search_url") in same_url:
                s["id"] = same_url[s["search_url"]]  # already here under another id (the same file imported twice)
            check_store_fields(s, new=s.get("id") not in have)
        except HTTPException:
            skipped += 1
            continue
        if s.get("platform") not in PLATFORMS:
            s["platform"] = "generic"
        if s.get("id") in have:
            db.update_store(s["id"], s)
            ids[was] = s["id"]
        else:
            new = db.add_store(s)
            ids[was] = new["id"]
            if "enabled" in s:  # a store that was off stays off
                db.update_store(new["id"], {"enabled": s["enabled"]})
            added += 1
    for f in body.get("feeds") or []:
        sid = ids.get(str(f.get("store_id"))) if isinstance(f, dict) else None
        try:
            if sid and not feeds.get(sid) and db.store(sid):
                feeds.attach(sid, feed_address(f.get("url")))
        except HTTPException:
            continue
    for w in body.get("watches") or []:
        if isinstance(w, dict) and str(w.get("q") or "").strip() and len(db.watches()) < MAX_WATCHES:
            target = w.get("target")
            db.add_watch(str(w["q"]).strip()[:120], watch_opts(w.get("opts")),
                         float(target) if isinstance(target, (int, float)) and 0 < target < math.inf else None)
            watches += 1
    for i in (body.get("basket") or [])[:db.MAX_BASKET]:
        if isinstance(i, dict) and len(str(i.get("q") or "").strip()) > 1 and len(db.basket()) < db.MAX_BASKET:
            try:  # its prices are asked when the list is refreshed
                db.basket_add(str(i["q"]).strip()[:120], quantity(i.get("qty", 1)), watch_opts(i.get("opts")))
            except HTTPException:
                continue
    for part, add, most in (("hidden_offers", api_hide, db.MAX_HIDDEN), ("saved_offers", api_save, db.MAX_SAVED)):
        for o in (body.get(part) or [])[:most]:
            try:
                await add(o if isinstance(o, dict) else {})
            except HTTPException:
                continue
    return {"ok": True, "added": added, "skipped": skipped, "watches": watches}


# ---------- pages ----------

_pages: dict[str, tuple[float, bytes, bytes, str]] = {}


def page(name: str, request: Request) -> Response:
    """A page, compressed (it matters on a phone) and answered with "not changed" when the browser already has it."""
    path = os.path.join(HERE, name)
    changed = os.path.getmtime(path)
    if name not in _pages or _pages[name][0] != changed:
        with open(path, "rb") as f:
            raw = f.read()
        _pages[name] = (changed, raw, gzip.compress(raw, 6), f'"{hashlib.sha1(raw).hexdigest()[:16]}"')
    _, raw, small, tag = _pages[name]
    headers = {"ETag": tag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if tag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    zipped = "gzip" in request.headers.get("accept-encoding", "")
    return Response(small if zipped else raw, media_type="text/html",
                    headers={**headers, "Content-Encoding": "gzip"} if zipped else headers)


@app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def admin_page(request: Request):
    return page("admin.html", request)


ICONS = {"favicon.ico": ("icon.svg", "image/svg+xml"), "icon-192.png": ("icon-192.png", "image/png"),
         "icon-512.png": ("icon-512.png", "image/png"),
         "figtree.woff2": ("figtree.woff2", "font/woff2"), "figtree-ext.woff2": ("figtree-ext.woff2", "font/woff2")}


@app.get("/favicon.ico")
@app.get("/icon-192.png")
@app.get("/icon-512.png")
@app.get("/figtree.woff2")
@app.get("/figtree-ext.woff2")
async def icon(request: Request):
    name, kind = ICONS[request.url.path.rsplit("/", 1)[-1]]
    with open(os.path.join(HERE, name), "rb") as f:
        return Response(f.read(), media_type=kind, headers={"Cache-Control": "max-age=86400"})


@app.get("/manifest.webmanifest")
async def manifest():
    """Lets a phone keep the app on its home screen."""
    return JSONResponse({"name": "PretRadar", "short_name": "PretRadar", "start_url": "./", "display": "standalone",
                         "share_target": {"action": "./", "method": "GET", "params": {"title": "title", "text": "text", "url": "link"}},
                         "background_color": "#f3f6fb", "theme_color": "#f3f6fb",
                         "icons": [{"src": f"icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in (192, 512)]},
                        media_type="application/manifest+json")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return page("index.html", request)
