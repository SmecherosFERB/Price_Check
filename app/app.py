"""PretRadar - cauta un produs in magazinele din Romania si arata cele mai ieftine oferte."""
import asyncio
import hashlib
import json
import os
import random
import re
from contextlib import asynccontextmanager
import statistics
import time
from urllib.parse import quote_plus

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

import db
import detect
import fetcher
from matching import (COLOR_OF, clean_query, correct_query, did_you_mean, fallback_queries, relaxed_query, is_accessory, is_out_of_stock, is_refurbished, model_name, norm,
                      missing_group, rank_suggestions, reject_reason, relevance, word_set)
from stores import BUILTIN_STORES, FIXED_TEMPLATES, PLATFORMS, parse_shopmania, parse_shopmania_offers

HERE = os.path.dirname(os.path.abspath(__file__))
REASON_ORDER = {"peste limita per magazin": 0, "altă culoare": 0, "resigilat / second-hand": 1, "accesoriu": 2, "alt model": 3,
                "duplicat": 4, "cuvânt blocat": 5, "fără stoc": 1, "anunț de cumpărare": 6,
                "defect / pentru piese": 6}

app = FastAPI(title="PretRadar", docs_url=None, redoc_url=None)


def _code_version() -> str:
    """Amprenta codului (primele 7 caractere): se schimba la fiecare actualizare din Dockge."""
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
    """Limita simpla pe IP pentru cautari, ca serverul sa nu poata fi folosit abuziv."""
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
    task = asyncio.create_task(watch_loop())
    yield
    task.cancel()


app.router.lifespan_context = lifespan


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api/admin") or request.url.path == "/admin":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


async def fetch_store(s: dict, q: str, settings: dict, use_cache: bool = True) -> dict:
    """Cauta intr-un magazin; daca textul complet nu da nimic, reincearca cu variante mai scurte (maxim 2)."""
    res = await fetcher.fetch(s, q, settings, use_cache=use_cache)
    if not settings.get("relaxed_retry", True):
        return res
    seconds = res.get("seconds", 0)
    for short in fallback_queries(q):
        if res.get("items") or res.get("error") or res.get("source") not in ("live", "cache"):
            break
        again = await fetcher.fetch(s, short, settings, use_cache=use_cache)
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
    """Magazinele care nu au raspuns (blocate, pe pauza, lente) primesc preturile lor de pe ShopMania.

    1) produsele ShopMania vandute de un singur magazin il numesc direct;
    2) pentru primele produse potrivite cu mai multe oferte deschidem pagina de oferte (cel mult N pagini).
    Ofertele gasite sunt marcate "prin ShopMania"; linkul duce la pagina ShopMania a produsului."""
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
    for it in matching:  # 1) oferta unui singur magazin: ShopMania spune care
        st = want.get(merchant_key(it.get("seller") or "")) if not it.get("price_from") else None
        if st:
            add(st, {k: it.get(k) for k in ("title", "price", "url", "image", "stock")})
    pages = sorted((it for it in matching if it.get("price_from") and re.search(r"shopmania\.ro/.+/p-", it["url"])),
                   key=lambda it: -relevance(it["title"], q))[:int(settings.get("comparator_fallback_pages") or 0)]
    left = deadline - time.time()
    if pages and left > 1.5:  # 2) paginile de oferte, doar daca mai avem timp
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
    """Cautare completa (fara streaming), folosita de produsele urmarite."""
    chosen = choose_stores(",".join(store_ids or []), bool(opts.get("sh")), ",".join(sh_ids or []),
                           opts.get("shops") is not False)
    opts = {**opts, "sh_ids": {s["id"] for s in chosen if s.get("kind") == "sh"}}
    names = {s["id"]: s["name"] for s in chosen}
    res = await asyncio.gather(*(fetch_store(s, q, settings) for s in chosen))
    results = {s["id"]: r for s, r in zip(chosen, res)}
    await comparator_fallback(q, results, chosen, settings, time.time() + float(settings["store_timeout"]))
    data = aggregate(q, results, opts, settings, names)
    data.pop("_all_titles", None)
    return data


