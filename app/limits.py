"""Limits written in the search itself: "iphone 15 sub 2000 lei -pro" = iphone 15, at most 2000 RON, without "pro"."""
from __future__ import annotations

import re

from matching import ACCESSORY_GROUPS, COLOR_OF, norm

_NUM = r"(\d{1,3}(?:[. ]\d{3})+|\d{2,7})(?:[.,]\d{1,2})?"
_CUR = r"(?:\s*(?:de\s+)?(?:lei|ron)\b)"
# "sub 9000 btu", "peste 1000 w": a property of the product, not a price
_NOT_PRICE = r"(?!\s*(?:btu|mah|wh?|kw|va|gb|tb|mb|hz|mhz|rpm|dpi|mp|mm|cm|m|kg|g|l|ml|inch|inci|bar|litri|locuri|ani|lumeni|lm|nits|v|\d)\b)"
_RANGES = (
    re.compile(rf"\b(?:intre|între|between)\s+{_NUM}{_CUR}?\s+(?:si|și|and|-)\s+{_NUM}(?![\d.]){_NOT_PRICE}{_CUR}?", re.I),
    re.compile(rf"(?<![\w-]){_NUM}\s*-\s*{_NUM}{_CUR}", re.I),
)
_MAX = (
    re.compile(rf"(?:\b(?:sub|pana\s+(?:la|in)|până\s+(?:la|în)|maxim(?:um)?|cel\s+mult|under|below|up\s+to)\s+|<\s*=?\s*){_NUM}(?![\d.]){_NOT_PRICE}{_CUR}?", re.I),
    re.compile(rf"\bmax\.?\s+{_NUM}{_CUR}", re.I),  # "pro max 256" is a model, so "max" needs the currency
)
_MIN = (
    re.compile(rf"(?:\b(?:peste|minim(?:um)?|cel\s+putin|cel\s+puțin|over|above|de\s+la)\s+|>\s*=?\s*){_NUM}(?![\d.]){_NOT_PRICE}{_CUR}?", re.I),
    re.compile(rf"\bmin\.?\s+{_NUM}{_CUR}", re.I),
)
_WITHOUT = re.compile(r"(?:^|(?<=\s))-([^\W\d_][\w]{1,30})(?=\s|$)")


def _number(text: str) -> float:
    return float(re.sub(r"[. ]", "", text))


def split_limits(q: str) -> tuple[str, dict]:
    """The product alone and what was asked of it: {"min", "max", "without"}; only the keys that were written."""
    out: dict = {}
    text = " ".join(q.split())
    for rx in _RANGES:
        if m := rx.search(text):
            lo, hi = sorted((_number(m[1]), _number(m[2])))
            out.update(min=lo, max=hi)
            text = text[:m.start()] + " " + text[m.end():]
            break
    for key, rules in (("max", _MAX), ("min", _MIN)):
        for rx in rules:
            if key not in out and (m := rx.search(text)):
                out[key] = _number(m[1])
                text = text[:m.start()] + " " + text[m.end():]
    if "min" in out and "max" in out and out["min"] > out["max"]:
        out["min"], out["max"] = out["max"], out["min"]
    without = list(dict.fromkeys(w for w in (norm(x) for x in _WITHOUT.findall(text)) if w))[:10]
    if without:
        out["without"] = without
        text = _WITHOUT.sub(" ", text)
    text = " ".join(text.split())
    if len(text) < 2:  # nothing left to search for
        return " ".join(q.split()), {}
    return text, out


def with_limits(q: str, limits: dict) -> str:
    """The opposite of split_limits: one way of writing it, so the same request is recognised again."""
    lo, hi = limits.get("min"), limits.get("max")
    parts = [q, *(f"-{w}" for w in limits.get("without") or [])]
    if lo and hi:
        parts.append(f"{lo:.0f}-{hi:.0f} lei")
    elif hi:
        parts.append(f"sub {hi:.0f} lei")
    elif lo:
        parts.append(f"peste {lo:.0f} lei")
    return " ".join(parts)


def _same(word: str) -> set[str]:
    """"-negru" leaves out "black" too, "-husa" also "huse" and "case"."""
    return {word} | COLOR_OF.get(word, set()) | next((set(g) for g in ACCESSORY_GROUPS if word in g), set())


def limit_reason(title: str, limits: dict) -> str | None:
    if limits.get("without"):
        words = set(norm(title).split())
        if any(words & _same(w) for w in limits["without"]):
            return "excluded word"
    return None


def outside(price: float, limits: dict) -> bool:
    return bool((limits.get("min") and price < limits["min"]) or (limits.get("max") and price > limits["max"]))
