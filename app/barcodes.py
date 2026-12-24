"""The number under a barcode (EAN-13, EAN-8, UPC) and the name of the product it belongs to."""
import re

from matching import BRANDS, has_digit, model_name, norm

# words that say how it connects or how it is packed; the search does not need them
_SPECS = {"m", "2", "2280", "pcie", "pci", "express", "nvme", "ssd", "x4", "wireless", "bluetooth", "usb", "c", "cu", "de", "si", "pentru", "set", "in", "gen"}


def read(text: str) -> str | None:
    """The code, when what was typed is one: 8, 12 or 13 digits of which the last one checks the others."""
    code = re.sub(r"[ -]", "", (text or "").strip())
    if not re.fullmatch(r"\d{8}|\d{12,13}", code) or not int(code):
        return None
    digits = [int(c) for c in code[::-1]]
    total = sum(d * (3 if n % 2 else 1) for n, d in enumerate(digits))
    return code if total % 10 == 0 else None


def name_from(titles: list[str]) -> str | None:
    """The product all these titles speak of; None when they are of different products (the store ignored the code)."""
    titles = [t for t in titles if t][:6]
    if not titles:
        return None
    sets = [set(norm(t).split()) for t in titles]
    common = set.intersection(*sets)
    if len(titles) > 1 and (len(common) < 2 or not any(has_digit(w) or len(w) > 3 for w in common - _SPECS)):
        return None
    short = min(titles, key=len)
    if len(titles) == 1:
        return model_name(short) or None
    words = [w for w in short.split() if norm(w) and set(norm(w).split()) <= common and norm(w) not in _SPECS and not norm(w).split()[0] in _SPECS]
    brand = next((w for t in titles for w in t.split() if norm(w) in BRANDS), None)
    if brand and norm(brand) not in {norm(w) for w in words}:
        words.insert(0, brand)
    words = list(dict.fromkeys(words))[:6]
    return " ".join(words) if len(words) > 1 else model_name(short) or None