async def notify(settings: dict, title: str, message: str, url: str | None = None):
    """Trimite o notificare: ntfy (text simplu), Discord (JSON) sau orice webhook (text)."""
    target = (settings.get("notify_url") or "").strip()
    if not target.startswith("http"):
        return False
    try:
        if "discord.com/api/webhooks" in target or "discordapp.com/api/webhooks" in target:
            await fetcher.client().post(target, json={"content": f"**{title}**\n{message}\n{url or ''}"}, timeout=10)
        else:
            headers = {"Title": title.encode("ascii", "ignore").decode(), "Tags": "moneybag"}
            if url:
                headers["Click"] = url
            await fetcher.client().post(target, content=message.encode(), headers=headers, timeout=10)
        return True
    except Exception:  # noqa: BLE001
        return False


async def refresh_watch(w: dict, settings: dict):
    o = w["opts"] or {}
    opts = parse_opts(5, o.get("per_store"), o.get("accessories"), o.get("refurb"), True, settings)
    data = await run_search(w["q"], {**opts, "sh": bool(o.get("sh")), "shops": o.get("shops")}, settings, set(o.get("stores") or []),
                            set(o.get("sh_stores") or []))
    best = next((x for x in data["offers"] if x["url"] == data["best_url"]), None)
    old = w.get("best")
    db.update_watch(w["id"], best, data["total"])
    if not best:
        return
    db.record_prices([best])
    price, target = best["price"], w.get("target")
    hit_now = target and price <= target and not (old is not None and old <= target)
    drop = old and price < old and (old - price) / old * 100 >= float(settings["notify_drop_percent"])
    back = bool(w.get("last_run")) and not w.get("offers")  # la verificarea trecuta nu era nicaieri in stoc
    if hit_now or drop or back:
        why = (f"a ajuns la ținta de {target:.2f} lei" if hit_now else
               f"a scăzut de la {old:.2f} lei" if drop else "e din nou disponibil")
        await notify(settings, f"PretRadar: {w['q']}",
                     f"{w['q']}: {price:.2f} lei la {best['store']} ({why}).", best["url"])


def local_hour() -> int:
    """Ora din Romania (serverul din Docker e de obicei pe UTC)."""
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime
        return datetime.now(ZoneInfo(os.getenv("TZ") or "Europe/Bucharest")).hour
    except Exception:  # noqa: BLE001 - fara baza de fusuri orare: ora serverului
        return time.localtime().tm_hour


async def watch_loop():
    """In fundal: reverifica produsele urmarite, cate unul, cu pauze (politicos cu magazinele)."""
    await asyncio.sleep(30)
    while True:
        try:
            settings = db.settings()
            hours = float(settings["watch_interval_hours"])
            db.cleanup(int(settings["keep_history_days"]))
            if hours > 0 and db.hour_allowed(settings.get("watch_hours", ""), local_hour()):
                for w in db.watches():
                    if time.time() - (w["last_run"] or 0) >= hours * 3600:
                        await refresh_watch(w, settings)
                        await asyncio.sleep(random.uniform(20, 60))  # distantate, nu in rafala
        except Exception:  # noqa: BLE001 - bucla nu trebuie sa se opreasca
            pass
        await asyncio.sleep(300)


_failed_logins: dict[str, list[float]] = {}
LOGIN_MAX_FAILS, LOGIN_WINDOW = 10, 600


def auth_enabled() -> bool:
    """Implicit adminul e deschis (aplicatia sta pe un server privat). Parola se cere doar cu ADMIN_AUTH=on."""
    return os.getenv("ADMIN_AUTH", "off").strip().lower() in ("1", "on", "true", "yes", "da")


