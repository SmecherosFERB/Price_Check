"""PretRadar - cauta un produs in magazinele din Romania si arata cele mai ieftine oferte."""
import asyncio
import json
import os
import re
import time
import unicodedata
from urllib.parse import quote, quote_plus

import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
           "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
TIMEOUT = float(os.getenv("STORE_TIMEOUT", "15"))
CACHE_TTL = int(os.getenv("CACHE_TTL", "600"))

ACCESSORY_WORDS = {"husa", "huse", "carcasa", "folie", "sticla", "geam", "cablu", "incarcator",
                   "display", "ecran", "adaptor", "suport", "capac", "baterie", "piese",
                   "dopuri", "tips", "curea", "bratara", "protectie", "skin", "sticker",
                   "compatibil", "compatibila", "pentru"}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def parse_price(text) -> float | None:
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    t = re.sub(r"[^0-9,.]", "", str(text))
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def matches(title: str, query: str, allow_accessories: bool) -> bool:
    nt = norm(title)
    compact = nt.replace(" ", "")
    words = set(nt.split())
    for tok in norm(query).split():
        if tok not in words and tok not in compact:
            return False
    if not allow_accessories:
        qwords = set(norm(query).split())
        first = nt.split()[:3]
        if any(w in ACCESSORY_WORDS and w not in qwords for w in first):
            return False
    return True


# ---------- parsere per magazin ----------

def parse_emag(html: str):
    s = BeautifulSoup(html, "lxml")
    out = []
    for c in s.select("div.card-item.js-product-data"):
        try:
            d = json.loads(c.select_one("[data-product]")["data-product"])
            title, price = d.get("product_name"), d.get("price")
        except Exception:
            title = c.get("data-name")
            np = c.select_one(".product-new-price")
            price = parse_price(np.get_text("", strip=True)) / 100 if np else None
        img = c.select_one("img")
        stock = c.select_one("[class*=text-availability]")
        old = c.select_one(".pricing .rrp-lp30d-content, .product-old-price s")
        out.append({"title": title, "price": parse_price(price), "url": c.get("data-url"),
                    "image": img.get("src") if img else None,
                    "stock": stock.get_text(" ", strip=True) if stock else None,
                    "old_price": parse_price(old.get_text(" ", strip=True)) if old else None})
    return out


def parse_cel(html: str):
    s = BeautifulSoup(html, "lxml")
    out = []
    for c in s.select("div.product_data"):
        a = c.select_one("a.product_name")
        pr = c.select_one("span.price")
        if not a or not pr:
            continue
        img = c.select_one(".productListing-poza img")
        stock = c.select_one(".info_stoc")
        seller = c.select_one(".oferte_alternative .specialColor")
        out.append({"title": a.get_text(" ", strip=True), "url": a.get("href"),
                    "price": parse_price(pr.get("content") or pr.get_text()),
                    "image": img.get("src") if img else None,
                    "stock": stock.get_text(" ", strip=True).replace("Stoc:", "").strip() if stock else None,
                    "seller": seller.get_text(strip=True) if seller else None})
    return out


STORES = {
    "eMAG": {"url": lambda q: f"https://www.emag.ro/search/{quote(q)}", "parse": parse_emag,
             "color": "#005EB8"},
    "CEL.ro": {"url": lambda q: f"https://www.cel.ro/cauta/{quote_plus(q)}/", "parse": parse_cel,
               "color": "#E30613"},
}

_cache: dict[str, tuple[float, dict]] = {}


async def fetch_store(client: httpx.AsyncClient, name: str, cfg: dict, q: str):
    t0 = time.time()
    try:
        r = await client.get(cfg["url"](q), headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)
        if r.status_code != 200:
            return name, [], f"HTTP {r.status_code}", time.time() - t0
        items = cfg["parse"](r.text)
        for it in items:
            it["store"] = name
            it["color"] = cfg["color"]
        return name, items, None, time.time() - t0
    except Exception as e:  # noqa: BLE001
        return name, [], type(e).__name__, time.time() - t0


async def search(q: str, limit: int, accessories: bool) -> dict:
    key = f"{norm(q)}|{accessories}"
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        data = hit[1]
    else:
        async with httpx.AsyncClient(http2=False) as client:
            res = await asyncio.gather(*(fetch_store(client, n, c, q) for n, c in STORES.items()))
        offers, status = [], []
        for name, items, err, dt in res:
            good = [i for i in items if i.get("price") and i.get("title") and i.get("url")
                    and matches(i["title"], q, accessories)]
            offers += good
            status.append({"store": name, "found": len(items), "matched": len(good),
                           "error": err, "seconds": round(dt, 1)})
        seen, uniq = set(), []
        for o in sorted(offers, key=lambda o: o["price"]):
            if o["url"] in seen:
                continue
            seen.add(o["url"])
            uniq.append(o)
        data = {"offers": uniq, "stores": status, "cached_at": time.time()}
        if not any(s["error"] for s in status):  # nu tinem minte cautarile cu erori
            _cache[key] = (time.time(), data)
    return {"query": q, "total": len(data["offers"]), "offers": data["offers"][:limit],
            "stores": data["stores"], "cached_at": data["cached_at"]}


app = FastAPI(title="PretRadar")


@app.get("/api/search")
async def api_search(q: str = Query(..., min_length=2), limit: int = 10, accessories: bool = False):
    return await search(q.strip(), max(1, min(limit, 100)), accessories)


@app.get("/api/health")
async def health():
    return {"ok": True, "stores": list(STORES)}


@app.get("/", response_class=HTMLResponse)
async def index():
    with open(os.path.join(os.path.dirname(__file__), "index.html"), encoding="utf-8") as f:
        return f.read()
