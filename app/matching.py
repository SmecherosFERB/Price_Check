"""Potrivirea titlurilor cu cautarea, preturi, stoc, stare si sugestii de nume de produs."""
import difflib
import re
import unicodedata

ACCESSORY_WORDS = {"husa", "huse", "carcasa", "folie", "folii", "sticla", "geam", "cablu", "incarcator",
                   "display", "ecran", "adaptor", "suport", "capac", "baterie", "acumulator", "piese",
                   "dopuri", "tips", "curea", "bratara", "protectie", "skin", "sticker", "set", "kit",
                   "compatibil", "compatibila", "compatibile", "pentru", "inlocuire", "replacement",
                   "case", "cover", "strap", "charger", "cable", "stand", "holder", "mount", "cage", "grip",
                   "geanta", "rucsac", "filtru", "trepied", "telecomanda", "manson", "bumper", "lens", "protector",
                   "acopera", "etui", "toc", "breloc", "sleeve", "pouch", "joc", "jocuri", "panou", "panouri", "faceplate",
                   # anunturi din alte tari (ex: Vinted): husa / folie / incarcator
                   "obal", "pouzdro", "kryt", "tok", "hulle", "huelle", "schutzhulle", "etui", "funda", "custodia",
                   "nabijecka", "sklo"}

# "Cage pentru Canon EOS R50": un cuvant de legatura inainte de produsul cautat => e accesoriu pentru el
FOR_WORDS = {"pentru", "for", "compatibil", "compatibila", "compatibile", "fits", "destinat", "destinata"}

# dupa numarul modelului: o litera ("R50 V", "Pixel 8 a"), cifre romane ("A7 III"), sufixe GPU ("4060 Ti")
ROMAN = {"ii", "iii", "iv", "v", "vi", "vii"}
SUFFIX_WORDS = {"ti", "super", "xt", "xtx", "gt", "gts", "mk2", "mkii", "mark"}

# cuvinte care schimba modelul cand vin dupa numar: "Buds 5" nu e "Buds 5 Pro", "iPhone 15" nu e "iPhone 15 Pro"
VARIANT_WORDS = {"pro", "max", "plus", "ultra", "lite", "mini", "neo", "se", "fe", "air", "prime",
                 "edge", "nano", "xl", "xs", "xr", "classic", "sport", "active"}

REFURB_RE = re.compile(r"\b(resigilat\w*|reconditionat\w*|refurbished|renewed|second hand|secondhand|sh|"
                       r"folosit\w*|utilizat\w*|open box|grad[ae]? [abc]|grade [abc]|ca nou[a]?|demo|"
                       r"expus\w*|consignatie|recertificat\w*|returnat\w*)\b")
OUT_OF_STOCK_RE = re.compile(r"(stoc epuizat|epuizat|indisponibil|nu (este|e) (in|pe) stoc|fara stoc|"
                             r"stoc 0|out of stock|sold out|nu mai este disponibil|momentan indisponibil|"
                             r"nu se mai fabrica|nu mai e disponibil)")

# cuvinte de categorie de la inceputul titlului, sarite cand facem un nume curat de produs
CATEGORY_WORDS = {"casti", "telefon", "mobil", "smartphone", "tableta", "laptop", "notebook", "televizor",
                  "tv", "monitor", "ceas", "smartwatch", "boxa", "boxe", "portabila", "consola", "aparat",
                  "foto", "camera", "video", "true", "wireless", "bluetooth", "in", "ear", "over", "on",
                  "gaming", "sistem", "audio", "bratara", "fitness", "imprimanta", "router", "mouse",
                  "tastatura", "soundbar", "frigider", "masina", "de", "spalat", "aspirator", "robot",
                  "obiectiv", "drona", "proiector", "difuzor", "hard", "disk", "ssd", "placa", "memorie",
                  "procesor", "sursa", "unitate", "telefoane", "mobile", "tws", "inteligent", "smart"}


_INCH_RE = re.compile(r"(\d+(?:[.,]\d)?)\s*(?:\"|''|\u201d|\u2033|inch(?:es)?\b|inchi\b|inci\b|toli\b)", re.I)
_SLASH_GB_RE = re.compile(r"\b(\d{1,2})\s*(?:gb)?\s*/\s*(\d{2,4})\s*(gb|tb)\b", re.I)