def require_admin(request: Request, cred: HTTPBasicCredentials | None = Depends(security)):
    if not auth_enabled():
        return True
    ip = request.client.host if request.client else "?"
    now = time.time()
    fails = [t for t in _failed_logins.get(ip, []) if now - t < LOGIN_WINDOW]
    if len(fails) >= LOGIN_MAX_FAILS:
        wait = int(LOGIN_WINDOW - (now - fails[0])) // 60 + 1
        raise HTTPException(429, f"Prea multe parole greșite. Încearcă din nou peste {wait} min.")
    if cred is None or not db.check_admin_password(cred.password):
        fails.append(now)
        _failed_logins[ip] = fails
        fetcher.log_event({"name": "Admin"}, "warn", f"parolă greșită de la {ip} ({len(fails)}/{LOGIN_MAX_FAILS})")
        time.sleep(0.5)
        raise HTTPException(401, "Parolă greșită", headers={"WWW-Authenticate": 'Basic realm="PretRadar admin"'})
    _failed_logins.pop(ip, None)
    return True


# ---------- cautarea ----------

HIDDEN_KEYS = ("title", "url", "price", "store", "store_id", "reason", "missing")


def aggregate(q: str, results: dict, opts: dict, settings: dict, store_names: dict, final: bool = True) -> dict:
    """Din rezultatele brute ale magazinelor -> oferte filtrate, sortate, fara duplicate."""
    extra_acc = word_set(settings["extra_accessory_words"])
    blocked = word_set(settings["blocked_words"])
    offers, hidden, all_titles, status = [], [], [], []
    sh_ids = opts.get("sh_ids") or set()
    for sid, res in results.items():
        matched = 0
        is_sh = sid in sh_ids
        for raw in res["items"]:
            it = dict(raw)
            if not is_sh:  # titlurile din anunturi nu intra in autocompletare (sunt scrise de oricine)
                all_titles.append(it["title"])
            it["sh"] = is_sh
            it["refurbished"] = it.get("condition") == "second-hand" or is_refurbished(it["title"], q)
            it["out_of_stock"] = is_out_of_stock(it.get("stock"))
            reason = reject_reason(it["title"], q, opts["accessories"], extra_acc, blocked)
            if reason is None and is_sh:
                reason = sh_reject_reason(it["title"], it.get("url"))
            if reason is None and it["refurbished"] and not opts["refurb"] and not is_sh:
                reason = "resigilat / second-hand"
            if reason is None and it["out_of_stock"] and opts["in_stock"]:
                reason = "fără stoc"
            if reason:
                extra = {"missing": missing_group(it["title"], q)} if reason == "alt model" else {}
                hidden.append({**it, "reason": reason, **extra})
            else:
                it["score"] = relevance(it["title"], q)
                offers.append(it)
                matched += 1
        status.append({"id": sid, "store": store_names.get(sid, sid), "found": len(res["items"]),
                       "matched": matched, "error": res.get("error"), "seconds": round(res.get("seconds") or 0, 1),
                       "source": res.get("source"), "age": round(res["age"]) if res.get("age") else None,
                       "relaxed": res.get("relaxed"), "via": res.get("via")})

    # pretul suspect se calculeaza inainte de duplicate, ca la acelasi titlu sa ramana oferta credibila
    # (anunturile second hand sunt firesc mai ieftine: nu intra in mediana si nu sunt marcate suspecte)
    ref = sorted({(o["url"], o["price"]) for o in offers
                  if not o["out_of_stock"] and not o.get("price_from") and not o["sh"]})
    med = statistics.median([p for _, p in ref]) if len(ref) >= 3 else None
    # anunturile SH se compara intre ele: o "husa iPhone 13" de 80 lei printre telefoane de 1000 lei
    sh_ref = sorted({(o["url"], o["price"]) for o in offers if o["sh"]})
    sh_med = statistics.median([p for _, p in sh_ref]) if len(sh_ref) >= 4 else None
    ratio = float(settings["suspect_ratio"])
    for o in offers:
        m = sh_med if o["sh"] else med
        o["suspect"] = bool(m and o["price"] < m * ratio)

    offers.sort(key=lambda o: (o["out_of_stock"], o["suspect"], o["price"]))
    seen, uniq = set(), []
    for o in offers:
        keys = {("u", o["url"]), ("t", o["store_id"], norm(o["title"]))}
        if keys & seen:
            hidden.append({**o, "reason": "duplicat"})
            continue
        seen |= keys
        uniq.append(o)

    # aceeasi oferta in alte culori (acelasi magazin si pret): una singura, cu "+N culori"
    if not any(w in COLOR_OF for w in norm(q).split()):
        by_key, merged = {}, []
        for o in uniq:
            key = (o["store_id"], o["price"], " ".join(w for w in norm(o["title"]).split() if w not in COLOR_OF))
            first = by_key.get(key)
            if first is not None:
                first["colors"] = first.get("colors", 1) + 1
                hidden.append({**o, "reason": "altă culoare"})
                continue
            by_key[key] = o
            merged.append(o)
        uniq = merged

    # locurile per magazin merg intai la ofertele in stoc si cu pret credibil
    per, capped = {}, []
    for o in sorted(uniq, key=lambda o: (o["out_of_stock"], o["suspect"], o["price"])):
        per[o["store_id"]] = per.get(o["store_id"], 0) + 1
        if opts["per_store"] and per[o["store_id"]] > opts["per_store"]:
            hidden.append({**o, "reason": "peste limita per magazin"})
        else:
            capped.append(o)
    capped.sort(key=lambda o: (o["out_of_stock"], o["price"]))

    best = next((o for o in capped if not o["out_of_stock"] and not o["suspect"]), None)
    counts: dict[str, int] = {}
    for h in hidden:
        counts[h["reason"]] = counts.get(h["reason"], 0) + 1
    hidden.sort(key=lambda h: (REASON_ORDER.get(h["reason"], 9), h["price"]))
    prices = [o["price"] for o in capped if not o["out_of_stock"]]
    return {
        "query": q, "total": len(capped), "offers": capped[:opts["limit"]], "stores": status,
        "best_url": best["url"] if best else None,
        "summary": {"min": min(prices) if prices else None, "max": max(prices) if prices else None,
                    "median": statistics.median(prices) if prices else None, "offers": len(capped),
                    "stores_with_offers": len({o["store_id"] for o in capped})},
        "hidden": {"counts": counts, "items": [{k: h.get(k) for k in HIDDEN_KEYS if h.get(k) is not None}
                                               for h in hidden[:200]]},
        "did_you_mean": did_you_mean(q, all_titles + db.names_like(norm(q).split()[:1], 300))
        if final and not capped else [],
        "broader": (relaxed_query(q) or (" ".join(q.split()[:-1]) if len(q.split()) >= 3 else None))
        if final and not capped else None,
        "_all_titles": all_titles,
    }


