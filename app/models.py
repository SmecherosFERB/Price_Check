"""The models found by a general search: "casti jbl" -> JBL Tune 520BT from 169 RON in 4 stores, JBL Wave Beam..."""
import re
from collections import Counter
from functools import lru_cache

import topics
import twins
from matching import (ACCESSORY_NAMES, ACCESSORY_WORDS, BRANDS, COLOR_OF, KINDS, LINE_BRAND, MAKERS, NOUNS, OTHER_BRANDS, PRODUCT_LINES, TITLE_LEAD_WORDS,
                      VARIANT_WORDS, has_digit, is_spec, names_a_model, norm)

LINE_BRAND = {**LINE_BRAND, "kindle": "amazon"}
# words that say what it is or what it can do, not how it is called
_SKIP = (NOUNS | TITLE_LEAD_WORDS | set(COLOR_OF) | set().union(*KINDS) | set(ACCESSORY_NAMES)
         | set("""wireless bluetooth gaming smart noise cancelling cancellation over tip model noul noua nou original originala serie seria series true wifi led lcd oled qled uhd fhd
                  hd cordless digital profesional profesionala mobil dual sim fara fir a sa e handsfree overear inear onear overhead mirrorless photo electric electrica electric bundle pachet
                  stereo portabil portabila portable incorporabil incorporabila automat automata semiautomat semi manual robotic robot anc tws foto video dslr camera body curbat led ips va qd
                  mini-led crystal neo-qled tactil inteligent inteligenta speaker headset headphones earbuds earphones mouse keyboard monitor display tablet phone watchsmart kitchen
                  extern externa interior exterior magnetic magnetica mecanic mecanica fix fixa control functie putere capacitate stick usb webcam camere baterie rapid rapida inox gaz aer apa
                  auto universal universala perete masa mana cos sac abur aburi vertical verticala solar solara neagra alb negru gri trotineta trotinete espressor friteuza airfryer dubla barbati dama unisex procesor intel amd nvidia geforce radeon gigabit rgb silent quiet fast resigilat dualsim nfc 4k 8k
                  principala principal latime inaltime retea porturi piese aluminiu gama inch periuta perie octa deca hexa quad core retina minge banda bara rezervor carota inverter pliabil multifunctional hdmi card full
                  ebook e-book reader microsd microsdxc sdxc pcie sina clapeta capac dispozitiv prindere telecomanda bicicleta suspendata extensibila diamantata arabica filament volan maxim prelungitor""".split())) - PRODUCT_LINES - VARIANT_WORDS - {"tab"}
_STOP = {"cu", "pentru", "compatibil", "compatibila", "with", "for", "si", "sau", "de", "din", "la", "pe", "in"}
_ROMAN = {"ii", "iii", "iv", "vi", "vii"}
_AFTER = VARIANT_WORDS | _ROMAN | {"5g", "ti", "super", "xt", "oled", "mark"}
_SPEC = re.compile(r"\d+(?:[.,p]\d+)?(?:gb|tb|mb|mah|w|kw|hz|khz|inch|in|mp|mm|cm|l|ml|kg|g|m|v|wh|k|ani|ore|h|db|dpi|rpm|btu|mbps|buc|pcs|fps|nits|cd|px|bar|cp|cc|ah|a|nm|usb|port|ports|porturi|in1)|"
                   r"\d+x\d+\w*|\d+in\d+|(?:usb|bt|wifi|ip[x\d]?|ddr|cat|hdmi|cl|hdr|android|win|windows|type|gen)\d\w*|(?:19|20)\d\d|\d+[.,]\d+|[48]k|f?hd\+?|[2-5][dg]|(?:gu|du|lp)?ddr\w*")
_ONLY_NAMED = re.compile(r"\d|[irvm]\d{1,2}|\d+[ca]")  # "EOS R5", "DeathAdder V3", "Redmi 15C": a model only after a name
_UNITS = {"gb", "tb", "mb", "mah", "w", "kw", "hz", "inch", "inchi", "mp", "mm", "cm", "l", "ml", "kg", "g", "m", "v", "wh", "ore", "h", "buc", "bucati", "piese", "ani", "litri", "bar", "programe", "persoane",
          "locuri", "x", "viteze", "trepte", "accesorii", "in", "canale", "camere", "porturi"}