def norm(text: str) -> str:
    text = _INCH_RE.sub(lambda m: re.sub(r"[.,]", "p", m.group(1)) + "inch ", text or "")  # 15.6" -> 15p6inch
    text = _SLASH_GB_RE.sub(r"\1gb \2\3", text)  # "8/256GB" -> "8gb 256gb"
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"(?<=[a-z0-9])\+", " plus", text)  # "S24+" -> "s24 plus", "Pro+" -> "pro plus"
    text = re.sub(r"(?<=\d)(pro|max|plus|ultra|lite|mini)\b", r" \1", text)  # "5pro" -> "5 pro"
    # generatii: "(2nd generation)", "gen 2", "generatia a 2-a", "2. gen" -> "2"
    text = re.sub(r"\(?\b(\d{1,2})\s*(?:st|nd|rd|th|\.)?\s*gen(?:eration|eratie|eratia)?\b\)?", r" \1 ", text)
    text = re.sub(r"\(?\bgen(?:eration|eratia|eratie)?\s*(?:a\s+)?(\d{1,2})(?:\s*-?\s*a)?\b\)?", r" \1 ", text)
    text = re.sub(r"\bplay\s*station\s*(\d)\b", r"ps\1", text)  # "PlayStation 5" = "PS5"
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


FILLER_WORDS = {"pret", "preturi", "pretul", "ieftin", "ieftina", "ieftine", "ieftini", "oferta", "oferte",
                "cumpara", "cumpar", "cel", "cea", "mai", "bun", "buna", "best", "price", "reducere", "reduceri",
                "promo", "promotie", "online", "magazin", "romania", "ro", "lei"}


def clean_query(q: str) -> str:
    """Scoate cuvintele care nu descriu produsul ("pret iphone 16 ieftin" -> "iphone 16")."""
    words = q.split()
    kept = [w for w in words if norm(w) not in FILLER_WORDS]
    return " ".join(kept) if kept else q


# ---------- preturi ----------

_PRICE_WITH_CURRENCY = re.compile(r"(\d{1,3}(?:[.,\s ]\d{3})+|\d+)(?:[,.](\d{1,2}))?\s*(?:lei|ron)\b", re.I)


