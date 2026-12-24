"""Product lists (feeds): the CSV or XML files that stores publish themselves, with every product and its price.

A store with a list is searched here, in our own database, so the site is not asked anything during a search. The file is
read from its address a few times a day at most, or uploaded by hand. The address often holds a private key, so it never
appears in the log, in error texts or outside the admin."""
import asyncio
import csv
import gzip
import hashlib
import html
import json
import os
import re
import tempfile
import time
import unicodedata
import zipfile
from datetime import datetime, timezone

import httpx
from lxml import etree

import db
import fetcher
import matching
from stores import FX_RON, said_once, stock_en

MAX_FILE = 400 * 1024 * 1024       # what we download, and separately what a compressed file may unpack to (x4)
MAX_PRODUCTS = 400_000
CANDIDATES, RETURNED = 5000, 150
BATCH = 1000
csv.field_size_limit(5 * 1024 * 1024)

ITEM_TAGS = ("item", "product", "entry", "shopitem", "produs", "offer")
# our name -> the names seen in such files, the best one first (Google Merchant, affiliate networks, store exports)
COLUMNS = {
    "title": ("title", "product title", "product name", "name", "nume", "nume produs", "denumire", "denumire produs", "titlu", "productname"),
    "sale": ("sale price", "special price", "pret redus cu tva", "pret redus", "pret promotional", "pret promo", "pret oferta", "discounted price"),
    "price": ("pret cu tva", "price with vat", "pret final", "price", "pret", "pret vanzare", "price vat", "current price"),
    "old": ("old price", "pret vechi", "pret intreg", "full price", "regular price", "list price", "prp"),
    "url": ("link", "product url", "product link", "url", "url produs", "link produs", "deeplink", "aff url", "aff code", "link afiliere", "affiliate link", "tracking link"),
    "image": ("image link", "image url", "image urls", "images", "image", "imagine", "url imagine", "imagini", "imgurl", "picture"),
    "stock": ("availability", "stock", "stoc", "disponibilitate", "in stock", "stock status"),
    "currency": ("currency", "moneda", "currencyid"),
    "brand": ("brand", "manufacturer", "producator", "marca", "vendor"),
    "seller": ("campaign name", "advertiser", "advertiser name", "merchant", "merchant name", "program name", "magazin"),
    "when": ("sale price effective date",),
    "condition": ("condition", "stare"),
}
_OUR_NAME = {n: (k, i) for k, names in COLUMNS.items() for i, n in enumerate(names)}


class FeedError(ValueError):
    """A problem to be told to the admin in these very words."""


def column_name(text: str) -> str:
    """"g:Sale_Price", "Preț redus" -> "sale price", "pret redus"."""
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"^\W*g:", "", _plain(text))).strip()