_BRANDS = BRANDS | OTHER_BRANDS | {"amazon"} | set(" ".join(topics.MAKERS[k] for k in ("phones", "computers", "tv-audio", "photo", "appliances", "tools", "baby", "pets", "beauty", "fashion", "toys", "fishing", "bikes", "watches", "drinks", "lighting", "car", "health")).split()) - {
    "sauvage", "edp", "edt", "paco", "mobil", "diesel", "orient", "jack", "daniels", "grey", "goose", "deeper", "fishfinder", "accu-chek", "paracetamol", "nurofen", "havana", "absolut", "bombay", "avent", "acana", "scott", "converse", "citizen", "continental",
    "ebook", "ereader", "kindle", "smartwatch", "watch", "smartband", "airwrap", "rog", "legion", "ideapad", "vivobook", "zenbook", "victus", "omen", "predator", "alienware", "inspiron", "optiplex", "odyssey", "ultragear",
    "bravia", "xeon", "epyc", "threadripper", "quadro", "archer", "deco", "osmo", "mavic", "hero", "peak", "nikkor", "lumix", "thermomix", "hero", "roomba"} | set(
    "eufy mova ninja gaggia beko beats marshall sencer lexar sandisk kingston elgato rode tesla asrock decakila beurer remington saeco melitta sage tristar cecotec heinner aeg cuisinart zelmer "
    "polaroid pentax hikvision tapo reolink imou ezviz nespresso smeg siemens miele haier vortex star-light albatros russell hobbs kenwood nutribullet casio seiko citizen fossil "
    "optimx adler navitel sencor qilive wtec vtac oralb gskill wacom krugermatz pni hyundai fieldmann merach bormann smallrig esperanza ravak actina projahn duravit hms prestigio teesa "
    "lowepro pny audiotechnica moes telwin govee proximity avatto sanotechnik kodak darkstar agt gembird amica genesis yeelight mio jasic blaupunkt pgytech almaz nedis grohe akai hecht proweld "
    "aeno vitammy hama glorious soflow tolifo camry maxtar yealink bialetti minisforum polarpro trust procraft truper zass domo rohnson ulanzi glinet lanberg serioux zhiyun feelworld platinet "
    "myprotein ostrovit quamtrax scitec gymbeam biotechusa iswari swarovski apc redragon dlink tracer lacie digitus vileda yesido denver fram beper xgimi techly ecoflow trefl juju blackmagic tchibo davidoff spacer powera satechi sharp mitsubishi cisco elmiplant gerovital farmec ziaja "
    "rabanne escada joop moschino coach guess puma levis rieker waldlaufer tamaris geox salomon asics crocs detoolz makita total campion kraftner motoyama ruris elefant leifheit fackelmann westmark zokura bialetti lavazza jacobs doncafe "
    "creality anycubic elegoo longer bambu adata toshiba verbatim seagate intenso hiksemi samus tristar singer minerva teesa ravanson mesko zelmer maestro albatros vortex hausmeister alpina girmi ariete ariston gree yamato mcdodo tellur borofone machenike savio boya eaton ubiquiti hikvision dahua zyxel cudy edimax maxcom gigaset maclean sbox barkan logilink vention wozinsky hoco devia "
    "hifuture forever ihunt mediatech skullcandy tenda ruijie cudy gosund tplink mpm hibrew gioteck trevi".split())


def _plain(w: str) -> str:
    return re.sub(r"[^a-z0-9.+]", "", norm(w).replace(" ", "")).strip(".")


def _shown_brand(raw: str, brand: str) -> str:
    if len(brand) <= 3:
        return brand.upper()
    return raw.capitalize() if raw.isupper() and len(raw) > 4 or raw.islower() else raw