SH_WANTED = re.compile(r"^\W*(cump[aă]r(?:[aă]m)?|caut|achizi[tț]ion(?:ez|[aă]m)|schimb)\b", re.I)
SH_BROKEN = re.compile(r"\b(pentru|pt\.?|doar pt\.?|doar pentru)\s+piese\b|\bdefect[aă]?\b|\bspart[aă]?\b|"
                       r"icloud\s+blocat|blocat\s+(?:in\s+)?icloud|\bnu\s+porne[sș]te\b", re.I)


def sh_reject_reason(title: str, url: str | None = None) -> str | None:
    """Anunturi care nu sunt de vanzare ("Cumpar iPhone") sau produse stricate."""
    if SH_WANTED.search(title) or (url and "/achizitii/" in url):
        return "anunț de cumpărare"
    if SH_BROKEN.search(title):
        return "defect / pentru piese"
    return None


def finish(q: str, data: dict, opts: dict):
    """La final: istoric de pret, nume pentru autocompletare, jurnalul cautarilor."""
    titles = data.pop("_all_titles", [])
    try:
        hist = db.price_history([o["url"] for o in data["offers"]])
        for o in data["offers"]:
            h = hist.get(o["url"])
            if h and h["days"] >= 2:
                o["history"] = h
        db.record_prices([o for o in data["offers"] if not o.get("price_from") and not o.get("via")])
        names = [model_name(t) for t in [o["title"] for o in data["offers"] if not o.get("sh")] + titles[:300]
                 if not is_accessory(t, q)]
        db.remember_names([(norm(n), n) for n in names if len(norm(n)) >= 4])
        db.log_search(q, norm(q), data["total"])
    except Exception:  # noqa: BLE001 - istoricul nu trebuie sa strice cautarea
        pass
    return data