def _plain(text) -> str:
    text = str(text or "").split("}")[-1].lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def money(text) -> tuple[float | None, str | None]:
    """"1.499,00 lei" -> (1499.0, "RON"); "15.00 USD" -> (15.0, "USD")."""
    text = str(text or "").strip()
    m = re.search(r"\d[\d., \u00a0]*", text)
    if not m:
        return None, None
    num = re.sub(r"[ \u00a0]", "", m[0]).strip(".,")
    if "," in num and "." in num:
        num = num.replace("." if num.rfind(",") > num.rfind(".") else ",", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", num) and not num.startswith("0"):
        num = re.sub(r"[.,]", "", num)
    else:
        num = num.replace(",", ".")
    try:
        value = float(num)
    except ValueError:
        return None, None
    cur = re.search(r"\b(RON|LEI|EUR|USD|GBP|HUF)\b|[€$£]", text.upper())
    cur = {"LEI": "RON", "€": "EUR", "$": "USD", "£": "GBP"}.get(cur[0], cur[0]) if cur else None
    return (value if 0 < value < 10_000_000 else None), cur


def _sale_now(period: str | None) -> bool:
    """sale_price_effective_date: "2026-02-24T11:07+0100/2026-02-29T23:07+0100"."""
    try:
        start, end = (datetime.fromisoformat(p.strip()) for p in str(period).split("/"))
        now = datetime.now(timezone.utc)
        return all((a if a.tzinfo else a.replace(tzinfo=timezone.utc)) <= (b if b.tzinfo else b.replace(tzinfo=timezone.utc))
                   for a, b in ((start, now), (now, end)))
    except ValueError:
        return True


def _first_link(text) -> str | None:
    return next((u for u in re.split(r"[,|;\s]+(?=https?://)|\s+", str(text or "").strip().strip('[]"')) if re.match(r"https?://", u)), None)


def product(row: dict) -> dict | None:
    """One line of the file in the format of the app; None if it has no name, price or link."""
    title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(row.get("title") or ""))).split())[:300]
    url = _first_link(html.unescape(str(row.get("url") or "")))
    base, cur = money(row.get("price"))
    sale, cur2 = money(row.get("sale"))
    if sale and row.get("when") and base and not _sale_now(row["when"]):
        sale = None
    price = min(sale, base) if sale and base else sale or base
    old = max(v for v in (base, money(row.get("old"))[0], 0) if v is not None)
    if not title or not url or not price:
        return None
    cur = cur or cur2 or money("1 " + str(row.get("currency") or ""))[1] or "RON"
    if cur != "RON":
        if cur not in FX_RON:
            return None
        price, old = round(price * FX_RON[cur], 2), round(old * FX_RON[cur], 2)
    brand = " ".join(str(row.get("brand") or "").split())[:40]
    if brand and len(brand) > 1 and matching.norm(brand) not in matching.norm(title) and matching.norm(brand) in matching.BRANDS:
        title = f"{brand} {title}"  # "Galaxy S24 128GB" with the maker in another column
    stock = str(row.get("stock") or "").strip()
    key = _plain(stock).replace("_", " ")
    if key in {"0", "false", "no", "nu", "out of stock", "stoc epuizat", "indisponibil", "epuizat"}:
        stock = "Out of stock"
    elif key in {"1", "true", "yes", "da", "in stock", "instock"} or key.isdigit():
        stock = "In stock"
    out = {"title": said_once(title), "url": url, "price": price, "old_price": old if old > price * 1.005 else None,
           "image": _first_link(row.get("image")), "stock": stock_en(stock.replace("_", " "))[:60] if stock else None}
    if _plain(row.get("condition")).strip() in {"used", "refurbished", "second hand", "resigilat"}:
        out["title"] += " (refurbished)" if "refurb" in _plain(row["condition"]) else " (used)"
    seller = " ".join(str(row.get("seller") or "").split())[:60]
    if seller:
        out["seller"] = seller
    return out


def _pick(pairs) -> dict:
    """The known columns of a line; when two mean the same thing, the better name wins."""
    row, rank = {}, {}
    for name, value in pairs:
        ours = _OUR_NAME.get(name)
        if ours and value not in (None, "") and ours[1] < rank.get(ours[0], 99):
            row[ours[0]], rank[ours[0]] = value, ours[1]
    return row


def _need(names: set[str]):
    have = {_OUR_NAME[n][0] for n in names if n in _OUR_NAME}
    lacks = [w for w, ok in (("name", "title" in have), ("price", bool({"price", "sale"} & have)), ("link", "url" in have)) if not ok]
    if lacks:
        vat = " (the prices are without VAT)" if "price" in lacks and any("fara tva" in n or "without vat" in n for n in names) else ""
        raise FeedError(f"no column for the {' and the '.join(lacks)}{vat}. Columns found: {', '.join(sorted(names)[:15]) or 'none'}")


def read_csv(path: str):
    with open(path, "rb") as f:
        head = f.read(1024 * 1024)
    enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        head[:head.rfind(b"\n") + 1 or None].decode(enc)
    except UnicodeDecodeError:
        enc = "cp1250"
    with open(path, encoding=enc, errors="replace", newline="") as f:
        lines = (line.replace("\0", "") for line in f)
        first = next((line for line in lines if line.strip()), "")
        delim = max(",;\t|", key=first.count)
        names = [column_name(c) for c in next(csv.reader([first], delimiter=delim), [])]
        _need(set(names))
        for row in csv.reader(lines, delimiter=delim):
            yield _pick(zip(names, row))