@lru_cache(maxsize=20000)
def model_of(title: str) -> tuple[str, str] | None:
    """(key, name): ("jbl 520bt", "JBL Tune 520BT"). A key that starts with "?" is a name without a number, to be
    believed only when several offers have it."""
    raw = re.findall(r"[^\s,;()\[\]|\"”″]+|[,;()|]", title.replace("®", "").replace("™", ""))[:18]
    low = [_plain(w) if w not in ",;()|" else "," for w in raw]
    at = next((i for i, w in enumerate(low[:10]) if w in _BRANDS or w in LINE_BRAND or w in MAKERS and w not in _SKIP), None)
    if at is None or ACCESSORY_WORDS & set(low[:at]):
        return None
    line = low[at] in LINE_BRAND and low[at] not in BRANDS
    brand = LINE_BRAND[low[at]] if line else low[at]
    shown_brand = _shown_brand(brand.capitalize() if line else raw[at], brand)
    name, i, end = [], at if line else at + 1, len(low)
    while i < min(end, at + 10):
        w = low[i]
        after = low[i + 1] if i + 1 < end else ""
        if w in _STOP or w == "," and name or len(name) > 3:
            break
        if w in ("", ",", brand) or not has_digit(w) and w in _SKIP:
            if name and w:
                break  # "Tune Beam True Wireless": the name is over
            i += 1
            continue
        if w in _ROMAN and name:
            return _made(brand, shown_brand, name, raw, low, i)
        if has_digit(w):
            if brand == "lego" and re.fullmatch(r"\d{5}", w):  # the number of a set says it all
                return f"lego {w}", " ".join([shown_brand, *(n for n, _ in name[:2]), w])
            by_number = w.isdigit() and brand in ("xiaomi", "oneplus", "realme", "honor") and len(w) <= 2 and after not in _UNITS and not after.startswith("inch")
            if by_number:  # "Xiaomi 18 Pro"
                return _made(brand, shown_brand, name, raw, low, i)
            if _SPEC.fullmatch(w) or is_spec(w) and not _ONLY_NAMED.fullmatch(w) or w.isdigit() and (after in _UNITS or after.startswith("inch") or int(w) > 9999) or not name and (w.isdigit() or _ONLY_NAMED.fullmatch(w)):
                if name:
                    break
                i += 1
                continue
            return _made(brand, shown_brand, name, raw, low, i)
        name.append((raw[i].strip("-–:"), w))
        i += 1
    code = next(iter(twins.codes(title)), None)
    if code and code.lower() != brand:
        return f"{brand} {code.lower()}", " ".join([shown_brand, *(n for n, _ in name[:3]), next((w for w in raw if code in re.sub(r"[-.]", "", w)), code)])
    words = [w for _, w in name]
    if len(words) >= 2 or words and len(words[0]) >= 4 and words[0] not in VARIANT_WORDS:
        return "?" + " ".join([brand, *words[:3]]), " ".join([shown_brand, *(n for n, _ in name[:3])])
    return None


_WRITTEN = {"asus": "ASUS", "lego": "LEGO", "benq": "BenQ", "tplink": "TP-Link", "wtec": "W-TEC", "oralb": "Oral-B", "vtac": "V-TAC", "gskill": "G.Skill", "sandisk": "SanDisk", "delonghi": "De'Longhi",
            "viewsonic": "ViewSonic", "adata": "ADATA", "smallrig": "SmallRig", "steelseries": "SteelSeries", "hyperx": "HyperX", "gopro": "GoPro", "oneplus": "OnePlus", "irobot": "iRobot", "mediatech": "Media-Tech",
            "optimx": "OptimX", "xtorm": "Xtorm", "glinet": "GL.iNet", "ihunt": "iHunt", "akg": "AKG", "calvin": "Calvin Klein", "dolce": "Dolce & Gabbana", "hugo": "Hugo Boss", "boss": "Hugo Boss", "black": "Black+Decker", "dlink": "D-Link", "levis": "Levi's", "campari": "Campari", "loreal": "L'Oréal"}


def has_brand(query: str) -> bool:
    return any(w in _BRANDS or w in LINE_BRAND or w in MAKERS and w not in _SKIP for w in (_plain(x) for x in query.split()))