def parse_price(text) -> float | None:
    """Citeste un pret: 1.299,99 / 1299.99 / 1 299,99 lei / 129999 (fara zecimale) / numar."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text) if text > 0 else None
    raw = re.sub(r"(?<=\d)\s+(?=[,.]\d)", "", str(text))  # "35 ,99 RON" -> "35,99 RON"
    m = list(_PRICE_WITH_CURRENCY.finditer(raw))
    if m:  # daca are "lei"/"RON", luam pretul lipit de moneda (nu "30" din "minim 30 zile")
        whole = re.sub(r"\D", "", m[-1].group(1))
        dec = m[-1].group(2) or "0"
        return float(f"{whole}.{dec}") or None
    t = re.sub(r"[^0-9,.]", "", raw)
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(".", "").replace(",", ".") if len(t.split(",")[-1]) <= 2 else t.replace(",", "")
    elif t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[-1]) == 3):
        t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v > 0 else None


def price_from_element(el) -> float | None:
    """Pret din HTML de forma 1.299<sup>99</sup> Lei (zecimalele in <sup>)."""
    if el is None:
        return None
    sup = el.find("sup")
    if sup is not None:
        # partea intreaga = textul dinaintea <sup>, oricat de adanc ("<span>3.999</span><sup>,99</sup>")
        before = []
        for t in el.find_all(string=True):
            if sup in t.parents:
                break
            before.append(str(t))
        whole = re.sub(r"\D", "", "".join(before)[-12:])
        dec = re.sub(r"\D", "", sup.get_text())[:2] or "0"
        if whole:
            return float(f"{whole}.{dec}") or None
    return parse_price(el.get_text(" ", strip=True))


# ---------- potrivire ----------

COLOR_GROUPS = [{"negru", "black", "neagra", "negri", "negre", "midnight", "onyx"},
                {"alb", "white", "alba", "albi", "albe", "starlight"},
                {"albastru", "blue", "albastra", "bleumarin", "navy"},
                {"rosu", "red", "rosie"}, {"verde", "green"}, {"galben", "yellow", "galbena"},
                {"gri", "grey", "gray", "graphite", "grafit"}, {"argintiu", "silver", "argintie"},
                {"auriu", "gold", "aurie"}, {"roz", "pink"}, {"mov", "purple", "violet", "lavender", "lila"},
                {"portocaliu", "orange"}, {"maro", "brown"}, {"bej", "beige", "crem", "cream"},
                {"turcoaz", "teal", "turquoise"}, {"ultramarin", "ultramarine"}, {"menta", "mint"},
                {"coral"}, {"cyan"}, {"bronz", "bronze"}, {"lime"}, {"sage"}, {"lavanda"}]
COLOR_OF = {w: g for g in COLOR_GROUPS for w in g}
SYNONYM_GROUPS = [{"tv", "televizor", "televizoare"}, {"laptop", "notebook", "laptopuri"},
                  {"telefon", "smartphone", "telefoane"}, {"casti", "headphones", "earbuds", "headset"},
                  {"ceas", "smartwatch"}, {"boxa", "difuzor", "speaker"}, {"aparat", "camera"}]
SYNONYMS = {w: g for g in SYNONYM_GROUPS for w in g}
UNIT_RE = r"(gb|tb|mb|mah|w|hz|inch|in|mp|mm|cm|l|kg|g|m|v|wh|k)"


def has_digit(tok: str) -> bool:
    return any(ch.isdigit() for ch in tok)


def query_groups(query: str) -> list[list[str]]:
    """Imparte cautarea in grupuri care trebuie sa apara lipite in titlu.

    Un cuvant cu cifre se lipeste de cuvantul dinainte ("buds 5"), iar o varianta
    se lipeste de numar ("buds 5 pro"). "oppo enco buds 5 pro" -> [oppo] [enco] [buds 5 pro].
    """
    groups: list[list[str]] = []
    for tok in norm(query).split():
        # doar numerele simple ("buds 5", "iphone 16", "16e") se lipesc de cuvantul dinainte;
        # codurile de model ("s24", "r50", "a55") sunt complete singure
        is_spec = re.fullmatch(r"\d+(?:p\d)?" + UNIT_RE, tok)  # "55inch", "256gb": specificatie, nu model
        if groups and tok[0].isdigit() and not is_spec and not has_digit(groups[-1][-1]):
            groups[-1].append(tok)
        elif groups and tok in VARIANT_WORDS and any(has_digit(t) for t in groups[-1]):
            groups[-1].append(tok)
        else:
            groups.append([tok])
    return groups


def is_variant_word(w: str) -> bool:
    return w in VARIANT_WORDS or w in ROMAN or w in SUFFIX_WORDS or (len(w) == 1 and w.isalpha())


def group_in_title(words: list[str], group: list[str], qwords: set[str]) -> bool:
    """Grupul trebuie sa apara ca cuvinte intregi, unul langa altul ("buds 5" sau "buds5")."""
    target = "".join(group)
    with_number = has_digit(target)
    if len(group) == 1 and target in COLOR_OF:
        # "negru" gaseste si "Black"; un titlu fara nicio culoare ramane (nu stim culoarea),
        # unul cu alta culoare ("White") e respins
        if any(w in COLOR_OF[target] for w in words):
            return True
        return not any(w in COLOR_OF for w in words)
    inch = re.fullmatch(r"(\d+)inch", target)
    if inch:  # 55" = 55 inch = 139 cm
        cm = round(int(inch.group(1)) * 2.54)
        sizes = {f"{c}cm" for c in range(cm - 1, cm + 2)}
        for k, w in enumerate(words):
            if w == target or w in sizes or (w.isdigit() and f"{w}cm" in sizes and k + 1 < len(words)
                                              and words[k + 1] == "cm"):
                return True
        return False
    if len(group) == 1 and target in SYNONYMS:
        if any(w in SYNONYMS[target] for w in words):
            return True
    if target.isdigit():  # "256" gaseste si "256GB", dar nu "2560"
        if any(re.fullmatch(target + UNIT_RE + "?", w) for w in words):
            return True
    for i in range(len(words)):
        acc = ""
        for j in range(i, len(words)):
            acc += words[j]
            if acc == target or (with_number and target[-1].isdigit() and re.fullmatch(re.escape(target) + UNIT_RE, acc)):
                nxt = words[j + 1] if j + 1 < len(words) else None
                if with_number and nxt and nxt not in qwords and is_variant_word(nxt):
                    break  # e alt model (ex: cautam "buds 5", titlul e "buds 5 pro")
                return True
            if not target.startswith(acc):
                break
    # un cuvant fara cifre poate fi inceputul unui cuvant mai lung ("enco" in "encobuds")
    if not with_number and len(target) >= 4:
        return any(w.startswith(target) for w in words)
    return False


TRAILING_ACCESSORY = {"obal", "pouzdro", "kryt", "hulle", "huelle", "schutzhulle", "funda", "custodia", "sklo",
                      "case", "cover", "husa", "carcasa", "folie", "bumper", "skin", "protector", "sticker",
                      "huse", "folii", "tempered", "acopera", "acoperire", "etui", "toc", "breloc", "keychain",
                      "charm", "sleeve", "pouch"}
CHARGING_WORDS = {"charging", "incarcare", "magsafe", "wireless", "usb", "c", "lightning", "cu", "plus", "si", "bonus",
                  "with", "including", "include"}
GIFT_WORDS = {"cadou", "gratuit", "gratuita", "inclus", "inclusa", "bonus", "gift"}


def is_accessory(title: str, query: str, extra: frozenset = frozenset()) -> bool:
    words = norm(title).split()
    qn = norm(query).split()
    qwords = set(qn)
    if any((w in ACCESSORY_WORDS or w in extra) and w not in qwords for w in words[:3]):
        return True
    # "AirPods Pro Case", "Galaxy S24 Cover": huse/folii numite dupa produs (dar nu "charging case")
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if (w in TRAILING_ACCESSORY and w not in qwords and i > 0 and words[i - 1] not in CHARGING_WORDS
                and nxt not in GIFT_WORDS):
            return True
    # "X pentru <produsul cautat>": cuvantul de legatura apare inainte de primul cuvant cautat
    if qn and not (qwords & FOR_WORDS):
        first = next((i for i, w in enumerate(words) if w == qn[0] or w.startswith(qn[0])), None)
        if first is not None and any(w in FOR_WORDS for w in words[:first]):
            return True
    return False


def word_set(text: str) -> frozenset:
    """'husa, folie , cablu' -> {'husa','folie','cablu'} (din setarile admin)."""
    return frozenset(norm(w) for w in (text or "").split(",") if norm(w))


def is_refurbished(title: str, query: str = "") -> bool:
    if REFURB_RE.search(norm(query)):
        return False  # utilizatorul a cerut explicit resigilat/second-hand
    return bool(REFURB_RE.search(norm(title)))


def is_out_of_stock(stock: str | None) -> bool:
    return bool(stock) and bool(OUT_OF_STOCK_RE.search(norm(stock)))


def reject_reason(title: str, query: str, allow_accessories: bool, extra_accessories: frozenset = frozenset(),
                  blocked: frozenset = frozenset()) -> str | None:
    """De ce nu se potriveste un titlu (None = se potriveste)."""
    nt = norm(title)
    if blocked and any(b in f" {nt} " for b in (f" {w} " for w in blocked)):
        return "cuvânt blocat"
    if not allow_accessories and is_accessory(title, query, extra_accessories):
        return "accesoriu"
    if missing_group(title, query):
        return "alt model"
    return None


CATEGORY_WORDS = {"telefon", "telefoane", "smartphone", "mobil", "casti", "laptop", "laptopuri", "notebook",
                  "televizor", "televizoare", "tv", "tableta", "monitor", "consola", "ceas", "smartwatch", "boxa",
                  "aparat", "foto", "camera", "imprimanta", "router", "aspirator", "frigider", "procesor",
                  "placa", "video", "obiectiv", "drona", "trotineta", "wireless", "bluetooth", "gaming"}
BRANDS = {"apple", "samsung", "xiaomi", "huawei", "honor", "oppo", "realme", "oneplus", "motorola", "nokia", "google",
          "sony", "microsoft", "nintendo", "lenovo", "asus", "acer", "dell", "hp", "msi", "gigabyte", "logitech", "razer",
          "canon", "nikon", "fujifilm", "panasonic", "gopro", "dji", "garmin", "philips", "jbl", "bose", "sennheiser",
          "lg", "tcl", "hisense", "dyson", "bosch", "anker", "huawei", "vivo", "nothing"}


def missing_group(title: str, query: str) -> str | None:
    """Explica de ce titlul e alt model: ce lipseste ("lipsește „128gb”") sau ce varianta e."""
    words = norm(title).split()
    qwords = set(norm(query).split())
    groups = query_groups(query)
    title_brands = {w for w in words if w in BRANDS}
    has_model = any(has_digit("".join(g)) for g in groups)
    for group in groups:
        if not group_in_title(words, group, qwords):
            # marca poate lipsi din titlu ("iPhone 16" pentru "apple iphone 16"), daca nu e alta marca
            # si restul cautarii (modelul) se potriveste
            if (len(group) == 1 and group[0] in BRANDS and not title_brands and len(groups) > 1):
                continue
            # "telefon", "casti", "laptop" pot lipsi din titlu cand cautarea are si un model cu cifre
            if len(group) == 1 and group[0] in CATEGORY_WORDS and has_model:
                continue
            variant = _variant_after(words, "".join(group))
            g = " ".join(group)
            return f"e „{g} {variant}”, nu „{g}”" if variant else f"lipsește „{g}”"
    return None


def _variant_after(words: list[str], target: str) -> str | None:
    """Daca titlul contine grupul urmat de o varianta ("iphone 15 pro"), intoarce varianta."""
    for i in range(len(words)):
        acc = ""
        for j in range(i, len(words)):
            acc += words[j]
            if acc == target:
                nxt = words[j + 1] if j + 1 < len(words) else None
                return nxt if nxt and is_variant_word(nxt) else None
            if not target.startswith(acc):
                break
    return None


def relevance(title: str, query: str) -> float:
    """Cat de aproape e titlul de cautare: titluri scurte, cu modelul la inceput, castiga."""
    words = norm(title).split()
    qn = norm(query).split()
    if not words or not qn:
        return 0.0
    first = next((i for i, w in enumerate(words) if w == qn[0] or w.startswith(qn[0])), len(words))
    extra = max(0, len(words) - len(qn))
    return round(1.0 / (1 + first * 0.3) + 1.0 / (1 + extra * 0.08), 3)


def matches(title: str, query: str, allow_accessories: bool) -> bool:
    return reject_reason(title, query, allow_accessories) is None


# ---------- nume curate de produs si sugestii ----------

_SKU_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9-]{5,}$")


def model_name(title: str) -> str:
    """'Casti OPPO Enco Air5 Pro ETEL1, True Wireless, ANC' -> 'OPPO Enco Air5 Pro'."""
    t = re.split(r",|\s[-–|]\s|\(|/\s", title or "")[0]
    words = t.split()
    while words and norm(words[0]) in CATEGORY_WORDS | {""}:
        words.pop(0)
    words = [w for w in words if not _SKU_RE.match(w)]
    return " ".join(words[:7]).strip(" -")


def _score(candidate: str, query: str, strict: bool = True) -> float:
    cn, qn = norm(candidate), norm(query)
    cw, qw = cn.split(), qn.split()
    if not qw or not cw:
        return 0.0
    hits = 0.0
    for i, q in enumerate(qw):
        last = i == len(qw) - 1
        if q in cw:
            hits += 1
        elif last and any(w.startswith(q) for w in cw):
            hits += 0.9  # ultimul cuvant poate fi pe jumatate scris ("oppo enco bu")
        elif q in cn.replace(" ", ""):
            hits += 0.7
        else:
            best = max(difflib.SequenceMatcher(None, q, w).ratio() for w in cw)
            if strict and best <= 0.75 and len(q) >= 4 and not has_digit(q):
                return 0.0  # un cuvant important ("airpods") lipseste cu totul: nu e o sugestie buna
            hits += best * 0.6 if best > 0.75 else 0
    coverage = hits / len(qw)
    brevity = min(1.0, len(qw) / len(cw)) * 0.15
    prefix = 0.1 if cn.startswith(qn.split()[0]) else 0
    return coverage + brevity + prefix


def rank_suggestions(query: str, candidates, limit: int = 8, min_score: float = 0.55, strict: bool = True) -> list[str]:
    seen, scored = set(), []
    for c in candidates:
        name = model_name(c) if len(c) > 40 or "," in c else c.strip()
        key = norm(name)
        if not key or key in seen or key == norm(query):
            continue
        seen.add(key)
        s = _score(name, query, strict)
        if s >= min_score:
            scored.append((s, len(name), name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [n for _, _, n in scored[:limit]]


def did_you_mean(query: str, titles, limit: int = 5) -> list[str]:
    """Cand nu gasim modelul exact: modele apropiate din ce au gasit magazinele."""
    names = [model_name(t) for t in titles if not is_accessory(t, query)]
    first = norm(query).split()[:1]
    if first and len(first[0]) >= 3 and not has_digit(first[0]):
        # marca / primul cuvant trebuie sa apara (altfel "iPad Pro" ar fi sugestie pentru "oppo ... pro")
        names = [n for n in names if first[0] in norm(n).replace(" ", "") or first[0] not in BRANDS | KNOWN_WORDS]
    return rank_suggestions(query, names, limit=limit, min_score=0.45, strict=False)


_SPEC_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(gb|tb|mb|mah|hz|inch|mp|wh)$")
_SPEC_WORDS = {"inch", "inci", "inchi", "toli", "ram", "rom", "memorie", "stocare", "dual", "sim", "dualsim", "5g", "4g", "lte", "wifi", "cu", "si",
               "de", "la"}


def relaxed_query(q: str) -> str | None:
    """Varianta mai scurta a cautarii pentru magazinele care nu gasesc nimic la textul complet
    ("samsung galaxy s24 256gb negru" -> "samsung galaxy s24"). Filtrarea se face tot cu textul complet,
    deci rezultatele raman exacte; doar lista de candidati e mai larga."""
    words = q.split()
    kept = [w for w in words
            if norm(w) not in COLOR_OF and norm(w) not in _SPEC_WORDS and not _SPEC_RE.match(norm(w))]
    # numar simplu de capacitate (128/256/512/1024) dupa modelul deja pastrat
    kept = [w for i, w in enumerate(kept) if not (i >= 2 and norm(w) in {"64", "128", "256", "512", "1024"})]
    if len(kept) < 2 or len(kept) == len(words):
        return None
    return " ".join(kept)


# cuvinte cunoscute de la inceput (marci si produse); vocabularul creste cu numele vazute in magazine
KNOWN_WORDS = set("""
samsung apple iphone ipad macbook airpods imac xiaomi redmi poco huawei honor oppo realme oneplus motorola nokia
google pixel sony playstation xbox nintendo switch lenovo legion thinkpad ideapad asus rog zenbook vivobook acer
predator nitro aspire dell alienware inspiron latitude xps hp omen victus pavilion elitebook msi gigabyte logitech
razer corsair steelseries hyperx canon nikon fujifilm panasonic olympus gopro insta360 garmin fitbit amazfit
philips bosch dyson rowenta tefal delonghi braun gorenje whirlpool electrolux arctic beko indesit tcl hisense
jbl bose sennheiser marshall beats anker baseus ugreen galaxy watch ultra laptop notebook televizor telefon
casti monitor tableta consola aspirator frigider imprimanta router camera aparat boxa difuzor smartwatch
procesor placa video memorie ssd tastatura mouse microfon proiector drona trotineta bicicleta espressor
cafetiera blender mixer friteuza cuptor microunde centrala aer conditionat masina spalat uscator
""".split())


def correct_query(q: str, vocab: dict[str, int]) -> str:
    """Corecteaza greselile de tastare ("samsng" -> "samsung") dupa cuvintele cunoscute.
    Corecteaza doar cuvinte de minim 4 litere, fara cifre, care nu exista deloc in vocabular."""
    words = norm(q).split()
    known = set(vocab) | KNOWN_WORDS
    out, changed = [], False
    for w in words:
        if len(w) < 4 or has_digit(w) or w in known or w in COLOR_OF or w in SYNONYMS or w in FILLER_WORDS:
            out.append(w)
            continue
        cands = difflib.get_close_matches(w, [k for k in known if k[:1] == w[:1] and abs(len(k) - len(w)) <= 2],
                                          n=3, cutoff=0.75 if len(w) <= 5 else 0.8)
        if cands:
            best = max(cands, key=lambda c: (difflib.SequenceMatcher(None, w, c).ratio(), vocab.get(c, 0)))
            out.append(best)
            changed = True
        else:
            out.append(w)
    return " ".join(out) if changed else q


def fallback_queries(q: str, limit: int = 2) -> list[str]:
    """Variante tot mai scurte pentru un magazin care nu gaseste nimic: fara culoare/capacitate,
    fara cuvinte de categorie ("telefon"), apoi fara marca. Cel mult `limit`, ca sa nu insistam."""
    out: list[str] = []

    def add(words):
        text = " ".join(words)
        if text and text != q and text not in out and any(has_digit(norm(w)) for w in words) and len(norm(text)) >= 4:
            out.append(text)

    words = (relaxed_query(q) or q).split()
    add(words)
    no_cat = [w for w in words if norm(w) not in CATEGORY_WORDS]
    add(no_cat)
    add([w for w in no_cat if norm(w) not in BRANDS])
    return out[:limit]