def choose_stores(stores: str = "", sh: bool = False, sh_stores: str = "", shops: bool = True) -> list[dict]:
    """Magazinele (toate sau cele bifate) + site-urile second hand, doar cand butonul SH e pornit."""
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


@app.get("/api/search")
async def api_search(request: Request, q: str = Query(..., min_length=2, max_length=120), limit: int | None = None,
                     per_store: int | None = None, accessories: bool | None = None, refurb: bool | None = None,
                     in_stock: bool | None = None, stores: str = "", stream: bool = False, fresh: bool = False,
                     exact: bool = False, sh: bool = False, sh_stores: str = "", shops: bool = True):
    q = clean_query(" ".join(q.split()))
    settings = db.settings()
    typed = q
    if not exact and settings.get("autocorrect", True):
        q = correct_query(q, db.vocabulary())
    corrected_from = typed if q != typed else None
    ip = request.client.host if request.client else "?"
    if rate_limited(ip, int(settings["api_rate_per_minute"])):
        raise HTTPException(429, "Prea multe căutări într-un minut. Încearcă din nou puțin mai târziu.")
    opts = parse_opts(limit, per_store, accessories, refurb, in_stock, settings)
    chosen = choose_stores(stores, sh, sh_stores, shops)
    if not chosen:
        raise HTTPException(400, "Nu e selectat niciun magazin sau site second hand.")
    opts["sh_ids"] = {s["id"] for s in chosen if s.get("kind") == "sh"}
    names = {s["id"]: s["name"] for s in chosen}

    async def run_one(s):
        return s["id"], await fetch_store(s, q, settings, use_cache=not fresh)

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
                        results[s["id"]] = {"items": [], "error": "prea lent (oprit)", "seconds": 0, "source": "live"}
                break
        return results

    async def collect_all(on_update=None):
        results = await collect(on_update)
        # magazinele blocate primesc preturile de pe ShopMania (cu o mica marja peste timpul cautarii)
        await comparator_fallback(q, results, chosen, settings, max(deadline, time.time() + 4))
        return results

    if not stream:
        results = await collect_all()
        return {**finish(q, aggregate(q, results, opts, settings, names), opts), "corrected_from": corrected_from}

    queue: asyncio.Queue = asyncio.Queue()

    async def on_update(results, remaining):
        data = aggregate(q, results, opts, settings, names, final=False)
        data.pop("_all_titles", None)
        data["hidden"]["items"] = []  # lista completa vine la final; aici doar numerele
        await queue.put({"type": "partial", "remaining": remaining, "total_stores": len(chosen), **data,
                         "corrected_from": corrected_from})

    async def producer():
        results = await collect_all(on_update)
        data = finish(q, aggregate(q, results, opts, settings, names), opts)
        await queue.put({"type": "final", "remaining": 0, "total_stores": len(chosen), **data,
                         "corrected_from": corrected_from})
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
            if not task.done():
                task.cancel()

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def web_suggestions(q: str) -> list[str]:
    c = fetcher.client()

    async def autocomplete():
        r = await c.get(f"https://www.shopmania.ro/autocomplete?q={quote_plus(q)}",
                        headers={**fetcher.JSON_HEADERS, "X-Requested-With": "XMLHttpRequest"}, timeout=3.5)
        return [x.get("text", "") for x in r.json() if isinstance(x, dict)]

    async def products():
        r = await c.get(f"https://www.shopmania.ro/shopping?q={quote_plus(q)}", headers=fetcher.HTML_HEADERS,
                        timeout=3.5)
        return [i["title"] for i in parse_shopmania(r.text, str(r.url))]

    out = []
    for res in await asyncio.gather(autocomplete(), products(), return_exceptions=True):
        if isinstance(res, list):
            out += res
    return out


