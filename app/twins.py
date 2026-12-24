"""The same model at several stores: "Philips NA230/00" here and there, recognised by the code of the maker."""
import re
from functools import lru_cache

from matching import KNOWN_WORDS, PRODUCT_WORDS, SYNONYMS, norm, title_makers, variant_tags

_CODE = re.compile(r"(?<![\w/.-])(?=[A-Z0-9/.-]*[A-Z])(?=[A-Z0-9/.-]*\d)[A-Z0-9]{2,}(?:[-./][A-Z0-9]+)*(?!\w)")
# written like a code, but a specification: 1700W, 5000MAH, USB3.2, DDR5, AX1800, RTX4070, I7-13700H, 1920X1080
_SPEC = re.compile(r"\d+[A-Z]{1,3}|\d+(?:BTU|MAH|LUMEN|RPM|DPI|ANSI|PORTURI|BITI?|MBPS|GBPS|MBS?)|\d+X[\dA-Z]+|\d+IN\d+|"
                   r"(?:USB|IPX?|WIFI|BT|DDR|LPDDR|GDDR|PCIE?|HDMI|CAT|SATA|RTX|GTX|RX|GT|CL|UHS|RJ|AC|AX|BE|AXE|LGA|AM|HDR|H|MP|PS|ISO|EN|E|V|A|G|DN|TYPE|WIN|WINDOWS|ANDROID|OLED|QLED|LED|TFT|IPS)\d+[A-Z]?|"
                   r"\d+V[\dA-Z]+|I[3579]\d{3,5}[A-Z]{0,2}|R[3579]\d{4}[A-Z]{0,2}\d?|N\d{2,4}")
_PACK = re.compile(r"\+|\bpachet|\bset\b|\bkit\b|\bcombo\b|\bbundle\b", re.I)
_COMPUTER = re.compile(r"\blaptop|\bnotebook|\bultrabook|\bdesktop|\bsistem|\bcalculator|\bpc\b", re.I)


@lru_cache(maxsize=20000)  # the same titles come back every time another store answers
def codes(title: str) -> dict[str, str]:
    """{"NA230": "00"}: the codes of the maker in a title, each with what follows the slash."""
    out = {}
    computer = bool(_COMPUTER.search(title))
    for m in _CODE.finditer(title):
        base, _, rest = m[0].partition("/")
        base = re.sub(r"[-.]", "", base)
        # a laptop line has many configurations; only its long part number says which one it is
        if len(base) >= (9 if computer else 5) and sum(c.isdigit() for c in base) >= 2 and re.search("[A-Z]", base) and not _SPEC.fullmatch(base):
            out[base] = re.sub(r"\W", "", rest)
    return out


def _shop(o: dict) -> str:
    """"Vexio" and "vexio.ro" on ShopMania are one store."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\.(?:ro|com|eu|net|shop)\b| on shopmania$|^www\.", "", (o.get("seller") or o["store"]).lower()))


def _memory(title: str) -> set[str]:
    return set(re.findall(r"\b\d+ ?(?:gb|tb)\b", norm(title)))


@lru_cache(maxsize=20000)
def search_for(title: str) -> str | None:
    """What to type to find only this model: "philips na230/00". None when the title does not name its code."""
    computer = bool(_COMPUTER.search(title))
    for m in _CODE.finditer(title):
        if codes(("laptop " if computer else "") + m[0]):
            words = norm(title[:m.start()]).split() + norm(title[m.end():]).split()
            maker = next((w for w in words if title_makers([w]) == {w}), None) or next((w for w in words[:4] if w in KNOWN_WORDS and len(w) > 2 and w not in PRODUCT_WORDS and w not in SYNONYMS), None)
            return " ".join(x for x in (maker, m[0].lower()) if x)
    return None


@lru_cache(maxsize=20000)
def _facts(title: str) -> tuple:
    tags = variant_tags(title)
    return codes(title), bool(_PACK.search(title)), frozenset(_memory(title)), tags.get("storage"), tags.get("size"), frozenset(norm(title).split())


def same(a: dict, b: dict) -> bool:
    if not 1 / 3 < a["price"] / b["price"] < 3:
        return False
    ca, pa, ma, sa, za, wa = _facts(a["title"])
    cb, pb, mb, sb, zb, wb = _facts(b["title"])
    if not any(c in cb and (not ca[c] or not cb[c] or ca[c] == cb[c]) for c in ca):
        return False
    if pa != pb or ma and mb and not (ma <= mb or mb <= ma) or sa and sb and sa != sb or za and zb and za != zb:
        return False
    return len(wa & wb) >= 2  # the code and at least the brand


def mark(offers: list[dict], shown: list[dict]) -> None:
    """Put on every shown offer the price of the same model at the other stores (the cheapest offer of each)."""
    usable = [o for o in offers if not (o["sh"] or o["out_of_stock"] or o.get("suspect") or o.get("refurbished") or o.get("price_from"))]
    by_code: dict[str, list[dict]] = {}
    for o in sorted(usable, key=lambda o: o["price"]):
        for c in codes(o["title"]):
            by_code.setdefault(c, []).append(o)
    ok = {id(o): _shop(o) for o in usable}
    for o in shown:
        o.pop("same", None)
        if model := search_for(o["title"]):
            o["model"] = model
        if id(o) not in ok:
            continue
        found: dict[str, dict] = {}
        for c in codes(o["title"]):
            for x in by_code[c]:
                key = ok[id(x)]
                if len(found) < 4 and x is not o and key != ok[id(o)] and key not in found and same(o, x):
                    found[key] = {"store": x.get("seller") or x["store"], "price": x["price"], "url": x["url"], "title": x["title"]}
        if found:
            o["same"] = sorted(found.values(), key=lambda x: x["price"])[:4]