@lru_cache(maxsize=20000)
def brand_of(title: str) -> str | None:
    """"Casti gaming LOGITECH G733" -> "Logitech"; what it is compatible with comes later and does not count."""
    words = title.split()[:12]
    for i, w in enumerate(words):
        p = _plain(w)
        if p in ("absolut", "columbia", "intenso") and "cafea" in norm(title):
            continue  # "Lavazza Espresso Intenso": a taste, a country
        if re.fullmatch(r"black.{0,4}decker", p) or p == "black" and "decker" in _plain("".join(words[i + 1:i + 3])):
            return "Black+Decker"
        if p == "dolce" and "abbana" not in " ".join(words[i:i + 3]):
            continue  # "Dolce Gusto"
        if p in ("pentru", "compatibil", "compatibila", "for"):
            return None
        if p not in ("gusto", "dog", "star") and (p in _BRANDS or p in LINE_BRAND or p in MAKERS and p not in _SKIP):
            b = LINE_BRAND.get(p, p) if p not in BRANDS else p
            return _WRITTEN.get(b) or (b.upper() if len(b) <= 3 else b.capitalize())
    return None


def _made(brand: str, shown_brand: str, name: list, raw: list, low: list, i: int) -> tuple[str, str]:
    shown, key = [raw[i].strip("-–:.")], [low[i].split("/")[0]]
    suffix = low[i + 1] in ("bt", "nc", "tws") if i + 1 < len(low) else False  # "520 BT" is "520BT"
    if not suffix and (key[0].isdigit() or _ONLY_NAMED.fullmatch(key[0]) or key[0] in _ROMAN) and name:
        key[0] = name[-1][1] + key[0]
    for j in range(i + 1, min(i + 5, len(low))):
        if low[j] in ("bt", "nc", "tws") and key[-1][-1:].isdigit():
            key[-1] += low[j]
        elif low[j] in _AFTER:
            key.append(low[j])
        elif low[j] in ("nfc", "dual", "smartwatch"):
            continue
        else:
            break
        if low[j] != "5g":  # half of the stores do not write it
            shown.append(raw[j])
    key[1:] = [k for k in key[1:] if k != "5g"]
    return " ".join([brand, *key]), " ".join([shown_brand, *(n for n, _ in name[-3:]), *shown])


def summary(offers: list[dict], query: str) -> list[dict]:
    """What to show for a general search; nothing when it already names a model, or when there is little to choose from."""
    if names_a_model(" ".join(w for w in query.split() if not _SPEC.fullmatch(_plain(w)))) or twins.codes(query.upper()):
        return []
    usable = [o for o in offers if not (o["sh"] or o["out_of_stock"] or o.get("suspect") or o.get("refurbished"))]
    all_ = found(usable, twins._shop)
    asked = set(norm(query).split())
    out = [m for m in all_ if set(norm(m["name"]).split()) - asked]
    return out[:12] if len(out) >= 3 else []


def found(offers: list[dict], shop_of) -> list[dict]:
    """The models of a list of offers, the ones sold by most stores first."""
    groups: dict[str, list] = {}
    for o in offers:
        if m := model_of(o["title"]):
            groups.setdefault(m[0], []).append((m[1], o))
    out = []
    longer = {" ".join(n.lower().split()[:2]) for k, ms in groups.items() for n, _ in ms if len(n.split()) > 2}
    for key, members in groups.items():
        # "Samsung Galaxy", "JBL Live": the beginning of many names, not a model
        if key[0] == "?" and (len(members) < 2 or len(key.split()) == 2 and key[1:] in longer):
            continue
        names = Counter(n for n, _ in members)
        best = min((o for _, o in members), key=lambda o: o["price"])
        name = min(names, key=lambda n: (-names[n], len(n)))
        out.append({"name": name, "price": best["price"], "image": best.get("image") or next((o["image"] for _, o in members if o.get("image")), None),
                    "stores": len({shop_of(o) for _, o in members}), "offers": len(members)})
    return sorted(out, key=lambda m: (-m["stores"], -m["offers"], m["price"]))