_suggest_cache: dict[str, tuple[float, list]] = {}


@app.get("/api/suggest")
async def api_suggest(q: str = Query("", max_length=100)):
    q = q.strip()
    if db.settings().get("autocorrect", True) and len(q.split()) > 1:
        # corectam cuvintele deja scrise complet; ultimul poate fi inca pe jumatate
        head, last = q.rsplit(" ", 1)
        q = f"{correct_query(head, db.vocabulary())} {last}"
    words = norm(q).split()
    if not words or len("".join(words)) < 2:
        popular = [p["q"] for p in db.popular_searches(8)]
        return {"query": q, "suggestions": [], "popular": popular}
    local = db.names_like(words[:-1] + ([words[-1]] if len(words[-1]) >= 2 else []))
    local += [p["q"] for p in db.popular_searches(200)]
    remote = []
    if db.settings()["suggest_from_web"]:
        key = " ".join(words)
        hit = _suggest_cache.get(key)
        if hit and time.time() - hit[0] < 3600:
            remote = hit[1]
        else:
            remote = await web_suggestions(q)
            _suggest_cache[key] = (time.time(), remote)
            if len(_suggest_cache) > 2000:
                _suggest_cache.pop(next(iter(_suggest_cache)))
    pool = [n for n in local + remote if not is_accessory(n, q)]
    return {"query": q, "suggestions": rank_suggestions(q, pool, limit=8)}


@app.get("/api/watches")
async def api_watches():
    return db.watches()


@app.post("/api/watches")
async def api_add_watch(body: dict = Body(...)):
    q = clean_query(" ".join(str(body.get("q") or "").split()))
    if len(q) < 2:
        raise HTTPException(400, "Căutare prea scurtă")
    if not body.get("exact") and db.settings().get("autocorrect", True):
        q = correct_query(q, db.vocabulary())
    target = body.get("target")
    try:
        target = float(str(target).replace(",", ".")) if target not in (None, "") else None
    except ValueError:
        raise HTTPException(400, "Prețul țintă trebuie să fie un număr (ex: 2500)") from None
    if target is not None and target <= 0:
        target = None
    opts = {k: body.get(k) for k in ("stores", "per_store", "accessories", "refurb", "sh", "sh_stores", "shops")}
    wid = db.add_watch(q, opts, target)
    w = next(x for x in db.watches() if x["id"] == wid)
    await refresh_watch(w, db.settings())
    return next(x for x in db.watches() if x["id"] == wid)


@app.post("/api/watches/{watch_id}/refresh")
async def api_refresh_watch(watch_id: int):
    w = next((x for x in db.watches() if x["id"] == watch_id), None)
    if not w:
        raise HTTPException(404, "Nu există")
    await refresh_watch(w, db.settings())
    return next(x for x in db.watches() if x["id"] == watch_id)


@app.delete("/api/watches/{watch_id}")
async def api_delete_watch(watch_id: int):
    db.delete_watch(watch_id)
    return {"ok": True}


@app.get("/api/offers")
async def api_offers(url: str, q: str = ""):
    """Ofertele individuale ale unui produs ShopMania ("de la X lei, N oferte"), cu livrare."""
    from urllib.parse import urlparse
    host = urlparse(url).netloc
    if urlparse(url).scheme != "https" or not (host == "www.shopmania.ro" or host == "shopmania.ro"):
        raise HTTPException(400, "Doar pagini de produs ShopMania")
    settings = db.settings()
    offers = await fetcher.fetch_page(url, settings, parse_shopmania_offers)
    if offers is None:
        raise HTTPException(502, "ShopMania nu a răspuns. Încearcă din nou puțin mai târziu.")
    offers = [dict(o) for o in offers]
    for o in offers:
        o["match"] = not q or reject_reason(o["title"], q, False, word_set(settings["extra_accessory_words"])) is None
        o["out_of_stock"] = is_out_of_stock(o.get("stock"))
    offers.sort(key=lambda o: (not o["match"], o["out_of_stock"], o["total"] if o["total"] is not None else o["price"]))
    return {"url": url, "offers": offers}