def read_xml(path: str):
    names: set[str] = set()
    found = False
    tags = [f"{{*}}{t}" for t in ITEM_TAGS] + [f"{{*}}{t.capitalize()}" for t in ITEM_TAGS] + ["{*}SHOPITEM", "{*}PRODUCT", "{*}ITEM"]
    for _, el in etree.iterparse(path, events=("end",), tag=tags, resolve_entities=False, no_network=True, load_dtd=False,
                                 huge_tree=False, recover=True):
        pairs, inner = [], []
        for child in el:
            if not isinstance(child.tag, str):
                continue
            name = column_name(child.tag)
            pairs.append((name, "".join(child.itertext()).strip() or child.get("href") or ""))
            for part in (child, *child):  # <price currency="RON">, and <variant><price>…</price></variant>
                if isinstance(part.tag, str) and part.get("currency"):
                    inner.append(("currency", part.get("currency")))
            if len(child) and name not in _OUR_NAME:
                inner += [(column_name(p.tag), "".join(p.itertext()).strip()) for p in child if isinstance(p.tag, str)]
        said = {_OUR_NAME[n][0] for n, _ in pairs if n in _OUR_NAME}
        pairs += [(n, v) for n, v in inner if n in _OUR_NAME and _OUR_NAME[n][0] not in said]
        names |= {n for n, _ in pairs}
        row = _pick(pairs)
        if "title" in row or "url" in row:
            found = True
            yield row
        el.clear()
        while el.getparent() is not None and el.getprevious() is not None:  # already read: free the memory
            del el.getparent()[0]
    if not found or not {"price", "sale"} & {_OUR_NAME[n][0] for n in names if n in _OUR_NAME}:
        _need(names)


def unpack(path: str) -> str:
    """The file itself, or the first list inside a .gz / .zip."""
    with open(path, "rb") as f:
        head = f.read(4)
    if head[:2] == b"\x1f\x8b":
        source = gzip.open(path, "rb")
    elif head == b"PK\x03\x04":
        archive = zipfile.ZipFile(path)
        name = next((n for n in archive.namelist() if n.lower().endswith((".csv", ".xml", ".txt", ".tsv"))), None)
        if not name:
            raise FeedError("the zip holds no .csv or .xml file")
        source = archive.open(name)
    else:
        return path
    size = 0
    with source, open(path + ".out", "wb") as out:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_FILE * 4:
                raise FeedError("the file is too large once unpacked")
            out.write(chunk)
    return path + ".out"


def read_file(path: str):
    """All the lines of a list, whatever its format."""
    path = unpack(path)
    with open(path, "rb") as f:
        head = f.read(4096).lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if not head:
        raise FeedError("the file is empty")
    if head.startswith((b"<!doctype html", b"<html")):
        raise FeedError("this address opens a web page, not a list of products")
    if head.startswith((b"{", b"[")):
        raise FeedError("JSON lists are not supported; choose CSV or XML")
    if head.startswith(b"%pdf") or b"\0\0\0" in head:
        raise FeedError("not a CSV or XML file")
    yield from read_xml(path) if head.startswith(b"<") else read_csv(path)


# ---------- the database ----------

def get(store_id: str) -> dict | None:
    r = db.q("SELECT * FROM feeds WHERE store_id=?", (store_id,))
    return dict(r[0]) if r else None


def everything() -> list[dict]:
    return [dict(r) for r in db.q("SELECT f.*, s.name, s.color, s.platform FROM feeds f JOIN stores s ON s.id=f.store_id ORDER BY s.name")]


def attach(store_id: str, url: str | None):
    """This store is searched in its list from now on (as soon as the list is read)."""
    db.x("INSERT INTO feeds(store_id, url) VALUES(?,?) ON CONFLICT(store_id) DO UPDATE SET url=excluded.url, etag=NULL, modified=NULL, tried=NULL",
         (store_id, url or None))


def detach(store_id: str):
    with db.transaction() as c:
        c.execute("DELETE FROM feeds WHERE store_id=?", (store_id,))
        c.execute("DELETE FROM feed_items WHERE store_id=?", (store_id,))


