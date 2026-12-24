"""A link pasted in the search box: the name of the product, read from the address itself (the page is not opened)."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from matching import ACCESSORY_WORDS, BRANDS, COLOR_OF, TITLE_LEAD_WORDS, is_code

IS_LINK = re.compile(r"^\s*(?:https?://|www\.)\S+\s*$", re.I)
_SKIP = {"p", "pd", "dp", "d", "ad", "anunt", "anunturi", "oferta", "oferte", "products", "product", "produs", "produse", "shop", "ro", "en",
         "itm", "cauta", "search", "shopping", "s", "c", "collections", "items", "cpl", "html"}
_LEAD = TITLE_LEAD_WORDS - {"in", "over", "on", "true"} | {"vand", "vind", "vanzare", "nou", "noua", "original", "originala", "sigilat", "resigilat", "telefonul"}
# after the name come the features and the seller's words
_STOP = {"cu", "si", "sau", "pentru", "with", "and", "for", "bluetooth", "wireless", "wifi", "wi", "autonomie", "garantie", "stare", "impecabil",
         "impecabila", "culoare", "socket", "usb", "5g", "4g", "lte", "ca", "noua", "nou", "sigilat", "sigilata", "resigilat", "dual", "ecran", "display",
         "procesor", "intel", "amd", "ram", "autentic", "full", "factura", "liber", "neverlocked", "international", "tray", "smartphone", "laptop",
         "tableta", "telefon", "aparat", "casti", "noise", "anc", "tws", "unlocked", "schimb", "schimburi", "accept", "livrare", "la", "in", "de"}
_JUNK = re.compile(r"id[a-z0-9]{4,}$|[0-9a-f]{12,}$|(?=\w*\d)(?=\w*[a-z])[a-z0-9]{20,}$|\d{6,}$", re.I)
_STORAGE = re.compile(r"\d+(?:gb|tb)$")


def _words(segment: str) -> list[str]:
    segment = re.sub(r"\.(?:html?|php|aspx?)$", "", unquote(segment), flags=re.I)
    words = [w for w in re.split(r"[^\w]+|_", segment.lower()) if w]
    if words and re.fullmatch(r"p\d{3,}", words[-1]):
        words.pop()
    while words and _JUNK.match(words[-1]):
        words.pop()
    return words


def name_from_link(link: str) -> str | None:
    """'https://www.emag.ro/telefon-mobil-apple-iphone-15-128gb-5g-black-mtp03rx-a/pd/X/' -> 'apple iphone 15 128gb'."""
    link = link.strip()
    try:
        path = urlparse(link if "://" in link else "https://" + link).path
    except ValueError:
        return None
    segments = [w for w in (_words(s) for s in path.split("/")) if w and not (len(w) == 1 and (w[0] in _SKIP or not re.search(r"[a-z]{2}", w[0])))]
    if not segments:
        return None
    # the product is the longest part of the address; the categories before it are short
    at = max(range(len(segments)), key=lambda i: (min(len(segments[i]), 5), i))
    words = segments[at]
    if len(words) < 2:
        return None
    if at and segments[at - 1][0] in BRANDS and len(segments[at - 1]) == 1 and segments[at - 1][0] not in words:
        words = segments[at - 1] + words  # /tablete/samsung/galaxy-tab-s9
    # "marimea-4-9-14-kg-180-bucati": the weight of the child and the size of the pack are not the name
    words = re.sub(r" \d+(?: \d+)? ?kg\b(?= \d+ ?(?:buc|bucati)\b|$)| \d+ ?(?:buc|bucati)\b", "", " ".join(words)).split()
    if re.fullmatch(r"20[12]\d", words[0]):
        words = words[1:]
    if (ACCESSORY_WORDS | {"baza", "incarcator", "incarcatoare"}) & set(words[:4]):  # what it is matters more than what it is for
        return " ".join([w for w in words if w not in {"pentru", "de", "cu", "din", "si", "vand"}][:6])
    brand = next((i for i, w in enumerate(words[:8]) if w in BRANDS), None)
    if brand and not any(re.search(r"\d", w) for w in words[:brand]):
        words = words[brand:]  # "tastatura mecanica tactila logitech g413"
    while len(words) > 2 and words[0] in _LEAD:
        words = words[1:]
    out: list[str] = []
    for i, w in enumerate(words):
        if len(out) >= 2 and (w in _STOP or w in COLOR_OF or is_code(w) and any(re.search(r"\d", x) for x in out) and len(w) >= 7):
            break
        if len(out) >= 6 and not _STORAGE.match(w):
            break
        out.append(w)
        if _STORAGE.match(w):
            break
    while len(out) > 2 and out[-1] in {"inch", "x", "gen"}:
        out.pop()
    return " ".join(out) if len(out) >= 2 else None