@app.get("/api/history")
async def api_history(url: str):
    return {"url": url, "points": db.history_points(url)}


@app.get("/api/stores")
async def api_stores():
    return [{"id": s["id"], "name": s["name"], "color": s["color"], "verified": bool(s["verified"]),
             "comparator": bool(s["comparator"]), "kind": s.get("kind") or "shop",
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
            "zero": db.zero_result_searches(15), "version": VERSION, "started": STARTED,
            "auth": auth_enabled(), "default_password": auth_enabled() and db.admin_password_is_default(), "events": list(fetcher.EVENTS)[:60]}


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
    ok = await notify(db.settings(), "PretRadar", "Test: notificările funcționează.", None)
    if not ok:
        raise HTTPException(400, "Nu am putut trimite. Verifică adresa de notificare din setări.")
    return {"ok": True}


@app.post("/api/admin/stores/disable-blocked", dependencies=[Depends(require_admin)])
async def admin_disable_blocked():
    n = 0
    for s in db.stores(enabled_only=True):
        if (s["last_error"] or "").startswith(("blocat", "în pauză")) and not s["last_ok"]:
            db.update_store(s["id"], {"enabled": False})
            n += 1
    return {"disabled": n}


@app.post("/api/admin/password", dependencies=[Depends(require_admin)])
async def admin_password(body: dict = Body(...)):
    pw = str(body.get("password") or "")
    if len(pw) < 6:
        raise HTTPException(400, "Parola trebuie să aibă minim 6 caractere")
    db.set_admin_password(pw)
    return {"ok": True}


@app.get("/api/admin/stores", dependencies=[Depends(require_admin)])
async def admin_stores():
    now = time.time()
    return {"stores": [{**s, "paused": (s["cooldown_until"] or 0) > now} for s in db.stores()],
            "platforms": {k: v["label"] for k, v in PLATFORMS.items()}}


def check_store_fields(body: dict, new: bool):
    """Adresa de cautare: http(s) cu {q}; culoarea: #rrggbb (intra in pagina, deci o verificam)."""
    if new and not (body.get("name") or "").strip():
        raise HTTPException(400, "Magazinul trebuie să aibă un nume")
    if new or "search_url" in body:
        url = detect.normalize_search_url(body.get("search_url") or "") or ""
        if not url.startswith(("https://", "http://")) or "{q" not in url:
            raise HTTPException(400, "Lipește adresa unei căutări, de ex. https://magazin.ro/cauta?q=samsung "
                                     "(sau scrie {q} în locul cuvântului căutat)")
        body["search_url"] = url
    if "kind" in body:
        body["kind"] = "sh" if body["kind"] == "sh" else "shop"
    if body.get("color") and not re.fullmatch(r"#[0-9a-fA-F]{3,8}", body["color"]):
        raise HTTPException(400, "Culoarea trebuie să fie de forma #1A73E8")


@app.post("/api/admin/stores", dependencies=[Depends(require_admin)])
async def admin_add_store(body: dict = Body(...)):
    check_store_fields(body, new=True)
    if body.get("platform") not in PLATFORMS:
        body["platform"] = "generic"
    return db.add_store(body)


@app.post("/api/admin/stores/detect", dependencies=[Depends(require_admin)])
async def admin_detect(body: dict = Body(...)):
    """Primeste linkuri lipite (unul pe rand), gaseste platforma, testeaza si salveaza magazinele."""
    test_q = (body.get("test_query") or "samsung").strip()
    urls = [u.strip() for u in str(body.get("urls") or "").replace(",", "\n").splitlines() if u.strip()][:30]
    settings = db.settings()
    existing = {detect.base_of(s["homepage"] or s["search_url"]).replace("www.", "") for s in db.stores()}

    async def one(url):
        try:
            info = await detect.analyse(fetcher.client(), url, fetcher.HTML_HEADERS)
        except Exception as e:  # noqa: BLE001
            return {"url": url, "error": f"nu am putut analiza linkul ({type(e).__name__})"}
        if info["homepage"].replace("www.", "") in existing:
            return {"url": url, **info, "error": "magazinul există deja în listă"}
        trial = {"id": "_test", "name": info["name"], "color": "#607D8B", **info}
        res = await fetcher.fetch(trial, test_q, settings, use_cache=False, respect_cooldown=False)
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
        raise HTTPException(400, "Platformă necunoscută")
    s = db.update_store(store_id, body)
    if not s:
        raise HTTPException(404, "Magazin inexistent")
    return s


@app.delete("/api/admin/stores/{store_id}", dependencies=[Depends(require_admin)])
async def admin_delete_store(store_id: str):
    db.delete_store(store_id)
    return {"ok": True}


@app.post("/api/admin/stores/{store_id}/test", dependencies=[Depends(require_admin)])
async def admin_test_store(store_id: str, body: dict = Body(default={})):
    s = db.store(store_id)
    if not s:
        raise HTTPException(404, "Magazin inexistent")
    q = (body.get("q") or "samsung").strip()
    res = await fetcher.probe(s, q, db.settings())
    if res["items"]:
        db.update_store(store_id, {"verified": True})
        db.reset_store(store_id)
    return {"found": len(res["items"]), "error": res["error"], "seconds": round(res["seconds"], 2),
            "status": res.get("status"), "url": res["url"], "final_url": res.get("final_url"),
            "page_title": res.get("page_title"), "bytes": res.get("bytes"), "hint": res.get("hint"), "protection": res.get("protection"),
            "sample": [{k: i.get(k) for k in ("title", "price", "old_price", "stock", "url")} for i in res["items"][:5]]}


@app.post("/api/admin/stores/{store_id}/reset", dependencies=[Depends(require_admin)])
async def admin_reset_store(store_id: str):
    db.reset_store(store_id)
    return {"ok": True}


@app.post("/api/admin/cache/clear", dependencies=[Depends(require_admin)])
async def admin_clear_cache():
    fetcher.clear_cache()
    return {"ok": True}


@app.get("/api/admin/export", dependencies=[Depends(require_admin)])
async def admin_export():
    keep = ("id", "name", "search_url", "platform", "color", "enabled", "comparator", "homepage", "notes", "builtin")
    data = {"settings": db.settings(), "stores": [{k: s[k] for k in keep} for s in db.stores()],
            "watches": [{"q": w["q"], "opts": w["opts"], "target": w["target"]} for w in db.watches()]}
    name = time.strftime("pretradar-backup-%Y-%m-%d.json")
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.post("/api/admin/import", dependencies=[Depends(require_admin)])
async def admin_import(body: dict = Body(...)):
    if isinstance(body.get("settings"), dict):
        try:
            db.save_settings(body["settings"])
        except ValueError as e:
            raise HTTPException(400, f"Fișierul are setări invalide: {e}") from None
    added, skipped, watches = 0, 0, 0
    have = {s["id"] for s in db.stores()}
    for s in body.get("stores") or []:
        try:
            check_store_fields(s, new=s.get("id") not in have)
        except HTTPException:
            skipped += 1
            continue
        if s.get("platform") not in PLATFORMS:
            s["platform"] = "generic"
        if s.get("id") in have:
            db.update_store(s["id"], s)
        else:
            db.add_store(s)
            added += 1
    for w in body.get("watches") or []:
        if isinstance(w, dict) and str(w.get("q") or "").strip():
            db.add_watch(str(w["q"]).strip(), w.get("opts") or {}, w.get("target"))
            watches += 1
    return {"ok": True, "added": added, "skipped": skipped, "watches": watches}


# ---------- pagini ----------

def page(name: str) -> str:
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


@app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def admin_page():
    return page("admin.html")


@app.get("/favicon.ico")
async def favicon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" '
           'fill="#10b981"/><path d="M9 23V9h7a5 5 0 010 10h-4" stroke="#fff" stroke-width="3" fill="none" '
           'stroke-linecap="round"/></svg>')
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})


@app.get("/", response_class=HTMLResponse)
async def index():
    return page("index.html")