def load(store_id: str, path: str) -> int:
    """Read a file into the database. The old list stays in use until the new one is complete."""
    gen = int(time.time() * 1000)
    count, seen, batch = 0, set(), []

    def flush():
        with db.transaction() as c:
            c.executemany("INSERT INTO feed_items(store_id, gen, words, data) VALUES(?,?,?,?)", batch)
        batch.clear()
        time.sleep(0.002)  # let the searches through

    try:
        for row in read_file(path):
            p = product(row)
            if not p or (key := hash((p["title"], p["price"], p["url"]))) in seen:
                continue
            seen.add(key)
            batch.append((store_id, gen, matching.norm(p["title"]), json.dumps(p, ensure_ascii=False)))
            count += 1
            if len(batch) >= BATCH:
                flush()
            if count >= MAX_PRODUCTS:
                break
        if batch:
            flush()
        if not count:
            raise FeedError("no product with a name, a price and a link")
    except BaseException as e:
        db.x("DELETE FROM feed_items WHERE store_id=? AND gen=?", (store_id, gen))
        if isinstance(e, (FeedError, asyncio.CancelledError)) or not isinstance(e, Exception):
            raise
        raise FeedError(f"the file could not be read ({type(e).__name__})") from None
    with db.transaction() as c:
        if not c.execute("UPDATE feeds SET gen=?, count=?, updated=?, error=NULL WHERE store_id=?", (gen, count, time.time(), store_id)).rowcount:
            gen = -1  # the store was deleted meanwhile
        c.execute("DELETE FROM feed_items WHERE store_id=? AND gen<>?", (store_id, gen))
    return count


_busy: set[str] = set()
_one = asyncio.Lock()


def _workfile() -> str:
    os.makedirs(db.DATA_DIR, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="feed-", dir=db.DATA_DIR)
    os.close(fd)
    return path


def _clean(path: str):
    for p in (path, path + ".out"):
        if os.path.exists(p):
            os.remove(p)


async def save_stream(chunks, path: str):
    size = 0
    with open(path, "wb") as f:
        async for chunk in chunks:
            size += len(chunk)
            if size > MAX_FILE:
                raise FeedError(f"the file is larger than {MAX_FILE // 1024 // 1024} MB")
            f.write(chunk)


async def refresh(store_id: str) -> dict | None:
    """Download the list again, if it changed since the last time."""
    feed = get(store_id)
    if not feed or not feed["url"] or store_id in _busy:
        return feed
    _busy.add(store_id)
    path = _workfile()
    error = None
    try:
        async with _one:
            db.x("UPDATE feeds SET tried=? WHERE store_id=?", (time.time(), store_id))
            headers = {**fetcher.HTML_HEADERS, "Accept": "text/csv,application/xml,text/xml,*/*;q=0.8"}
            if feed["count"]:
                headers |= {h: feed[k] for h, k in (("If-None-Match", "etag"), ("If-Modified-Since", "modified")) if feed[k]}
            async with asyncio.timeout(1200), fetcher.client().stream("GET", feed["url"], headers=headers, extensions={"large": True},
                                                                      timeout=httpx.Timeout(30, read=90)) as r:
                if r.status_code == 304:
                    db.x("UPDATE feeds SET updated=?, error=NULL WHERE store_id=?", (time.time(), store_id))
                    return get(store_id)
                if r.status_code != 200:
                    raise FeedError("the address was not found (404)" if r.status_code == 404 else fetcher.explain(r.status_code))
                await save_stream(r.aiter_bytes(), path)
                etag, modified = r.headers.get("etag"), r.headers.get("last-modified")
            await asyncio.to_thread(load, store_id, path)
            db.x("UPDATE feeds SET etag=?, modified=? WHERE store_id=?", (etag, modified, store_id))
            fetcher.forget_store(store_id)
    except FeedError as e:
        error = str(e)
    except TimeoutError:
        error = "timed out"
    except Exception as e:  # noqa: BLE001 - never the address itself: it may hold a key
        error = fetcher.explain(exc=e) if isinstance(e, httpx.HTTPError) else type(e).__name__
    finally:
        _busy.discard(store_id)
        _clean(path)
    if error:
        db.x("UPDATE feeds SET error=? WHERE store_id=?", (error, store_id))
        fetcher.log_event(db.store(store_id) or {"name": store_id}, "error", f"product list: {error}")
    return get(store_id)


async def upload(store_id: str, chunks) -> int:
    path = _workfile()
    try:
        await save_stream(chunks, path)
        async with _one:
            count = await asyncio.to_thread(load, store_id, path)
        fetcher.forget_store(store_id)
        return count
    finally:
        _clean(path)


def busy(store_id: str) -> bool:
    return store_id in _busy


def due(hours: float) -> list[str]:
    """Lists that should be read again. After a dropped connection in 2 hours; after a refusal, not sooner than usual."""
    def wait(f):
        return min(hours, 2) if f["error"] and "blocked" not in f["error"] else hours
    return [f["store_id"] for f in db.q("SELECT store_id, url, tried, error FROM feeds")
            if f["url"] and (f["tried"] or 0) < time.time() - wait(f) * 3600]


def renew_words():
    """After an update that changed how names are compared, the lists already here follow it."""
    with open(matching.__file__, "rb") as f:
        rules = hashlib.sha1(f.read()).hexdigest()
    if db.get_value("feed_rules") == rules:
        return
    last = 0
    while rows := db.q("SELECT rowid, data FROM feed_items WHERE rowid>? ORDER BY rowid LIMIT 1000", (last,)):
        changes = [(matching.norm(json.loads(r["data"])["title"]), r["rowid"]) for r in rows]
        with db.transaction() as c:
            c.executemany("UPDATE feed_items SET words=? WHERE rowid=?", changes)
        last = rows[-1]["rowid"]
        time.sleep(0.002)
    db.set_value("feed_rules", rules)


async def loop():
    for name in os.listdir(db.DATA_DIR) if os.path.isdir(db.DATA_DIR) else []:
        if name.startswith("feed-"):  # left by a stop in the middle of a download
            _clean(os.path.join(db.DATA_DIR, name))
    await asyncio.sleep(5)
    try:
        await asyncio.to_thread(renew_words)
    except Exception:  # noqa: BLE001 - the lists still work with the older rules
        pass
    while True:
        try:
            for store_id in due(float(db.settings()["feed_refresh_hours"])):
                await refresh(store_id)
        except Exception:  # noqa: BLE001 - the loop must never stop
            pass
        await asyncio.sleep(120)


# ---------- the search ----------

def _conditions(query: str) -> tuple[list[str], list[str]]:
    """What the words of a title must contain. Loose on purpose: the exact matching is done afterwards, as for any store."""
    words = matching.norm(query).split()
    model = matching.names_a_model(query)
    sql, args = [], []
    for w in words:
        if len(w) < 2 or w in matching.COLOR_OF or w.endswith("inch") or w in matching.FOR_WORDS or w in matching.WITH_WORDS:
            continue
        if model and (w in matching.CATEGORY_WORDS or w in matching.BRANDS or w in {"galaxy", "ryzen", "series", "watch"}):
            continue
        options = {s if len(s) < 6 or matching.has_digit(s) else s[:5] for s in matching.SYNONYMS.get(w, {w}) | {w}}
        sql.append("(" + " OR ".join(["words LIKE ?"] * len(options)) + ")")
        args += [f"%{o}%" for o in sorted(options)]
    if not sql and words:
        sql, args = ["words LIKE ?"], [f"%{max(words, key=len)}%"]
    return sql, args


def search(store_id: str, query: str) -> list[dict]:
    feed = get(store_id)
    sql, args = _conditions(query)
    if not feed or not feed["count"] or not sql:
        return []
    rows = db.q(f"SELECT data FROM feed_items WHERE store_id=? AND gen=? AND {' AND '.join(sql)} LIMIT {CANDIDATES}",
                (store_id, feed["gen"], *args))
    good, rest = [], []
    for p in (json.loads(r["data"]) for r in rows):
        (rest if matching.reject_reason(p["title"], query, False) else good).append(p)
    return (good + rest)[:RETURNED]


async def answer(store: dict, query: str) -> dict | None:
    """The same answer as fetcher.fetch, from the list; None if the store has no list yet."""
    feed = get(store["id"])
    if not feed or not feed["count"]:
        if store.get("platform") == "feed":
            return {"items": [], "error": (feed or {}).get("error") or "the product list has not been read yet", "seconds": 0.0, "source": "skipped"}
        return None
    t0 = time.time()
    items = await asyncio.to_thread(search, store["id"], query)
    for it in items:
        it |= {"store": store["name"], "store_id": store["id"], "color": store["color"]}
    seconds = time.time() - t0
    db.record_store_result(store["id"], True, seconds, found=len(items))
    return {"items": items, "error": None, "seconds": seconds, "source": "list", "age": time.time() - (feed["updated"] or 0)}
