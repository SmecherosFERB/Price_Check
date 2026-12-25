"""Matching titles to the search, prices, stock, condition and product-name suggestions.

The word lists below deliberately stay Romanian (plus some English): they match the text of Romanian stores."""
import difflib
import os
import re
import unicodedata
from functools import lru_cache

import plurals

ACCESSORY_WORDS = {"husa", "huse", "carcasa", "folie", "folii", "sticla", "geam", "cablu", "incarcator",
                   "display", "ecran", "adaptor", "suport", "capac", "baterie", "acumulator", "piese",
                   "dopuri", "tips", "curea", "bratara", "protectie", "skin", "sticker", "set", "kit",
                   "compatibil", "compatibila", "compatibile", "pentru", "inlocuire", "replacement",
                   "case", "cover", "strap", "charger", "cable", "stand", "holder", "mount", "cage", "grip",
                   "geanta", "rucsac", "filtru", "trepied", "telecomanda", "manson", "bumper", "lens", "protector",
                   "hub", "docking", "acopera", "etui", "toc", "breloc", "sleeve", "pouch", "joc", "jocuri", "panou", "panouri", "faceplate",
                   # ads from other countries (e.g. Vinted): case / screen protector / charger
                   "obal", "pouzdro", "kryt", "tok", "hulle", "huelle", "schutzhulle", "etui", "funda", "custodia",
                   "nabijecka", "sklo",
                   # plurals and parts sold on their own
                   "baterii", "acumulatori", "battery", "batteries", "incarcatoare", "ventilatoare", "cauciuc", "cauciucuri",
                   "anvelopa", "anvelope", "amortizor", "portbagaj", "elice", "elici", "accesoriu", "accesorii", "licenta",
                   "lentila", "alimentator", "parasolar", "easyglass", "hofi", "bezel", "skatez", "picioruse"}
# "Bormasina cu acumulator", "Aspirator fara cablu": here the word describes the product itself
WITH_WORDS = {"cu", "pe", "fara", "with", "without"}
# "Laptop pentru gaming", "Tableta pentru copii": who or what it is for, not the product it fits
USE_WORDS = {"incalzire", "incalzirea", "calorifer", "calorifere", "centrala", "barba", "zona", "corp", "par", "fata", "gaming", "jocuri", "birou", "office", "copii", "copil", "scoala", "seniori", "varstnici", "barbati", "femei",
             "bunici", "podea", "perete", "tavan", "camera", "camere", "casa", "acasa", "exterior", "interior", "business", "studenti", "programare", "editare", "sport", "incepatori", "somn", "golf", "mac", "windows", "ciclism", "triatlon", "apa", "camion", "rulota", "alergare", "inot", "calatorie", "calatorii", "muzica", "filme", "streaming", "electronice", "gradina", "bucatarie", "baie", "dormitor", "paine", "felii"}

# accessories that are products of their own elsewhere (a keyboard is an accessory only when a tablet is searched)
FAMILY_ACCESSORIES = (
    ({"ipad", "tab", "pad", "tableta", "matepad", "iphone", "galaxy", "surface", "kindle", "kobo"},
     {"keyboard", "tastatura", "stylus", "creion", "pencil", "folio", "easyglass"}),
    ({"oneblade", "sonicare", "periuta", "ras"}, {"cap", "capete", "lama", "lame", "rezerva", "rezerve"}),
    ({"casti", "quietcomfort", "airpods", "headphones"}, {"pads", "earpads", "bureti", "pernite", "pernute"}),
    ({"airtag"}, {"strap", "holder", "breloc", "loop", "keyring", "inel"}),
    ({"nintendo", "switch", "ps4", "ps5", "xbox", "playstation"},
     {"camera", "card", "controller", "controler", "maneta", "manete", "volan", "joystick", "gamepad", "casti", "casca"}),
    ({"roborock", "dreame", "dyson", "roomba", "deebot", "ecovacs", "tineco", "aspirator", "vacuum"},
     {"filtre", "perie", "perii", "saci", "rola", "lavete", "furtun", "cap", "capat", "teava", "tub", "wand", "duza"}),
    ({"karcher"}, {"lance", "furtun", "racord", "duza", "perie", "pistol", "filtru", "piese", "spumare", "teava"}),
    ({"instax"}, {"album", "rama", "film", "filme", "hartie"}),
    ({"espressor", "espressoare", "expresor", "magnifica", "cafetiera", "nespresso", "vertuo", "tassimo"},
     {"capsule", "bloc", "erogator", "carafa", "garnitura", "garnituri", "rasnita", "tampere", "tamper", "filtru", "decalcifiant", "oring",
      "pompa", "rezervor", "termobloc", "duza"}),
    ({"imprimanta", "laserjet", "pixma", "ecotank", "multifunctionala"},
     {"toner", "cartus", "cartuse", "cerneala", "roata", "pad", "rola", "cuptor", "cilindru", "drum", "duza", "fuser"}),
)
CONSOLE_WORDS = {"nintendo", "switch", "ps4", "ps5", "playstation", "xbox", "sony", "microsoft", "consola", "series", "one",
                 "oled", "slim", "pro", "lite", "digital", "x", "s"}
# what may stand before the console name when the console itself is sold
CONSOLE_LEAD = {"amanet", "consola", "console", "pachet", "bundle", "urgent", "stare", "perfecta", "impecabila", "ca", "sigilat",
                "sigilata", "resigilat", "modat", "portabila", "gaming"}
DRONE_PARTS = {"lens", "lentila", "lentile", "filter", "filtr", "filtre", "filtru", "adapter", "adaptor", "handle", "maner", "uchwyt",
               "mount", "montura", "tripod", "trepied", "grip", "strap", "elice", "elici"}
DRONE_CAMERA = {"dji", "drona", "gopro", "insta360"}
CASE_MATERIALS = {"titanium", "aluminium", "argintie", "neagra", "otel", "aliaj", "titan", "aluminiu", "inoxidabil", "metal", "metalica", "plastic", "ceramica", "din"}
# "Tableta ... Husa Verde", "Smartwatch ... Curea": the title names the device first, so the rest comes with it
DEVICE_LEAD = {"aparat", "telefon", "smartphone", "smartwatch", "tableta", "ebook"}

# "Cage pentru Canon EOS R50": a linking word before the searched product => it is an accessory for it
FOR_WORDS = {"pentru", "for", "compatibil", "compatibila", "compatibile", "fits", "destinat", "destinata"}

# after the model number: a letter ("R50 V", "Pixel 8 a"), roman numerals ("A7 III"), GPU suffixes ("4060 Ti")
ROMAN_DIGITS = {"2": "ii", "3": "iii", "4": "iv"}
ROMAN = {"ii", "iii", "iv", "v", "vi", "vii"}
SUFFIX_WORDS = {"ti", "super", "xt", "xtx", "gt", "gts", "mk2", "mkii", "mark"}

# words that change the model when they follow a number: "Buds 5" is not "Buds 5 Pro", "iPhone 15" is not "iPhone 15 Pro"
VARIANT_WORDS = {"pro", "max", "plus", "ultra", "lite", "mini", "neo", "se", "fe", "air", "prime",
                 "edge", "nano", "fusion", "play", "xl", "xs", "xr", "classic", "sport", "active"}

REFURB_RE = re.compile(r"\b(sh\d{4,}|resigilat\w*|reconditionat\w*|refurbished|renewed|second hand|secondhand|sh|"
                       r"folosit\w*|utilizat\w*|open box|grad[ae]? [abc]|grade [abc]|ca nou[a]?|demo|"
                       r"expus\w*|consignatie|recertificat\w*|returnat\w*)\b")
OUT_OF_STOCK_RE = re.compile(r"(stoc epuizat|epuizat|indisponibil|nu (este|e) (in|pe) stoc|fara stoc|"
                             r"stoc 0|out of stock|sold out|nu mai este disponibil|momentan indisponibil|"
                             r"nu se mai fabrica|nu mai e disponibil)")

# category words at the start of a title, skipped when we build a clean product name
TITLE_LEAD_WORDS = {"casti", "telefon", "mobil", "smartphone", "tableta", "laptop", "notebook", "televizor",
                  "tv", "monitor", "ceas", "smartwatch", "boxa", "boxe", "portabila", "consola", "aparat",
                  "foto", "camera", "video", "true", "wireless", "bluetooth", "in", "ear", "over", "on",
                  "gaming", "sistem", "audio", "bratara", "fitness", "imprimanta", "router", "mouse",
                  "tastatura", "soundbar", "frigider", "masina", "de", "spalat", "aspirator", "robot",
                  "obiectiv", "drona", "proiector", "difuzor", "hard", "disk", "ssd", "placa", "memorie",
                  "procesor", "sursa", "unitate", "telefoane", "mobile", "tws", "inteligent", "smart"}


_SCREEN_RE = re.compile(r"(?<![\d.,])(1[0-8])[.,]((?<=10.)[14]|(?<=11.)6|(?<=13.)3|(?<=14.)1|(?<=15.)[46]|(?<=16.)1|(?<=17.)3)(?![\d.,]*\d| ?(?:mm|cm|kg|g|l|ml|m|w|kw|v|ah|mah|lei|ron|gb|tb|mp|x|mm2|bari?)\b)", re.I)
_INCH_RE = re.compile(r"(\d+(?:[.,]\d)?)\s*(?:\"|''|\u201d|\u2033|inch(?:es)?\b|inchi\b|inci\b|toli\b|(?:zoll|tzoll?|coli)\b)", re.I)
_SLASH_GB_RE = re.compile(r"\b(\d{1,2})\s*(?:gb)?\s*/\s*(\d{2,4})\s*(gb|tb)\b", re.I)


# names written by ear, in searches and in ads ("Vand ifon 13"): such ads are easy to miss, so they are often cheap
BY_EAR = ((re.compile(r"\b(?:a?if+on|iphon|ipone|ihpone|iphne|iphome|aiphone|ajfon|i phone)(?=\d|\b)", re.I), "iphone"),
          (re.compile(r"\b(?:airpod|air pods|e[iy]rpods?|erpods?|airpords?)\b", re.I), "airpods"),
          (re.compile(r"\b(?:ple[iy] ?ste[iy]s?[ht]?ion|playst?ation|play station|playsation)\b", re.I), "playstation"),
          (re.compile(r"\b(?:samsug|samung|samsumg|samsng|sansung|sumsung|samsun)\b", re.I), "samsung"),
          (re.compile(r"\b(?:xiaomy|xiomi|xaomi|siaomi|xiami|shaomi)\b", re.I), "xiaomi"),
          (re.compile(r"\b(?:huawey|huwei|hauwei|huavei|huawai)\b", re.I), "huawei"),
          (re.compile(r"\bleptop\b", re.I), "laptop"), (re.compile(r"\b(?:bosh|boch)\b", re.I), "bosch"),
          (re.compile(r"\b(?:deloghi|delongi|dilonghi)\b", re.I), "delonghi"))
_EAR_HINT = re.compile(r"fon|pho|ipo|pod|por|ple|play|sam|sum|san|xi|xa|si|sha|hu|ha|lept|bo[sc]h|elo|ilo", re.I)


def by_ear(text: str) -> str:
    for wrong, right in BY_EAR if _EAR_HINT.search(text) else ():
        text = wrong.sub(lambda m: m[0] if m[0].lower() == right else right, text)
    return text


# two names for the same thing: what stores write -> how it is compared (and what people search)
_SAME_THING = [(re.compile(p, re.I), name) for p, name in (
    (r"\b(?:aparat|ma[sș]in[aă]) (?:de |pentru )?vid(?:at|are)\b", "vidator"),
    (r"\bma[sș]in[aăi]?i? (?:de |electric[aă] de )?g[aă]uri(?:t|re)\b", "bormasina"),
    (r"\bpolizo(?:r|are) unghiular(?:e)?\b", "polizor flex"),
    (r"\b(?:moto|electro)?-?fer[aă]str[aă]u cu lan[tț]\b|\bmoto-?fi?er[aă]str[aă]u\b", "drujba"),
    (r"\busc[aă]toa?re? (?:de |pentru )?p[aă]r\b", "foen"),
    (r"\bpantofi sport\b|\bpantofi (?:de |pentru )?alergare\b|\badida[sș]i\b", "sneakers"),
    (r"\bhard[ -]?disk(?: drive)?\b", "hdd"), (r"\b(?:memorie|stick|flash|unitate|pen)(?: de)?(?: memorie)? ?-?(?:usb|flash|drive)\b(?: usb| flash| drive)*", "stick usb"),
    (r"\bf[aă]r[aă] fire?\b", "wireless"), (r"\bmicro ?sd[hx]c\b", "microsd"),
    (r"\bcombin[aă] frigo\w*", "combina frigorifica frigider"),
    (r"\blad[aă] (?:frigorific[aă]|(?:de )?congelar?e?|congelator)\b", "lada congelator"),
    (r"\b(?:ap[aă] de toalet[aă]|eau de toilette)\b", "parfum edt"),
    (r"\bblack ?(?:&|\+|and|n) ?decker\b", "black decker"), (r"\bb ?& ?o\b(?= )", "bang olufsen"),
    (r"\bciocan (?:de )?lipit\b|\bpistol (?:de )?lipit\b(?! (?:la )?cald)", "letcon"))]
# the other name, asked for when a store knows nothing under the one searched
OTHER_NAMES = {"vidator": "aparat vidat", "perdele": "perdea", "draperii": "draperie", "inele": "inel", "dama": "femei", "femei": "dama", "bormasina": "masina de gaurit", "flex": "polizor unghiular", "drujba": "motofierastrau", "foen": "uscator de par",
               "adidasi": "pantofi sport", "1440p": "QHD", "2160p": "4K", "1080p": "Full HD", "sneakers": "pantofi sport", "letcon": "ciocan de lipit", "frigider": "combina frigorifica", "congelator": "lada frigorifica", "stick": "memorie", "airfryer": "friteuza cu aer cald"}


_ONLY_A_CONSOLE = re.compile(r"(?:nintendo )?switch(?: 2| lite| oled)?|(?:sony )?(?:ps ?[45]|playstation ?[45])(?: slim| pro)?|(?:microsoft )?xbox (?:one|series)(?: [xs])?|steam deck(?: oled)?", re.I)


_SIZE = re.compile(r"\d{2,3}[x\u00d7*]\d{2,3}(?:[x\u00d7*]\d{1,3})?(?:cm)?", re.I)


def other_name(q: str) -> str | None:
    """"bormasina bosch" -> "masina de gaurit bosch"."""
    words = q.split()
    if _ONLY_A_CONSOLE.fullmatch(q.strip()):
        return "consola " + q  # a store with a thousand cases for it shows those first
    if any(_SIZE.fullmatch(w) for w in words) and (short := [w for w in words if not _SIZE.fullmatch(w) and w.lower() != "cm"]):
        return " ".join(short)  # "saltea 160x200": few stores can search "160 x 200"; the titles are checked here
    for i, w in enumerate(words):
        if w.lower() in OTHER_NAMES and (w.lower() != "stick" or "usb" in q.lower()):  # not a "selfie stick"
            return " ".join(words[:i] + [OTHER_NAMES[w.lower()]] + words[i + 1:])
    return one if (one := plurals.one(q)) != " ".join(words) else None


# "GTA V" = "Grand Theft Auto 5", "Diablo IV" = "diablo 4", "fc26" = "FC 26"
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "xv": "15", "xvi": "16"}
_GAMES = re.compile(r"\b(?:gta|grand theft|diablo|final fantasy|civilization|resident evil|fallout|battlefield|dark souls|red dead redemption|mafia|street fighter|age of empires|"
                    r"last of us|crusader kings|hearts of iron|mortal kombat|tekken|warcraft|starcraft|god of war|call of duty|black ops|modern warfare|fc ?\d\d|fifa|nba)", re.I)
_GAME_NO = re.compile(r"\b(gta|diablo|final fantasy|civilization|resident evil|fallout|battlefield|dark souls|red dead redemption|mafia|street fighter|age of empires|last of us(?: part)?|"
                      r"crusader kings|hearts of iron|mortal kombat|tekken|warcraft|starcraft|god of war|call of duty|black ops|modern warfare) ?(" + "|".join(sorted(_ROMAN, key=len, reverse=True)) + r")\b")


@lru_cache(maxsize=20000)  # the same titles come back every time another store answers
def norm(text: str) -> str:
    text = by_ear(text or "").replace("\u00d7", "x")  # "160×200"
    for rx, name in _SAME_THING:
        text = rx.sub(name, text)
    text = re.sub(r"\[[^\]]*\bcases?\]", " ", text or "", flags=re.I)  # "[IPHONE 15 CASES]": the category, not the product
    if text and ("'" in text or "\u2019" in text or "`" in text):  # "L'Oréal" = "Loreal", "Levi's" = "Levis"
        text = re.sub(r"\bl['\u2019`]\s?or(?=[eé]al)", "lor", re.sub(r"(?<=[a-z]{3})['\u2019`]s\b", "s", text, flags=re.I), flags=re.I)
    text = _INCH_RE.sub(lambda m: re.sub(r"[.,]", "p", m.group(1)) + "inch ", text or "")  # 15.6" -> 15p6inch
    text = _SCREEN_RE.sub(lambda m: m[1] + "p" + m[2] + "inch ", text)  # "laptop 15.6": nothing else has such a size
    text = _SLASH_GB_RE.sub(r"\1gb \2\3", text)  # "8/256GB" -> "8gb 256gb"
    text = re.sub(r"\+\s*\d{0,2}\s*(?=(?:hus|foli|carcas)\w+)", " cu ", text, flags=re.I)  # "14T Pro + 5 Huse"
    text = re.sub(r"\s\+\s*(?=[^\W\d])", " cu ", text)  # "XM5 + Case" = "XM5 cu Case" ("Pro+" stays "pro plus")
    text = re.sub(r"[™®©•·●|‐‑‒–—―]", " ", text)  # "Ryzen™ 7", "256GB•Bateria": must not glue two words together
    text = unicodedata.normalize("NFKD", text.replace("ł", "l")).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"(?<=[a-z0-9])\+", " plus", text)  # "S24+" -> "s24 plus", "Pro+" -> "pro plus"
    text = re.sub(r"(?<=[\d ])promax\b", " pro max", text)  # "15PROMAX"
    text = re.sub(r"\b(air|pro)(1[13456])\b", r"\1 \2", text)  # "MacBook Air13"
    text = re.sub(r"(?<=\d)(pro|max|plus|ultra|lite|mini)\b", r" \1", text)  # "5pro" -> "5 pro"
    text = re.sub(r"(?<=\d{4})(ti|super|xtx|xt|btu)\b", r" \1", text)  # "RTX 5070Ti", "12000BTU"
    text = re.sub(r"\b(airpods|ipad|iphone|macbook)(pro|air|mini)\b", r"\1 \2", text)  # "AirpodsPro"
    text = re.sub(r"\b(google|samsung|apple|xiaomi|huawei|sony)(pixel|galaxy|iphone|ipad|watch|macbook|redmi|playstation)", r"\1 \2", text)
    text = re.sub(r"\b(?:apple )?i ?watch\b", "apple watch", re.sub(r"\btplink\b", "tp link", text))
    text = re.sub(r"\b(?:playstation|ps) ?(5 )?vr ?2\b", "ps vr2", text)  # "PSVR2", "PlayStation VR2"
    text = re.sub(r"\bporturi (\d{1,2})\b(?! ?port)", r"\1porturi", re.sub(r"\b(\d{1,2})[ -]?(?:porturi|ports?)\b", r"\1porturi", text))
    text = re.sub(r"\bgeforce(?=[rg]tx)", "geforce ", text)
    text = re.sub(r"\b(rtx|gtx)(\d{3,4})\b", r"\1 \2", text)
    text = re.sub(r"\bio seri(?:es|a) (?=\d)", "io ", text)  # "Oral-B iO Series 5"
    text = re.sub(r"\bplus (?=\d{1,2} ?(?:hus|foli)\w+)", "cu ", text)  # "One plus 13 plus 2 huse"
    text = re.sub(r"\bsmart ?skin\b", "smartskin", text)  # the sensor of Philips Lumea
    text = re.sub(r"\bpick[ -]up\b", "pickup", text)
    text = re.sub(r"\bdualzone\b", "dual zone", re.sub(r"\b(\d+) ?litri\b", r"\1l", text))
    if _GAMES.search(text):
        text = _GAME_NO.sub(lambda m: f"{m[1]} {_ROMAN[m[2]]}", re.sub(r"\bgrand theft auto\b", "gta", text))
        text = re.sub(r"\b(gta|fc|fifa|nba) ?(\d\d?)\b", r"\1 \2", text)
    text = re.sub(r"\b(?:full ?hd|fhd|1080p|1920 ?x ?1080)\b", "full hd", text)
    text = re.sub(r"\b(?:w?qhd|quad ?hd|1440p|2560 ?x ?1440)\b", "qhd", text)
    text = re.sub(r"\b(?:(?:4k )?(?:uhd|ultra ?hd)(?: 4k)?|2160p|3840 ?x ?2160)\b", "4k", text)
    if "monitor" in text:
        text = re.sub(r"\b2k\b", "qhd", text)
    text = re.sub(r"\bptr?\b", "pentru", re.sub(r"\bmiband\b", "mi band", text))
    text = re.sub(r"\b(?:mi )?(?:smart )?band (?=\d)", "band ", text)  # "Mi Band 9" = "Xiaomi Smart Band 9"
    text = re.sub(r"\bgo pro\b", "gopro", re.sub(r"\bx box\b", "xbox", text))
    text = re.sub(r"\bapple ?pencil", "apple pencil", re.sub(r"\bsteamdeck\b", "steam deck", re.sub(r"\bair fryer\b", "airfryer", text)))
    # "Logitech PRO X 2 Superlight", "Pro X Superlight 2" = "G Pro X Superlight 2"
    text = re.sub(r"\b(?:g )?pro x ?(2 )?superlight\b", lambda m: "g pro x superlight " + (m[1] or ""), text)
    text = re.sub(r"\bgopro (\d{1,2}) hero\b", r"gopro hero \1", text)
    text = re.sub(r"\b(w[hf])(?=1000xm\d)", r"\1 ", text)  # "WH1000XM5" = "WH-1000XM5"
    text = re.sub(r"(1000xm\d)[a-z]{1,2}\b", r"\1", text)  # "WH-1000XM5B", "WH-1000XM5SA": the color
    text = re.sub(r"\bf\s*/?\s*(\d+)[.,](\d)\b", r" \1 \2 ", text)  # "f/1.8", "F1.8" = "1.8"
    text = re.sub(r"\b(\d{1,2})[. ](\d{3})\s*btu\b", r"\1\2 btu", text)  # "12.000 BTU"
    text = re.sub(r"\b([a-z]+\d+[a-hj-z]?)(iii|ii|iv)\b", r"\1 \2", text)  # "A7IV" = "A7 IV" (not "R50V", another camera)
    text = re.sub(r"\btab s ?(\d{1,2})[.,](\d)\b", r"tab s \1p\2inch", text)  # "Galaxy Tab S 10.5" (2014) is not the Tab S10
    text = re.sub(r"\bms ?(\d{3}) ?c\b", r"ms \1", text)  # Stihl "MS 180C"
    text = re.sub(r"\b(\d{2,3})(?:x| x )(\d{2,3})(?: ?cm\b)?(?![\d.]| ?(?:x|mm|gb))", r"\1x\2", text)  # "160 x 200 cm"
    text = re.sub(r"\b([12]\d5|3[0-3]5)[ /.-]{1,2}([3-8][05])(?:[ /.-]{0,2}z?r[ /]?|/)(1[3-9]|2[0-4])c?\b", r"\1\2r\3", text)  # tyres: "205/55 R16"
    text = re.sub(r"\b(\d{1,2})(?:[.,](\d))? ?kw\b", lambda k: k[1] + (f"p{k[2]}" if (k[2] or "0") != "0" else "") + "kw", text)  # "3 kW", "3,5kW"
    text = re.sub(r"\b(\d{1,4}) ?(ml|usi|persoane|locuri)\b", r"\1\2", text)  # "100 ml", "dulap 3 usi", "cort 4 persoane"
    text = re.sub(r"\bse(?=20\d\d\b)", "se ", text)  # "iPhone SE2022"
    if "aer cond" in text and "btu" not in text:
        text = re.sub(r"\b(9000|12000|18000|24000)\b", r"\1 btu", text)
    text = re.sub(r"\b(\d{1,2}w) (\d\d)\b", r"\1\2", text)  # "5W-40"
    if "hdmi" in text or "displayport" in text:  # HDMI 2.1 is not HDMI 2.0
        text = re.sub(r"\bv? ?([12])[.,]([0-4])[ab]?\b(?! ?(?:m|metri|metru)\b)", r" \1p\2 ", text)
    if "jant" in text:
        text = re.sub(r"\br ?(1[3-9]|2[0-3])\b", r"\1inch", text)  # "Jante R17"
    text = re.sub(r"\bframe (43|50|55|65|75|85)\b(?! ?inch)", r"frame \1inch", text)  # the sizes of the Samsung Frame TV
    text = re.sub(r"\b(?:qe|ue|gq|tq)?(43|50|55|65|75|85)(ls\d\d\w*)", r"\1inch \2", text)  # "QE55LS03HW"
    text = re.sub(r"\bsonicare (?:series )?(?:diamond ?clean )?(?:series )?(?=\d{4}\b)", "sonicare ", text)
    text = re.sub(r"\bactive noise cancell?(?:ing|ation)\b", "anc", re.sub(r"\bnuc(?=\d)", "nuc ", text))
    text = re.sub(r"\bmagnificas\b", "magnifica s", re.sub(r"\bde\W?longhi\b", "delonghi", text))
    text = re.sub(r"\b([dhtu][a-z]{2}\d{3})(?:z[a-z]{0,2}|r[a-z]{1,2})\b", r"\1", text)  # Makita "DDF485Z": the same tool, without batteries
    if not re.search(r"\d ?mm\b|\bobiectiv|\bcanon\b|\bsigma\b", text):  # "1.5 m" is not "5m" (the "2.8L" of a lens stays as it is)
        text = re.sub(r"\b(\d{1,3})[.,](\d{1,2}) ?(m|l|kg|ah)\b", lambda m: m[1] + (f"p{m[2]}" if m[2].strip("0") else "") + m[3], text)
        text = re.sub(r"\b(\d{1,3}) (m|kg|ah)\b", r"\1\2", text)
    if re.search(r"\b(?:saltea|saltele|pat|paturi|topper|lenjerie|cearsaf|husa)\b", text):  # "160 / 200", "160x 200", "200x160" -> "160x200"
        text = re.sub(r"\b(\d{2,3}) ?[x/] ?(\d{2,3})\b(?! ?x)", lambda m: "x".join(sorted(m.groups(), key=int)) if 180 <= max(int(m[1]), int(m[2])) <= 220 and 60 <= min(int(m[1]), int(m[2])) else m[0], text)
    if "xiaomi" in text and re.search(r"\bscooter\b|\btrotinet", text):  # "Xiaomi Electric Scooter 4 Pro", "Trotineta Xiaomi Mi 4 Pro"
        text = re.sub(r"\b(?:xiaomi )?(?:mi )?(?:electric )?scooter (?=\d)", "trotineta xiaomi ", text)
        text = re.sub(r"\bxiaomi mi (?=\d)", "xiaomi ", text)
    if "lg" in text:  # the size and the series are glued in the codes of LG TVs: "OLED55C54LA", "55C52LA"
        text = re.sub(r"\b(?:oled)?(\d{2})([bcg]\d)(\d?[a-z]{2,3}|\d)\b", r"oled \1 \2 \3", text)
    # generatii: "(2nd generation)", "gen 2", "generatia a 2-a", "2. gen" -> "2"
    text = re.sub(r"\(?\b(\d{1,2})\s*(?:st|nd|rd|th|\.)?\s*gen(?:eration|eratie|eratia)?\b\)?", r" \1 ", text)
    text = re.sub(r"\(?\bgen(?:eration|eratia|eratie)?\.?\s*(?:a\s+)?(\d{1,2})(?:\s*-?\s*a)?\b\)?", r" \1 ", text)
    text = re.sub(r"\bplay\s*station\s*(\d)\b", r"ps\1", text)  # "PlayStation 5" = "PS5"
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


FILLER_WORDS = {"pret", "preturi", "pretul", "ieftin", "ieftina", "ieftine", "ieftini", "oferta", "oferte",
                "cumpara", "cumpar", "cel", "cea", "mai", "bun", "buna", "best", "price", "reducere", "reduceri",
                "promo", "promotie", "online", "magazin", "romania", "ro", "lei"}


# how people shorten names; stores only know the full ones
SHORT_NAMES = (*BY_EAR,
               (re.compile(r"\btablet[aăe]? (?:samsung )?(?:galaxy )?(?=[as]\d{1,2}\b)", re.I), "tableta samsung galaxy tab "),
               (re.compile(r"\bxm([3-6])\b", re.I), r"1000xm\1"),
               (re.compile(r"\b(?:ma[sș]in[aă]|aparat|automat) de (?:f[aă]cut )?cafea\b", re.I), "espressor"),
               (re.compile(r"\bip ?(1[1-9]|[78]|x[rs]?|se)\b", re.I), r"iphone \1"),
               (re.compile(r"\bmbp\b", re.I), "macbook pro"), (re.compile(r"\bmba\b", re.I), "macbook air"),
               (re.compile(r"\bloreal\b", re.I), "l'oreal"), (re.compile(r"\b(jack daniel|johnson|levi|kiehl|lay|hellmann|ballantine|church)s\b(?!')", re.I), r"\1's"),
               (re.compile(r"\b(s2[1-9]|note ?20)u\b", re.I), r"\1 ultra"), (re.compile(r"\bsg (s\d\d|a\d\d)\b", re.I), r"samsung galaxy \1"),
               (re.compile(r"\bapp (\d?) ?(?=pro|max)", re.I), r"airpods \1"), (re.compile(r"\b(\d\d) ?pm\b", re.I), r"\1 pro max"))


def full_names(q: str) -> str:
    for short, full in SHORT_NAMES:
        q = short.sub(full, q)
    return q


def clean_query(q: str, expand: bool = True) -> str:
    """Drop the words that do not describe the product ("pret iphone 16 ieftin" -> "iphone 16")
    and write shortened names in full ("ip 15 pro" -> "iphone 15 pro", "s25u" -> "s25 ultra")."""
    words = (full_names(q) if expand else q).split()
    kept = [w for w in words if norm(w) not in FILLER_WORDS]
    return " ".join(kept or words)


# ---------- prices ----------

_PRICE_WITH_CURRENCY = re.compile(r"(\d{1,3}(?:[.,\s ]\d{3})+|\d+)(?:[,.](\d{1,2}))?\s*(?:lei|ron)\b", re.I)


def parse_price(text) -> float | None:
    """Read a price: 1.299,99 / 1299.99 / 1 299,99 lei / 129999 (no decimals) / number."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text) if text > 0 else None
    raw = re.sub(r"(?<=\d)\s+(?=[,.]\d)", "", str(text))  # "35 ,99 RON" -> "35,99 RON"
    raw = re.sub(r"(?<=\d)([.,])\s+(?=\d{2}\s*(?:lei|ron)\b)", r"\1", raw, flags=re.I)  # "2049. 00 lei" (decimals apart)
    m = list(_PRICE_WITH_CURRENCY.finditer(raw))
    if m:  # if it has "lei"/"RON", take the price attached to the currency (not "30" from "minim 30 zile")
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
    """Price from HTML shaped like 1.299<sup>99</sup> Lei (decimals in <sup>)."""
    if el is None:
        return None
    sup = el.find("sup")
    if sup is not None:
        # whole part = the text before <sup>, however deep ("<span>3.999</span><sup>,99</sup>")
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


# ---------- matching ----------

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
COLOR_NAMES = ("Black", "White", "Blue", "Red", "Green", "Yellow", "Gray", "Silver", "Gold", "Pink", "Purple", "Orange", "Brown", "Beige",
               "Teal", "Ultramarine", "Mint", "Coral", "Cyan", "Bronze", "Lime", "Sage", "Lavender")
_COLOR_NAME = {w: name for name, group in zip(COLOR_NAMES, COLOR_GROUPS, strict=True) for w in group}


def variant_tags(title: str) -> dict[str, str]:
    """What tells apart the offers of one product: {"storage": "256 GB", "color": "Black", "size": "46 mm"}."""
    out, words = {}, norm(title)
    # "8GB 256GB": the memory is the small one; "16GB 1TB" too
    words = re.sub(r"\b(\d{2,4}) ?(?:giga|gigabytes?|ssd)\b", r"\1gb", re.sub(r"\bssd ?(\d{2,4})\b(?! ?(?:gb|tb))", r"\1gb", words))
    sizes = {int(n) * (1024 if u == "tb" else 1) for n, u in re.findall(r"\b(\d{1,4}) ?(gb|tb)\b", words)}
    storage = [n for n in sizes if n >= 64 and n in {64, 120, 128, 240, 250, 256, 480, 500, 512, 960, 1000} or n and n % 1024 == 0 and n <= 32768]
    if len(storage) == 1:  # several: the ad lists more versions, or two disks
        out["storage"] = f"{storage[0] // 1024} TB" if storage[0] >= 1024 else f"{storage[0]} GB"
    colors = {_COLOR_NAME[w] for w in words.split() if w in _COLOR_NAME}
    if len(colors) == 1:
        out["color"] = colors.pop()
    mm = {n for n in re.findall(r"\b(3[89]|4[0-9]) ?mm\b", words)}
    if len(mm) == 1 and re.search(r"\bwatch|ceas|smartwatch", words):
        out["size"] = f"{mm.pop()} mm"
    return out


CONTROLLERS = {"controller", "controllere", "controler", "maneta", "manete", "gamepad", "joystick"}
# the same accessory under its other names: "huse iphone 15" also finds "Husa ... iPhone 15"
ACCESSORY_GROUPS = [{"husa", "huse", "case", "cover", "etui"}, {"folie", "folii", "protector"}, {"cablu", "cabluri", "cable"},
                    {"incarcator", "incarcatoare", "charger", "alimentator"}, {"carcasa", "carcase"}, {"adaptor", "adaptoare"},
                    {"baterie", "baterii", "acumulator", "acumulatori", "battery"}, {"suport", "suporturi", "stand", "holder"},
                    {"curea", "curele", "bratara", "strap"}, {"toner", "tonere"}, {"cartus", "cartuse"}, CONTROLLERS]
SYNONYM_GROUPS = [*ACCESSORY_GROUPS, {"creatina", "creatine", "creatin"}, {"perdea", "perdele"}, {"draperie", "draperii"}, {"iarba", "gazon"}, {"bebe", "bebelus", "bebelusi"}, {"polizor", "flex"}, {"munte", "montan", "montana", "trekking", "drumetie", "drumetii", "hiking", "outdoor"}, {"whisky", "whiskey"},
                  {"barbati", "barbat", "barbatesti", "barbatesc", "men", "mens", "homme", "uomo"}, {"dama", "dame", "femei", "femeie", "women", "womens", "femme", "donna"}, {"parfum", "parfumuri"}, {"rom", "rum"}, {"anvelopa", "anvelope", "cauciuc", "cauciucuri"}, {"joc", "jocuri"}, {"panou", "panouri"}, {"geanta", "genti"},
                  {"rucsac", "rucsacuri"}, {"filtru", "filtre"}, {"trepied", "trepiede"}, {"gimbal", "stabilizator"}, {"perna", "pernuta", "perne"}, {"telecomanda", "telecomenzi"}, {"elice", "elici"},
                  {"airfryer", "friteuza"}, {"tv", "televizor", "televizoare"}, {"laptop", "notebook", "laptopuri"},
                  {"telefon", "smartphone", "telefoane"}, {"casti", "casca", "headphones", "earbuds", "headset"},
                  {"aspirator", "aspiratoare", "aspirare", "vacuum"},
                  {"ceas", "smartwatch"}, {"boxa", "difuzor", "speaker"}, {"aparat", "camera"}, {"proiector", "videoproiector", "proiectoare", "videoproiectoare"}]
SYNONYMS = {w: g for g in SYNONYM_GROUPS for w in g}
for _g in plurals.GROUPS:  # "Trotineta electrica" for "trotinete electrice"
    _all = _g.union(*(SYNONYMS.get(w, ()) for w in _g))
    SYNONYMS.update({w: _all for w in _g})
_PROTEIN = {"proteina", "proteine", "protein", "proteic", "whey"}
for _w in ("proteina", "proteine", "protein"):  # "100% Pure Whey - 900 g"; not the other way, "whey" is one of them
    SYNONYMS[_w] = SYNONYMS.get(_w, {_w}) | _PROTEIN
SYNONYMS["whey"] = SYNONYMS.get("whey", {"whey"}) | {"zer"}
SYNONYMS["parfum"] = SYNONYMS["parfum"] | {"toilette", "toaleta", "cologne"}  # not the other way: "apa de toaleta" is exact
ACCESSORY_NAMES = {w: g for g in ACCESSORY_GROUPS for w in g}
# words that may stand before the name of an accessory: "Set incarcator", "Adaptor priza incarcator"
NEUTRAL_WORDS = {"set", "kit", "adaptor", "compatibil", "compatibila", "compatibile", "protectie", "pentru", "acumulator"}


def searched_accessory(query: str) -> set[str]:
    """What accessory the search is about, under all its names (empty when it is about a product: "bormasina cu acumulator")."""
    words = norm(query).split()
    qwords = [w for i, w in enumerate(words) if not (i and words[i - 1] in WITH_WORDS)]
    out = set().union(*(ACCESSORY_NAMES.get(w, ()) for w in qwords))
    return out | CONTROLLERS if set(qwords) & {"dualsense", "dualshock"} else out
UNIT_RE = r"(gb|tb|mb|mah|w|kw|hz|inch|in|mp|mm|cm|l|ml|kg|g|m|v|wh|k|usi|persoane|locuri)"


def has_digit(tok: str) -> bool:
    return any(ch.isdigit() for ch in tok)


def is_spec(tok: str) -> bool:
    """"55inch", "256gb", "9kg": a specification, not a model."""
    return bool(re.fullmatch(r"\d+(?:p\d)?" + UNIT_RE + r"|\d{2,3}x\d{2,3}|\d{5}r\d\d", tok))


# "televizor lg oled 55", "monitor dell 27": the number is the screen size, not part of the model name
SCREEN_WORDS = {"tv", "televizor", "televizoare", "monitor", "oled", "qled", "qned", "nanocell", "miniled"}


VALUE_UNITS = {"btu", "mah", "rpm", "dpi", "lumeni", "ansi", "pa", "va", "litri", "wati"}
VALUE_RE = re.compile(r"\d+(?:p\d+)?(?:ah|btu|mah|rpm|dpi|va|porturi)")
YEAR_RE = re.compile(r"20[12]\d")


@lru_cache(maxsize=2000)
def query_groups(query: str) -> list[list[str]]:
    """Split the search into groups that must appear together in the title.

    A word with digits sticks to the word before it ("buds 5"), and a variant
    sticks to the number ("buds 5 pro"). "oppo enco buds 5 pro" -> [oppo] [enco] [buds 5 pro].
    """
    groups: list[list[str]] = []
    tokens = norm(query).split()
    screen = bool(SCREEN_WORDS & set(tokens))
    for n, tok in enumerate(tokens):
        if screen and re.fullmatch(r"\d\d", tok) and 19 <= int(tok) <= 98:
            groups.append([tok + "inch"])
            continue
        if tok in {"cu", "de"} and n and n + 1 < len(tokens):  # "cuptor cu microunde" = "Cuptor microunde", "Fier calcat"
            continue
        if re.fullmatch(r"\d{1,2}w\d\d|[12]p[0-4]", tok):  # "ulei motor castrol 5w40": the grade stands anywhere in the title
            groups.append([tok])
            continue
        if "jante" in tokens and re.fullmatch(r"1[3-9]|2[0-3]", tok):  # "jante aliaj 17"
            groups.append([tok + "inch"])
            continue
        if YEAR_RE.fullmatch(tok):  # "samsung tv 2024": the year can be anywhere in the title
            groups.append([tok])
            continue
        # "ipad air 11": the size, which stores write anywhere ("iPad Air M4 Tableta 11\"")
        if ((tok in {"11", "13"} and "ipad" in tokens) or (tok in {"13", "14", "15", "16"} and "macbook" in tokens)) and groups and groups[-1][-1] in {"air", "pro"}:
            groups.append([tok + "inch"])
            continue
        if tok.isdigit() and tokens[n + 1:n + 2] and tokens[n + 1] in VALUE_UNITS:  # "aer conditionat 12000 btu": a value, not part of the name
            groups.append([tok])
            continue
        if groups and groups[-1][-1] in {"ryzen", "geforce", "radeon", "core", "intel", "xeon"} and re.match(r"\d{4}", tok) or re.fullmatch(r"1000xm\d", tok):
            groups.append([tok])  # "ryzen 9800x3d" finds "Ryzen 7 9800X3D"
            continue
        if re.fullmatch(r"\d{4}(?:mhz)?", tok) and any(t.startswith("ddr") for t in tokens):  # "ddr5 6000 32gb"
            groups.append([tok.removesuffix("mhz")])
            continue
        if len(tok) >= 7 and tok[0].isdigit() and re.search(r"[a-z]", tok) and sum(c.isdigit() for c in tok) >= 3 and not is_spec(tok):
            groups.append([tok])  # "lenovo 83dv00abrm": the part number can be far from the brand
            continue
        if VALUE_RE.fullmatch(tok):  # "ups apc 700va"
            groups.append([tok])
            continue
        # "samsung 990 pro": the brand and a long model number can be apart ("Samsung 1TB 990 PRO")
        # and Canon's bodies are written "Canon 5D" or "Canon EOS 5D"
        if groups and (len(tok) >= 3 and tok.isdigit() and groups[-1][-1] in BRANDS or groups[-1] == ["canon"] and has_digit(tok)):
            groups.append([tok])
            continue
        # only simple numbers ("buds 5", "iphone 16", "16e") stick to the word before;
        # model codes ("s24", "r50", "a55") stand on their own
        if groups and tok[0].isdigit() and not is_spec(tok) and not has_digit(groups[-1][-1]):
            groups[-1].append(tok)
        elif groups and tok in ROMAN_DIGITS.values() and not has_digit(groups[-1][-1]):  # "cloud iii"
            groups[-1].append(tok)
        elif groups and tok in VARIANT_WORDS and any(has_digit(t) for t in groups[-1]):
            groups[-1].append(tok)
        else:
            groups.append([tok])
    return groups


def is_variant_word(w: str) -> bool:
    return w in VARIANT_WORDS or w in ROMAN or w in SUFFIX_WORDS or (len(w) == 1 and w.isalpha())


SIZE_WORDS = {"marimea", "marime", "masura", "nr", "numarul", "numar", "size"}


def group_in_title(words: list[str], group: list[str], qwords: set[str]) -> bool:
    if _group_in_title(words, group, qwords):
        return True
    # a case or a screen protector made for several models: "Folie iPhone 17 / 16 Plus / 16"
    if len(group) == 2 and re.fullmatch(r"\d{1,2}e?", group[1]) and qwords & (SYNONYMS["husa"] | SYNONYMS["folie"]) and group[0] in words:
        rest = words[words.index(group[0]) + 1:]
        for i, w in enumerate(rest):
            if w == group[1] and not is_variant_word(rest[i + 1] if i + 1 < len(rest) else ""):
                return True
            if not (re.fullmatch(r"\d{1,2}e?", w) or w in VARIANT_WORDS or w == group[0]):
                break
    # sizes: "pampers 4" finds "Pampers Active Baby marimea 4", "Pampers Pants nr. 4"
    if len(group) == 2 and re.fullmatch(r"\d{1,2}", group[1]) and (group[0] in SIZE_WORDS or any(w.startswith(group[0]) for w in words)) and any(
            a in SIZE_WORDS and b == group[1] or b == "nr" + group[1] for a, b in zip([""] + words, words)):
        return True
    # "HyperX Cloud 3" = "Cloud III"
    if len(group) == 2 and (group[1] in ROMAN_DIGITS or group[1] in ROMAN_DIGITS.values()) and not has_digit(group[0]):
        other = ROMAN_DIGITS.get(group[1]) or next(d for d, r in ROMAN_DIGITS.items() if r == group[1])
        if any(words[i:i + 2] == [group[0], other] and not is_variant_word(words[i + 2] if i + 2 < len(words) else "") for i in range(len(words))):
            return True
    if group[0] == "series" and len(group) == 2 and "watch" in qwords:  # "Apple Watch 10", "Apple Watch 10 Series"
        return _group_in_title(words, ["watch", group[1]], qwords)
    # "AirPods Pro 2" and "AirPods 2 Pro" are the same product
    if len(group) >= 2 and ((group[-1] in VARIANT_WORDS and group[-2].isdigit())
                            or (group[-2] in VARIANT_WORDS and group[-1].isdigit())):
        return _group_in_title(words, group[:-2] + [group[-1], group[-2]], qwords)
    return False


def _group_in_title(words: list[str], group: list[str], qwords: set[str]) -> bool:
    """The group must appear as whole words, side by side ("buds 5" or "buds5")."""
    target = "".join(group)
    with_number = has_digit(target)
    if len(group) == 1 and target in COLOR_OF and not ("wd" in qwords and target in {"red", "blue", "black", "green", "purple", "gold"}):  # "WD Red" is a line of disks
        # "negru" also finds "Black"; a title with no color stays (we do not know the color),
        # one with another color ("White") is rejected
        if any(w in COLOR_OF[target] for w in words):
            return True
        return not any(w in COLOR_OF for w in words)
    size = re.fullmatch(r"(\d{2,3})x(\d{2,3})", target)
    if size:  # "saltea 160x200" = "160x200x20 cm" = "200x160"
        both = (target, f"{size[2]}x{size[1]}")
        return any(re.sub(r"cm$", "", w).startswith(b) and not w[len(b):len(b) + 1].isdigit() for w in words for b in both)
    inch = re.fullmatch(r"(\d+)inch", target)
    if inch:  # 55" = 55 inch = 139 cm
        if inch.group(1) in {"11", "13", "14", "15", "16"} and any(re.fullmatch(r"\d\d(?:p\d)?inch", w) for w in words):
            return any(re.fullmatch(inch.group(1) + r"(?:p\d)?inch", w) for w in words)  # "MacBook Pro 16", ... 14 nuclee"
        cm = round(int(inch.group(1)) * 2.54)
        sizes = {f"{c}cm" for c in range(cm - 2, cm + 2)}
        sizes |= {f"{inch.group(1)}p{d}inch" for d in range(1, 10)} if inch.group(1) in {"13", "14", "15", "16"} else set()
        sizes |= {"24": {"23p8inch"}, "27": {"26p5inch"}, "32": {"31p5inch"}}.get(inch.group(1), set())  # how makers write them
        size = inch.group(1)
        code = re.compile(rf"[a-z]{{0,5}}{size}(?:[a-z]{{1,4}}\d\w*)?|[a-z]{{1,5}}{size}[a-z]{{1,2}}|{size}[qu]|[a-z]{{2}}{size}[a-z]{{3,7}}")  # "OLED55B6ELC", "55B65LA", "55", "M32U"
        for k, w in enumerate(words):
            if w == size and words[k + 1:k + 2] == ["cm"] and f"{w}cm" not in sizes:
                continue  # "55 cm" is a 22 inch TV
            if w == target or w in sizes or code.fullmatch(w) or (w.isdigit() and f"{w}cm" in sizes and k + 1 < len(words)
                                              and words[k + 1] == "cm"):
                return True
        return False
    if re.fullmatch(r"\d{4}", target) and any(w in {target + "mhz", target + "mt"} for w in words):
        return True
    if len(group) == 1 and re.fullmatch(r"(?:1000)?xm\d", target) and any(re.fullmatch(r"(?:w[hf])?1000" + target[-3:], w) for w in words):
        return True  # "sony xm5" finds "WH-1000XM5"
    if re.fullmatch(r"\d{3,4}w", target) and any(re.fullmatch(r"[a-z]+" + target, w) for w in words):
        return True  # "Sursa MSI MAG A850W"
    if "placa" in qwords and MOTHERBOARD_QUERY.fullmatch(target) and any(re.fullmatch(target + "[mit]?", w) for w in words):
        return True  # "B650M" is the B650 chipset on a smaller board
    if len(group) == 1 and target in SYNONYMS:
        if any(w in SYNONYMS[target] for w in words):
            return True
    if target.isdigit():  # "256" also finds "256GB", but not "2560"
        if any(re.fullmatch(target + UNIT_RE + "?", w) and not (len(target) == 4 and w[-1] == "g") for w in words):  # "Ryzen 5 5600G"
            return True
    if re.search(r"\d{4}$", target) and target + "g" in {a + b for a, b in zip(words, words[1:])} | set(words) and target not in {a + b for a, b in zip(words, words[1:])} | set(words):
        return False
    # "R50V" is not an R50 with a unit: after a model code only a capacity can be attached
    unit = r"(gb|tb|mb|inch)" if len(group) == 1 and not target.isdigit() else UNIT_RE
    for i in range(len(words)):
        acc = ""
        for j in range(i, len(words)):
            acc += words[j]
            if acc == target or (with_number and target[-1].isdigit() and re.fullmatch(re.escape(target) + unit, acc)
                                 and not (len(group) > 1 and acc.endswith("mp"))):  # "GoPro Lit Hero, 12 MP" is not a Hero 12
                nxt = words[j + 1] if j + 1 < len(words) else None
                if nxt in {"mp", "megapixeli"} and len(group) > 1:
                    break
                if nxt == "m" and words[j + 2:j + 3] == ["2"]:
                    return True  # "990 PRO M.2": the slot, not a variant
                if nxt == "active" and "jabra" in qwords and target.endswith("8"):
                    return True  # the Elite 8 exists only as "Elite 8 Active"
                if with_number and nxt and nxt not in qwords and is_variant_word(nxt):
                    break  # it is another model (e.g. we search "buds 5", the title is "buds 5 pro")
                return True
            if not target.startswith(acc):
                break
    if len(group) == 1 and 2 <= len(target) <= 3 and target.isalpha():  # "oral b io" finds "Oral-B iO9"
        return any(re.fullmatch(target + r"\d{1,2}", w) for w in words)
    # a word without digits may be the start of a longer word ("enco" in "encobuds")
    if not with_number and len(target) >= 4:
        return any(w.startswith(target) and w[len(target):] not in {"ic", "ica", "ice", "ici"} and not _OTHER_WORD.match(w) for w in words)  # a "mop telescopic" is not a telescope
    return False


# they begin like a searched word but mean something else: "aspirator auto" is not one with "autonomie 40 min"
_OTHER_WORD = re.compile(r"auto(?!vehicul|turism|mobil|utilit|moto)\w|aparato|barbier|flexib|fierb|switch(?:er|easy)|kindle[ry]|damas|damar|motorola|mousepad|portoc|cortad|corte\b|casant|masaj|ramas|carteriz|lampas|patrat|patina|cadour|ceasca|panouri?st")

TRAILING_ACCESSORY = {"obal", "pouzdro", "kryt", "hulle", "huelle", "schutzhulle", "funda", "custodia", "sklo",
                      "case", "cover", "husa", "carcasa", "folie", "bumper", "skin", "protector", "sticker",
                      "huse", "folii", "tempered", "acopera", "acoperire", "etui", "toc", "breloc", "keychain",
                      "charm", "sleeve", "pouch", "cage", "tok", "vedotok", "taska", "hordtaska", "holder", "nakladki", "accessories", "folio", "sleepcover"}  # (the last ones: Hungarian)
CHARGING_WORDS = {"charging", "in", "incarcare", "magsafe", "wireless", "usb", "c", "lightning", "cu", "plus", "si", "bonus",
                  "with", "including", "include", "z", "s", "easy",
                  "aluminum", "aluminium", "titanium", "steel", "stainless"}  # "Silver aluminum case": the watch itself
GIFT_WORDS = {"cadou", "gratuit", "gratuita", "inclus", "inclusa", "bonus", "gift"}


# ads for a spare part or an empty box: "Placa de baza iphone 13", "Cutie de iphone 13" (only at the start:
# "iPhone 13, cutie, accesorii" is the phone itself)
LEAD_WORDS = {"vand", "vind", "vanzare", "de", "se", "vinde", "doar", "numai", "original", "originala", "noua", "nou",
              "lot", "schimb", "ofer", "apple", "samsung"}
PART_WORDS = {"cutie", "cutia", "cutii", "ambalaj", "flex", "eeprom", "solutie", "detergent", "condensator", "condensatori", "pinion", "topcase", "joycon", "receiver", "tigaie", "tigai", "oala", "cratita", "maner", "extensie", "suporturi", "suporti", "mufa", "conector", "buzzer", "sonerie", "ventilator",
              "montaj", "montez", "montam", "instalare", "igienizare", "mentenanta", "inchiriez", "inchiriem", "inchiriere",
              "touchscreen", "service", "reparatie", "reparatii", "reparam", "schimbare",
              "asamblare", "asamblez", "garaj", "adeziv", "spate", "decodare", "deblocare", "cos", "laveta", "lavete", "sac", "saci"}
LEADING_PARTS = {"radiera", "tubulare", "prezoane", "piulite", "furtun", "modul", "garnitura", "cablaj", "electrovalva", "rezistenta", "presostat", "curea", "rulment", "hublou",
                 "amortizor", "amortizoare", "balama", "balamale", "termostat", "compresor", "ventilator", "bureti", "sertar", "lama", "lant", "simering", "colivie", "piesa", "piston", "atasament",
                 "atasamente", "taste", "discuri", "alphacool", "waterblock", "panzerglass", "zasilacz", "ladowarka", "doza", "carburator", "demaror", "segmenti", "bujie", "ambielaj", "rotor", "stator",
                 "semering", "usa", "ghidaj", "intinzator", "corzi", "coarda", "butuc", "capete", "pungi", "rola", "role", "umbrela", "tambur", "sina", "lame", "cutite", "bobina", "electromotor", "mecanism", "cutit", "spuma", "lance", "covor", "covoras", "sine", "incalzire", "controler", "banc", "cheder", "pedala", "talpa", "varf", "varfuri", "element", "coroana", "cabluri", "aparatori", "intrerupator", "genunchiere", "cotiere", "letcon", "burghiu", "burghie", "mandrina", "carbuni", "perii", "carota", "ambreiaj", "viziera", "damil", "adaptoare", "adaptoarele"}
PART_PHRASES = (("s", "pen"), ("corp", "dyson"), ("corp", "aspirator"), ("pompa", "amorsare"), ("disc", "cutit"), ("disc", "motocoasa"), ("fir", "motocoasa"), ("masca", "motocoasa"), ("conector", "incarcare"), ("placa", "de", "baza"), ("placa", "baza"), ("logic", "board"), ("camera", "spate"), ("camera", "fata"),
                ("placa", "electronica"), ("placa", "frigider"), ("placa", "tv"), ("placa", "televizor"), ("placa", "masina"),
                ("modul", "display"), ("modul", "camera"), ("modul", "incarcare"), ("banda", "flex"), ("rama", "display"),
                ("disc", "drive"), ("disc", "frana"), ("unitate", "optica"), ("sursa", "alimentare"), ("sursa", "de", "alimentare"),
                *((part, thing) for part in ("roata", "roti", "motor", "controler", "controller", "furca", "ghidon", "cadru", "far", "lant", "sa")
                  for thing in ("bicicleta", "trotineta", "scuter", "hoverboard")),
                ("selfie", "stick"), ("joy", "con"), ("unitate", "disc"), ("unitate", "de", "disc"), ("unitate", "blu"), ("disc", "drive"), ("statie", "de", "incarcare"), ("statie", "incarcare"), ("unitate", "externa"), ("sistem", "prindere"), ("pompa", "recirculare"), ("pompa", "apa"), ("pompa", "evacuare"), ("perie", "laterala"), ("perie", "principala"),
                ("unitate", "interna"), ("unitate", "externa"), ("unitate", "exterioara"),
                ("camera", "principala"), ("buton", "home"), ("face", "id"), ("schimb", "ecran"), ("schimb", "display"))


MOTHERBOARD_QUERY = re.compile(r"\b[abhxz]\d{3}[a-z]?\b")  # "msi b650 tomahawk", "asus z790"
STAND_RE = re.compile(r"\b(?:horizontal|vertical|charging|cooling) stand\b")
# makers of cases and screen protectors: "Spigen Thin Fit - Macbook Air 15" never says "case"
ACCESSORY_BRANDS = {"spigen", "techsuit", "nillkin", "ringke", "uag", "otterbox", "3mk", "smallrig", "quickfit", "supcase",
                    "lemontti", "mofi", "eiger", "dbrand", "esr"}
ACCESSORY_NOUNS = {"curea", "husa", "huse", "folie", "folii", "carcasa", "cage", "suport", "stand", "bratara", "cablu",
                   "incarcator", "adaptor"}


def is_part(words: list[str], qwords: set[str]) -> bool:
    if {"dock", "docking"} & set(words) and not {"dock", "docking"} & qwords:
        at = next(i for i, w in enumerate(words) if w in ("dock", "docking"))
        if words[at - 1] not in WITH_WORDS and at < next((i for i, w in enumerate(words) if w in qwords), 0):  # "iVANKY Gaming Dock ROG Ally"
            return True
    if "saltea" in qwords and not {"pat", "topper"} & qwords and {"pat", "topper", "protectie", "cearceaf", "somiera"} & set(words[:2]):
        return True
    if words[:2] == ["sistem", "electronic"] or re.search(r"\b(?:soft|carrying|hard|travel) case\b", " ".join(words)) and not {"case", "husa", "geanta"} & qwords and "cu" not in words:
        return True  # "Sistem electronic trotineta Ninebot", "Tableta grafica Wacom Soft Case Medium"
    if words[:2] == ["screen", "guard"] or words[:4] == ["b", "and", "w", "typ"]:  # B&W cases: "B-AND-W Typ 1000 GoPro Hero 12"
        return True
    if words[:1] and words[0] in {"ssd", "hdd"} and {"steam", "ps4", "ps5", "xbox"} & qwords and not {"ssd", "hdd"} & qwords:
        return True
    if {"synology", "qnap"} & qwords and {"memorie", "ram", "hdd", "sertar", "caddy", "tray"} & set(words[:2]):
        return True
    if re.search(r"\bplaca (?:cu )?(?:conector|mufa|incarcare)\b", " ".join(words)) and not {"placa", "conector"} & qwords:
        return True
    if words[:1] and words[0] in BOILER_PARTS - qwords and {"centrala", "boiler"} & qwords:  # "Pompa Wilo centrala termica Ariston"
        return True
    if words[:1] == ["placa"] and any(MOTHERBOARD_QUERY.fullmatch(w) for w in qwords):
        return False
    i = 0
    while i < len(words) and words[i] in LEAD_WORDS and tuple(words[i:i + 2]) not in PART_PHRASES:
        i += 1
    if i >= len(words):
        return False
    if words[i] in {"tuns", "tund", "cosit", "cosesc"} and "masina" in qwords and qwords & {"iarba", "gazon"}:
        return True  # "Tuns gazon cu masina electrica": a service
    if words[i] in PART_WORDS and words[i] not in qwords and not (words[i] == "flex" and "polizor" in words):
        return True
    psu = "sursa" if re.search(r"\b(?:rm|hx|sf|cx|ax|tx)\d{3,4}[a-z]?\b|\b\d{3,4}w\b", " ".join(qwords)) else None
    return any(tuple(words[i:i + len(p)]) == p and p[0] != psu and not set(p) - {"de"} <= qwords and (p[0] not in qwords or p[0] in {"statie", "disc"}) for p in PART_PHRASES)


COMPONENT_QUERY = re.compile(r"\b(rtx|gtx|radeon|geforce|ryzen|threadripper|rx \d{4}|i[3579] \d{4,5}\w*|core ultra|"
                             r"ssd|nvme|ddr[45]|9[789]0 (?:pro|evo)|8[67]0 (?:evo|qvo))\b")
KEEPSAKES = {"martisor", "brosa", "pin", "insigna", "figurina", "breloc", "tricou", "cana", "sticker", "abtibild", "poster", "tablou", "felicitare", "puzzle", "cercei", "pandantiv"}
FOR_A_PHONE = {"lampa", "minitrepied", "trepied", "casca", "microfon", "stabilizator", "gimbal", "lentila", "ventilator", "imprimanta", "priza", "cabina", "agenda"}
IN_AQUARIUM = {"pietre", "piatra", "pietris", "planta", "plante", "pesti", "peste", "lampa", "lampi", "pompa", "filtru", "decor", "decoratiune", "nisip", "hrana",
               "incalzitor", "termometru", "sifon", "fundal", "alge", "melci", "creveti", "sol", "substrat", "curatare"}
CARRIED_IN = {"husa", "huse", "geanta", "genti", "rucsac", "servieta", "sleeve", "mapa", "suport"}
# "casca bicicleta": what starts with one of these is something else, that comes with it or goes near it
OTHER_FIRST = {"casca": {"bicicleta", "trotineta", "cagula", "viziera", "ochelari", "lampa", "far", "geanta", "interior", "role"},
               "scaun": {"covor", "husa", "perna", "roti", "roata", "piston", "masa", "birou"},
               "saltea": {"pat", "topper", "husa", "protectie", "cearsaf", "somiera"}}
# what is only for the thing searched, when it is named before it: "Cap trimmer STIHL AutoCut pentru motocoasa"
_BLADES = {"disc", "discuri", "cap", "fir", "angrenaj", "ham", "cutit", "lama", "lant", "tambur", "carburator", "bujie", "reductor", "ghidaj", "sina", "masca", "bobina", "stut", "aparatoare", "ulei", "mosor"}
BEFORE_IT = {**{w: _BLADES for w in ("motocoasa", "trimmer", "drujba", "motofierastrau", "polizor", "coasa")},
             **{w: {"rezerva", "rezerve", "batoane", "baton", "bagheta", "baghete", "duza", "vopsea", "varf", "varfuri", "suport"} for w in ("pistol", "letcon")},
             "biberon": {"perie", "tetina", "tetine", "incalzitor", "sterilizator", "suport", "capac", "maner", "manere"},
             "patut": {"saltea", "lenjerie", "protectie", "aparatori", "carusel", "cearsaf", "bumper", "baldachin", "set", "salteluta"},
             "scaun": {"baza", "covor", "husa", "protectie", "perna"},
             "gratar": {"aprinzator", "perie", "carbuni", "ustensile", "grila", "tava", "brichete", "cleste", "rotisor"},
             "piscina": {"scara", "pompa", "filtru", "clor", "prelata", "folie", "covor", "acoperitoare", "robot", "aspirator", "skimmer"},
             "cort": {"cuie", "covor", "bete", "arcuri", "pavilion", "folie"},
             "acvariu": {"filtru", "pompa", "nisip", "plante"},
             "imprimanta": {"cartus", "toner", "cerneala", "hartie", "tambur", "unitate"},
             "aspirator": {"sac", "saci", "filtru", "furtun", "perie", "mop", "mopuri"},
             "birou": {"lampa", "lampi", "veioza", "ventilator", "brat", "scaun", "scaune", "suport", "organizator", "covoras", "mapa", "mousepad", "calendar", "pad", "corp", "ceas"},
             "masa": {"fata", "lampa", "veioza", "ventilator", "fileu", "paleta", "palete", "mingi", "minge", "joc", "oglinda", "prosop", "naproane", "ceas", "robot"},
             "cabina": {"geam", "geamuri", "sifon", "garnitura", "garnituri", "usa", "usi", "role", "rola", "maner"},
             "pat": {"saltea", "lenjerie", "lenjerii", "cearsafuri", "paturi", "pilota", "cearsaf", "noptiera", "noptiere", "cuvertura", "protectie", "somiera", "patura", "sertar", "perna", "perne", "masa"},
             "canapea": {"husa", "perna", "perne", "cuvertura", "patura", "masuta"},
             "chiuveta": {"baterie", "robinet", "sifon", "dop", "sita", "masca", "suport"},
             "cada": {"paravan", "robinet", "baterie", "sifon", "covoras", "covor", "perna", "suport", "dop", "coloana"},
             "wc": {"robinet", "flotor", "racord", "capac", "perie", "rezervor", "odorizant", "suport", "hartie", "covoras"},
             "dulap": {"maner", "manere", "balama", "balamale", "organizator", "cutie", "lampa", "lampi", "banda"},
             "usa": {"maner", "manere", "yala", "broasca", "balama", "balamale", "opritor", "suport", "perdea"},
             "bicicleta": {"pompa", "casca", "suport", "anvelopa", "camera", "lant", "sa", "pedale", "pedala", "antifurt", "far", "scaun", "sonerie", "cos", "roata", "roti", "remorca"}}
MEASURED_IN_CM = {"tigaie", "tigai", "oala", "cratita", "tava", "cutit", "wok", "capac", "forma", "ventilator", "lampa", "plafoniera", "ghiveci"}
MAY_COME_WITH = {"dispozitiv", "aparat", "sistem", "set", "pachet", "kit", "combo", "modul", "vand", "vind", "ofer", "produs", "lot", "ansamblu", "articol"}
BOILER_PARTS = {"placa", "pompa", "vas", "vana", "schimbator", "senzor", "ventilator", "rezistenta", "anod", "termostat", "arzator", "presostat", "robinet"}
COMPONENT_LEAD = {"ssd", "memorie", "memorii", "ram", "placa", "procesor", "solid", "cooler", "kit"}
COMPUTER_WORDS = {"laptop", "laptopuri", "notebook", "ultrabook", "desktop", "pc", "sistem", "calculator", "workstation",
                  "tower", "unitate", "leptop", "aio", "minipc", "setup"}

COMPUTER_LINES = {"macbook", "imac", "vivobook", "zenbook", "ideapad", "thinkpad", "thinkcentre", "thinkbook", "elitebook", "probook", "latitude", "inspiron", "optiplex", "surface", "nuc", "yoga", "chromebook"}

_SNACK = {"bar", "bars", "baton", "batoane", "gustari", "napolitane", "biscuiti", "cookie", "cookies", "chips", "chipsuri", "prajitura", "inghetata", "cream", "coffee", "cafea", "budinca", "pudding", "clatite", "pancake",
          "cookbook", "recipes", "retete", "book", "iaurt", "branza", "lapte", "paine", "sampon", "masca", "balsam", "hrana", "recompensa", "recompense", "cereale", "granola", "musli", "crema", "ser", "sample", "mostra", "acadea", "caine", "caini", "pisica", "pisici", "dog", "feeder", "pastura", "nada", "conserva"}
_JEWEL = {"inel", "inele", "cercei", "colier", "bratara", "bratari", "lant", "lantisor", "pandantiv", "verigheta", "verighete"}


def is_whole_computer(title: str, query: str) -> bool:
    """"rtx 4060" is looked up as a graphics card: laptops and PCs that contain one are something else."""
    nq = norm(query)
    if not COMPONENT_QUERY.search(nq) or set(nq.split()) & COMPUTER_WORDS:
        return False
    nt = norm(title)
    words = nt.split()
    if any(w in COMPONENT_LEAD for w in [w for w in words if w not in LEAD_WORDS][:2]):
        return False  # "Memorie laptop Corsair DDR5"
    computer = next((i for i, w in enumerate(words) if w in COMPUTER_WORDS or w in COMPUTER_LINES and i < 5), None)
    if computer is None and {"ram", "ssd"} <= set(words) and not {"ram", "ssd"} & set(nq.split()):
        return True  # "ASUS G16 i9 14900HX + RTX 5070, 32GB RAM, 1TB SSD" is a laptop, even if it does not say so
    if computer is None or re.search(r"\b(pentru|din|for) (pc|laptop|desktop|calculator)\b", nt):
        return False
    # "Laptop ... RTX 4060" is a laptop, "RTX 4060 testata pe PC" is the card
    part = next((i for i, w in enumerate(words) if w in nq.split() and w not in BRANDS), len(words))
    return computer < part or {"ram", "ssd"} <= set(words)


def is_console_game(words: list[str], qn: list[str]) -> bool:
    """"Street Fighter 6 Nintendo Switch 2" when only the console is searched: a game (or a bundle toy) for it."""
    if not {"nintendo", "switch", "ps4", "ps5", "xbox"} & set(qn) or not all(w in CONSOLE_WORDS or w.isdigit() for w in qn):
        return False
    first = next((i for i, w in enumerate(words) if w in CONSOLE_WORDS - {"one", "pro", "x", "s", "lite", "digital", "slim"}), 0)
    before = words[:first]
    if words[:1] == ["nintendo"] and re.search(r"\bswitch 2? ?edition\b", " ".join(words)) and len(words) >= 6 and not CONSOLE_LEAD & set(words):
        return True  # "NINTENDO Xenoblade Chronicles 2 Nintendo Switch 2 Edition"
    return not CONSOLE_LEAD & set(before) and len([w for w in before if w not in LEAD_WORDS and w not in COLOR_OF]) >= 2


# things sold together in one ad: "mobila, frigider, televizor, cuptor cu microunde"
HOUSEHOLD = {"mobila", "frigider", "televizor", "tv", "cuptor", "aragaz", "plita", "hota", "aspirator", "canapea", "dulap", "pat", "masa",
             "laptop", "telefon", "tableta", "consola", "monitor", "imprimanta", "espressor", "blender", "mixer", "airfryer", "friteuza",
             "uscator", "congelator", "saltea", "covor", "bicicleta", "trotineta", "chiuveta"}
APPLIANCES = {"airfryer", "friteuza", "aspirator", "masina", "aragaz", "blender", "mixer"}


def lists_models(title: str, query: str) -> bool:
    """"MacBook Air M1 / M2 / M3 / M4", "iPhone 11 12 13 14": one price for several models, and not necessarily for the searched one."""
    if searched_accessory(query):
        return False
    words = norm(title).split()
    if "schimb" in words:
        words = words[:words.index("schimb")]
    # "Cuptor cu microunde Samsung LG Beko Candy Whirlpool": one price for every brand
    makers = BRANDS | OTHER_BRANDS | {"beko", "arctic", "candy", "whirlpool", "heinner", "indesit", "gorenje", "zanussi", "hotpoint", "siemens", "miele"}
    own = next((i for i, w in enumerate(words) if w in {"compatibil", "compatibila", "pentru", "cu"} and i > 4), len(words))
    if makers & set(norm(query).split()) and len(makers & set(words[:own])) >= 4:
        return True
    for line in PRODUCT_LINES & set(norm(query).split()):  # "iPhone12 Pro Max iPhone 14 15"
        named = set(re.findall(rf"\b{line} ?(\d{{1,2}})\b", " ".join(words)))
        if len(named) >= 2 and not SYNONYMS["husa"] & set(words):
            return True
    # "Card MicroSD 32gb 64gb 128gb 256gb": the price is for the smallest one
    if {"microsd", "card", "stick", "hdd", "ssd"} & set(norm(query).split()) and re.search(r"\d ?[gt]b\b", norm(query)):
        sizes = {(n, u[0]) for n, u in re.findall(r"\b(\d{1,4}) ?(gb|tb|tera)\b", " ".join(words))}
        bare = re.search(r"(?:\b\d{2,3} ){2,}\d{2,3} ?gb\b", " ".join(words))  # "32 128 256 GB"
        if len(sizes) >= 3 or bare:
            return True
    for tok in norm(query).split():
        m = re.fullmatch(r"([a-z]{1,2})(\d{1,2})", tok)
        if m and tok in words and len({w for w in words if re.fullmatch(m[1] + r"\d{1,2}", w)}) >= 3:
            return True
        if re.fullmatch(r"\d{1,2}", tok) and tok in words:
            i = j = words.index(tok)
            while i and (re.fullmatch(r"\d{1,2}", words[i - 1]) or words[i - 1] in VARIANT_WORDS):
                i -= 1
            while j + 1 < len(words) and (re.fullmatch(r"\d{1,2}", words[j + 1]) or words[j + 1] in VARIANT_WORDS):
                j += 1
            near = {int(w) for w in words[i:j + 1] if w.isdigit() and 0 < abs(int(w) - int(tok)) <= 6}
            if len(near) >= 2:
                return True
    return False


GAMES = {"gta", "fifa", "fc", "cod", "duty", "nba", "minecraft", "spider", "zelda", "mario", "forza", "uncharted", "hogwarts", "elden", "cyberpunk",
         "witcher", "assassin", "assassins", "redemption", "tekken", "mortal", "f1", "pes", "nfs", "battlefield", "pokemon", "ufc", "wwe", "tomb", "resident"}
CONSOLE_SIGNS = {"slim", "controller", "controllere", "maneta", "manete", "consola", "hdd", "ssd", "modat", "modata", "500gb", "1tb", "825gb"}


def is_other_product_with(title: str, query: str) -> bool:
    """"Laptop Xiaomi Redmi Book + Mouse Logitech MX Master 3S" is a laptop that comes with the searched mouse."""
    if "pencil" in norm(query).split() and "ipad" not in norm(query).split():  # "iPad mini 7 128GB + Apple Pencil Pro"
        said = norm(title).split()
        if "ipad" in said and "pencil" in said and said.index("ipad") < said.index("pencil") and "pentru" not in said[:said.index("ipad")]:
            return True
    words, qwords = [w for w in norm(title).split() if w not in {"vand", "vind"}], set(norm(query).split())
    if "cu" in words and re.search(r"\d+ ?mm\b|\b\d{2} \d{2,3}\b", norm(query)):  # "Canon EOS R50 + Canon RF 50mm": a camera with the lens
        before = set(words[:words.index("cu")])
        if any(re.fullmatch(r"d\d{2,4}|z\d{1,2}|xt\d", w) for w in before) and "nikon" in before and "nikon" not in qwords and "obiectiv" not in before:
            return True  # "Nikon D610 + obiectiv Tamron 28-75mm"
        if before & {"eos", "aparat", "lumix", "alpha"} and "obiectiv" not in before and not qwords & {"eos", "aparat", "lumix", "alpha"}:
            return True
    if qwords & GAMES and not qwords & CONSOLE_SIGNS and CONSOLE_SIGNS & set(words) and not {"joc", "jocul"} & set(words[:3]):
        return True  # "Sony PS4 Slim, HDD 1TB, 2 manete si GTA V" when the game is searched
    # "Ceas digital cu boxa Bluetooth", "Caciula cu casti bluetooth": something else, which also plays music
    sound = next((s for s in ({"boxa", "boxe", "speaker"}, {"casti", "casca", "headphones"}) if s & qwords), None)
    if sound and "cu" in words[1:] and sound & set(words[words.index("cu"):]) and not (sound | qwords | BRANDS) & set(words[:words.index("cu")]):
        return True
    own = searched_accessory(query)
    if own and "cu" in words and own & set(words) and not own & set(words[:words.index("cu")]) and words[0] not in own:
        return True  # "iPhone 15 128GB + husa" when a case is searched
    household = HOUSEHOLD & set(words) - ({"plita", "cuptor"} if "aragaz" in words else set())  # a cooker has its own hob and oven
    if len({min(SYNONYMS.get(w, {w})) for w in household}) >= 3 and len(HOUSEHOLD & qwords) <= 1 and "robot" not in qwords:
        return True
    if words[:1] and words[0] in APPLIANCES and words[0] not in qwords and "cu" in words[1:]:
        at = words.index("cu")  # "Airfryer Star-Light + Cuptor microunde", "Masina de spalat cu uscator"
        if not SYNONYMS.get(words[0], set()) & qwords and not HOUSEHOLD & qwords & set(words[:at]) and HOUSEHOLD & qwords & set(words[at:]):
            return True
    if words[:1] and words[0] in {"monitor", "televizor", "laptop", "tableta", "telefon"} and words[0] not in qwords and (
            qwords & {"ps4", "ps5", "xbox", "nintendo"} or {"steam", "deck"} <= qwords):
        return True  # "Monitor portabil OLED Raspberry Pi, Steam Deck"
    if not words or words[0] not in {"laptop", "telefon", "televizor", "tableta", "consola", "monitor", "pc"} or "cu" not in words:
        return False
    if qwords & SYNONYMS.get(words[0], {words[0]}):
        return False
    before = set(words[:words.index("cu")])
    return bool(before & BRANDS) and not before & qwords


def nxt_word(words: list[str], i: int) -> str:
    return words[i + 1] if i + 1 < len(words) else ""


def nxt_is(words: list[str], i: int, *options: str) -> bool:
    return i + 1 < len(words) and words[i + 1] in options


# words that only look like an accessory: an epilator "Skin i-expert", a machine "Cover Stitch", a "Bratara fitness", a "Kit Raspberry Pi"
NOT_ACCESSORY = re.compile(r"\bskin (?=pro\b|i ?expert|expert)|\bcover (?=stitch)|(?<=\w )carcasa (?=inox|fonta|otel)|\bbratara (?=fitness|smart|inteligenta)|\bkit (?=raspberry|arduino)"
                           r"|\bacoper(?:ire|a) (?=\d|crom|pana|suprafat|suprafet|camer|incaper)")


_NAMED_LAST = re.compile(r"(?<=\w )(?:rucsac|ghiozdan|geanta|borseta|troler|suport (?:vertical|de incarcare|incarcare|perete|de perete|auto|birou)|statie (?:de )?incarcare"
                         r"|sticla (?:de )?protectie|sticla securizata|telecomanda pentru|protectie (?:ecran|obiectiv|lentila)|set (?:de )?(?:grip|butoane)|user guide|user manual"
                         r"|guide (?:for|to)|manual (?:the|for|de utilizare)|(?:active |head |wrist )?straps?|fit kit|facial interface|thumb grips?|charg(?:e|ing) cable|gun(?:s|s? kit| grips?)|modul pentru|backschale|(?:gradient |nd |uv |cpl )?filters|(?:gradient|nd|uv|cpl) filter"
                         r"|set (?:de )?filtre|filtre nd|(?<!dodge )chargers?|(?:baking|grill|drip) tray|pack for|accesoriu(?: pentru)?|set pentru)\b")
_LAPTOP_PART = re.compile(r"^(?:set )?(?:tastatura|cooler|baterie|acumulator|display|ecran|balama|balamale|incarcator|alimentator|carcasa|ventilator|mufa|touchpad|rama|capac|palmrest|placa de baza|placa baza"
                          r"|radiator|cablu|panglica|difuzoare|boxe|webcam|taste|tasta) (?:\w+ )?(?:laptop|notebook)\b")
# "Tava picurare espressor Delonghi Magnifica", "Placi Waffe Tefal Optigrill"
_MACHINE_PART = re.compile(r"^(?:set )?(?:cheie|volanta|bobine|bobina|ulei|surub|ace|ac|piciorus|suveica|masina de ascutit|plug|rarita|reductor|remorca|remorcuta|ustensile|cuplaj|cutite|manson|scoica|grilaj|tava|robinet|duza|rezervor|recipient|carafa|filtru|filtre|garnitura|placi|placa|sita|rasnita|pompa|perie|perii|mop|mopuri|saci|sac|roata|maner|furtun|buton|motor|rezistenta|cap|carucior|lant|lama|lame|bujie|carburator|ham|disc|discuri|tambur) "
                           r"(?:\w+ ){0,2}(?:espressor|expresor|espresor|aspirator|friteuza|cuptor|plita|hota|frigider|uscator|robot|mixer|blender|imprimanta|drona|optigrill|airfryer|sudura|motocoasa|motocoase|motosapa|motocultor|motopompa|drujba|motofierastrau|bormasina|polizor|generator|compresor|masina (?:de )?cusut)\b|^(?:rezerva|cap) mop\b")
# "Cric bicicleta copii", "Decoratiuni de acvariu", "Borne acumulator auto", "Plansa de pus sub litiera pisicii"
_GOES_WITH = re.compile(r"^(?:set |mini |mnc )?(?:(?=\w+)(cric|sonerie|aparatoare|aparatori|cosulet|claxon|portbagaj|antifurt|pompa|lant|lanturi|camera|anvelopa|roti|pedale|ghidolina|sa|scaunel)\b(?: \w+){0,4}? (bicicleta|biciclete)"
                        r"|(decoratiuni|decoratiune|decor|decorativ|conditionare|conditioner|filtru|pompa|termostat|incalzitor|piatra|pietris|nisip|planta|plante|lampa|fundal|sera)\b(?: \w+){0,4}? (acvariu|acvarii)"
                        r"|(borne|borna|tester|clema|cleme|redresor|incarcator|cablu|robot)\b(?: \w+){0,4}? (acumulator|baterie|baterii) auto"
                        r"|(plansa|covoras|lopatica|saci|filtru|nisip|asternut)\b(?: \w+){0,4}? (litiera)"
                        r"|(bratara|curea|cutie|geam|mecanism|coroana|cadran|stativ)\b(?: \w+){0,2}? (ceas|ceasuri)"
                        r"|(lustra|lampa|perna|ceas|bobine|membrane|doze|corzi|suport|stativ|pana|pene|capodastru|curea|tricou|tablou)\b(?: \w+){0,5}? (chitara|chitare)"
                        r"|(ceas|suport|organizator|ventilator|calendar|scaun|scaune|decoratiune|lupa)\b(?: \w+){0,8}? (birou)"
                        r"|(evaporator|radiator|compresor|termostat|garnitura|sertar|raft|rafturi|usa|magnet|magneti|bec|odorizant)\b(?: \w+){0,4}? (frigider|frigidere)"
                        r"|(freze|freza|directie|remorcuta|remorca|cutit|cutite|roti|plug|prasitoare|coarne|transmisie|curea)\b(?: \w+){0,2}? (motosapa|motocultor)"
                        r"|(manseta|mansete|adaptor|alimentator)\b(?: \w+){0,2}? (tensiometru|tensiometre)"
                        r"|(intrerupator|comutator)\b(?: \w+){0,9}? (scara)"
                        r"|(mansoane|banda|scara|plasa|arcuri|arc|husa|copertina|stalpi|protectie)\b(?: \w+){0,4}? (trambulina)"
                        r"|(organizator|husa|huse|protectie|suport|tava|oglinda)\b(?: \w+){0,8}? (scaun|bancheta))\b")
_SPARE = re.compile(r"^((?:\w+ ){1,4})de rezerva\b")  # "Mop de colt de rezerva original Roborock"
_HEAD_OF = re.compile(r"\b(?:cap|disc|tambur|lant|ham) (?:de |pentru )?(motocoasa|trimmer|drujba|polizor|bormasina)\b")
_SAMSUNG_EXTRA = re.compile(r"\b(?:ET|EF|EP|GP|EJ|EE|EB|EI)-[A-Z0-9]{5,}")  # the codes of Samsung's straps, cases, chargers and pens
_HOLDS = re.compile(r"\b(suport|stativ|trepied|prindere|husa|geanta|rucsac|folie|incarcator|dock) (?:de |pentru )?(tableta|telefon|laptop|monitor|televizor|tv|casti|proiector|drona|microfon|boxa|camera|bicicleta)\b")
_COMES_WITH = re.compile(r"\b(?:cu|si|kit|set|pachet|bundle|include|inclusiv|with)\b")


_ENGLISH_PARTS = {"case", "cover", "strap", "charger", "cable", "stand", "holder", "mount", "cage", "grip", "lens", "protector", "hub", "docking", "sleeve", "pouch", "faceplate", "replacement", "bumper"}


def is_accessory(title: str, query: str, extra: frozenset = frozenset()) -> bool:
    title = re.sub(r"^\s*\[[^\]]{1,30}\]\s*(?=\w)", "", title)  # "[Pachet 2x] Rama protectie, bezel Apple Watch"
    words = NOT_ACCESSORY.sub("", norm(title)).split()
    qn = norm(query).split()
    qwords = set(qn)
    lead = re.match(r"(?:set|pachet|kit) (?:de |cu )?(?:\d{1,3} )?(?:de )?(?:bucati |buc |piese )?(?=(\w+))", " ".join(words))
    if lead and lead[0].count(" ") > 1 and lead[1] in qwords:
        words = ["set", "2"] + words[lead[0].count(" "):]  # "Set de 6 pahare" = "Set pahare"
    if "sah" in qwords and "sah" in words and words[0] in {"joc", "set", "jocuri"}:
        words = [w for w in words if w not in {"joc", "set", "jocuri", "de"}] or words  # "Joc de sah", "Set sah si table": the game itself
    if words[1:3] == ["si", "seturi"] and len(words) > 4:
        words = words[3:]  # "Tigai si seturi Tigaie wok Tefal": the category stands before the name
    if words[:1] and qn and qn[0] in OTHER_FIRST and words[0] in OTHER_FIRST[qn[0]] - qwords | ({"bicicleta", "trotineta"} & {words[0]} if qn[0] == "casca" else set()):
        return True
    for thing in qwords & set(BEFORE_IT):
        skip = next((i for i, w in enumerate(words[:4]) if w not in LEAD_WORDS and w != "x" and not w.isdigit()), 0)
        at = next((i for i, w in enumerate(words[:12]) if w.startswith(thing) and len(w) <= len(thing) + (3 if len(thing) > 3 else 2)), 0)  # not "patura" for "pat"
        if at > 1 and words[at - 1] == "de" and words[at - 2] not in LEAD_WORDS | {"set"}:
            skip = max(0, at - 3)  # "Brat reglabil de suport pentru monitor de birou"
            if words[at - 2] in COMPUTER_WORDS | {"monitor", "monitoare"} and thing == "birou":
                return True
        part = next((i for i, w in enumerate(words[:min(at, skip + 3)]) if i >= skip and w in BEFORE_IT[thing]), None)
        if part is not None and words[max(0, part - 1)] != "cu" and not any(w[:4] == p[:4] for w in qwords for p in BEFORE_IT[thing]):
            return True
    if qwords & {"arduino", "esp32", "esp8266"} and "dezvoltare" in words[:4] and not {"expansiune", "shield"} & set(words):
        return False  # "Placa de dezvoltare compatibila cu Arduino UNO R3" is the board itself, made by somebody else
    if words[:1] and words[0] in KEEPSAKES - qwords and not (words[0] == "pin" and "usb" in words):
        return True  # "Martisor Brosa Chitara Electrica"
    if "kvm" in words and "kvm" not in qwords and "monitor" in qwords:
        return True  # "KVM Switch 2 PC 3 Monitoare"
    if "telefon" in qwords and "telefon" in words and not FOR_A_PHONE & qwords and FOR_A_PHONE & set(words[:words.index("telefon")]):
        return True  # "Ulanzi M02 Lampa LED Telefon", "Casca galena de telefon fix"
    # "sac aspirator bosch": not "Aspirator cu sac Bosch"; "curea apple watch": not the watch with its strap
    if qn and (qn[0] in ACCESSORY_NAMES or qn[0] in {"sac", "saci", "filtru", "filtre", "perie", "perii"}) and len(qn) > 1:
        names = {qn[0]} | set(SYNONYMS.get(qn[0], ()))
        at = next((i for i, w in enumerate(words) if w in names), 0)
        if at >= 1 and words[at - 1] in {"cu", "fara"} and qwords & set(words[:at - 1]) or \
                at > 3 and qn[0] in {"curea", "curele"} and {"smartwatch", "gps", "carcasa"} & set(words[:at]) and "pentru" not in words[:at]:
            return True
    # "acumulator bormasina bosch", "filtru aspirator dyson": the tool or the vacuum cleaner itself, with the part named far in its title
    if len(qn) > 1 and qn[0] in {"acumulator", "acumulatori", "filtru", "filtre"} and words[0] not in {qn[0], "set", "pachet", "kit"} \
            and qwords & {"aspirator", "bormasina", "gaurit", "insurubat", "polizor", "flex", "drujba", "trotineta", "bicicleta", "laptop"}:
        at = next((i for i, w in enumerate(words) if w.startswith(qn[0][:5])), 99)
        if at > 3 and "pentru" not in words[:at] and {"aspirator", "masina", "bormasina", "polizor", "drujba", "trotineta", "bicicleta", "laptop"} & set(words[:at]):
            return True
    # "aspirator cu filtru hepa": not "Filtru HEPA pentru aspirator"
    comes_with = re.match(r"(\w+)(?: \w+){0,2} cu (acumulator|filtru|sac|ssd|incarcator|telecomanda|husa|perie|baterie|suport|curea|cablu|tastatura|ecran)\b", norm(query))
    part = next((i for i, w in enumerate(words[:3]) if comes_with and w.startswith(comes_with[2])), None)  # "Tineco Filtru HEPA pentru aspirator"
    if part is not None and not any(w.startswith(comes_with[1]) for w in words[:part]) and (part == 0 or "pentru" in words[part:]):
        return True
    if {"espressor", "expresor", "cafetiera"} & qwords and words[0] in {"grilaj", "tava", "robinet", "duza", "rasnita", "garnitura", "pompa", "infuzor"} - qwords:
        return True  # "Tava picurare espressor Delonghi Magnifica"
    # "Dezumidificator cu compresor", "Starter auto cu compresor": what is searched only comes with it
    at = words.index(qn[0]) if qn and qn[0] in words else 0
    if at >= 2 and words[at - 1] == "cu" and words[0] not in MAY_COME_WITH and not has_digit(qn[0]) \
            and not (qwords | {s for w in qwords for s in SYNONYMS.get(w, ())}) - {"aer", "apa", "auto"} & set(words[:at - 1]):
        return True
    if {"tv", "televizor", "televizoare"} & qwords and not {"proiector", "videoproiector", "box", "stick"} & qwords \
            and {"proiector", "videoproiector"} & set(words) and "televizor" not in words[:3]:
        return True  # "Videoproiector ... Android TV"
    if "webcam" in qwords and words[:1] and words[0] in {"monitor", "laptop", "sistem", "tableta"} - qwords:
        return True  # "Monitor Dell 23.8inch Webcam"
    if {"carcasa", "sursa"} & qwords and (words[:1] and words[0] in {"sistem", "calculator", "desktop"} - qwords or words[:2] == ["pc", "gaming"]):
        return True  # "PC Gaming i5 GTX 1080, Sursa 750W"
    if "microfon" in qwords and not {"casti", "casca"} & qwords and words[:1] and words[0] in {"casti", "casca", "modulator", "headset"}:
        return True  # "Casti telefon cu microfon"
    if "acvariu" in qwords and "acvariu" in words and (IN_AQUARIUM - qwords) & set(words[:words.index("acvariu")]):
        return True  # "Pietre decor acvariu", "Pompa aer acvariu"
    if is_part(words, qwords):
        return True
    if qwords & GAMES:  # "Joc GTA V PS4"
        qwords |= {"joc", "jocuri", "jocul"}
    # "Adaptor acumulator Einhell la Bosch", "Rode Interview Micro Adaptor Microfon"
    if "adaptor" in words and not qwords & {"adaptor", "incarcator", "charger", "card", "cititor"}:
        at = words.index("adaptor")
        if "cu" not in words[:at] and at < 5 and at + 1 < len(words) and words[at + 1] in qwords | {w for x in qwords for w in SYNONYMS.get(x, ())}:
            return True
    own = searched_accessory(query)
    if own and (CONTROLLERS | {"dualsense", "dualshock"}) & qwords and not _NAMED_LAST.search(" ".join(qn)):  # "Shoot & Drive Pack For Dualsense", "Dualsense Controller Geanta"
        part = _NAMED_LAST.search(norm(re.split(r",|;|\(|\s[+|]\s", title)[0]))
        if part and part[0] not in {"charger", "chargers"} | {"set pentru"} and (part[0] == "pack for" or not _COMES_WITH.search(part.string[:part.start()])) or "controllers charger" in " ".join(words):
            return True
    if own:  # an accessory is what is searched: the title only has to name it before any other accessory
        for i, w in enumerate(words[:7]):
            if w in own and not (i and words[i - 1] in WITH_WORDS | {"si"} | FOR_WORDS):
                return False
            if w in ACCESSORY_WORDS and w not in NEUTRAL_WORDS and w not in own and w not in qwords:
                break
        qwords |= own
    # "Acumulator bormasina Bosch" when "bormasina cu acumulator" is searched
    if words[:1] and words[0] in ACCESSORY_NAMES and any(w == words[0] and i and qn[i - 1] == "cu" for i, w in enumerate(qn)):
        return True
    if "3mk" in words and "3mk" not in qwords and "cu" not in words:  # "Samsung Galaxy S23 Ultra - 3mk ARC+": a screen protector
        return True
    text = " ".join(words)
    if "aer" in qwords and "unitate" not in qwords and ("unitate interna" in text) != ("unitate externa" in text or "unitate exterioara" in text):
        return True  # only half of an air conditioner
    if CONSOLE_WORDS & qwords and not CONTROLLERS & qwords and re.search(r"\bwireless controller\b|\bdock(?:ing)? station\b", text) and "cu" not in words:
        return True  # "Xbox Series X/S - Wireless Controller - Mineral Camo"
    if "flight battery" in text and not {"drona", "combo"} & set(words) and not {"battery", "baterie", "acumulator"} & qwords:
        return True  # "DJI Mini 5 Pro Intelligent Flight Battery"
    # one earbud: "Casca dreapta AirPods 4", "AirPods Pro 2 doar stanga"
    if re.search(r"\b(?:casca|casti|airpods|buds\w*|earbuds?|freebuds)\b", text) and bool({"dreapta", "right"} & set(words)) != bool({"stanga", "stinga", "left"} & set(words)) \
            and not {"dreapta", "stanga", "right", "left"} & qwords:
        return True
    # "Aparat de maruntit Bosch MUZ45XCG1 compatibil cu robotii MUM4 si MUM5": the model is only what it fits
    before, fits, after = re.sub(r"\bcompatibil[aei]? (?:cu|pentru)\b", "|", text).partition("|")
    codes = [w for w in qn if re.fullmatch(r"[a-z]+\d+[a-z]*", w)]
    if fits and codes and not any(c in before.split() for c in codes) and any(c in after.split() for c in codes):
        return True
    if "dualsense" in qwords and not {"charging", "station", "statie", "stand", "dock", "piese", "suport"} & qwords and (re.search(r"\b(?:charging (?:station|dock|stand)|statie (?:de )?incarcare|(?:pillow |wall )?stand)\b", text) and not CONTROLLERS & set(words)
                                  or "piese" in words or "kituri" in words):
        return True  # "DualSense Charging Station", "Lot 19 kituri piese reparatii controller DualSense"
    # "4 capete periuta Oral-B iO", "doua umbrele carucior"
    at = 1 if len(words) > 1 and words[0] in {"vand", "vind", "ofer"} else 0
    at += len(words) > at + 1 and bool(re.fullmatch(r"\d{1,2}|doua|trei|set|lot", words[at]))
    is_amp = words[:1] == ["amplificator"] or "chitara" in words and "combo" in words[:words.index("chitara")]
    if words[at:] and words[at] in LEADING_PARTS and words[at] not in qwords or is_amp and {"chitara", "bas"} & qwords and "amplificator" not in qwords \
            or "carucior" in qwords and words[at:] and words[at].startswith("umbrel"):
        return True
    if "birou" in qwords and not {"scaun", "scaune"} & qwords and {"scaun", "scaune"} & set(words[:3]):
        return True  # "Scaun birou gaming" is not a desk
    if "casca" in qwords and "moto" in qwords and not {"bluetooth", "intercom"} & qwords and {"casti", "earbuds", "buds", "motorola", "wireless"} & set(words):
        return True  # a helmet, not the headphones of Motorola
    if words[:1] and words[0] in LEADING_PARTS and words[0] not in qwords or re.search(r"\(\s*(?:pentru\s+)?piese\s*\)", title, re.I):
        return True  # "Furtun Aquastop Beko Masina de spalat vase", "Masina de spalat Beko (piese)"
    if "dock" in words[:2] and "dock" not in qwords or "headshell" in words and "headshell" not in qwords or words[:1] == ["difuzor"] and "dyson" in qwords or words[:3] == ["bambu", "lab", "ams"] and "ams" not in qwords:
        return True
    if any(w.startswith("inchiri") for w in words) or ({"purificator"} & qwords and "filtru" in words and "filtru" not in qwords
                                                       and nxt_is(words, words.index("filtru"), "antibacterian", "anti", "standard", "rezerva")):
        return True  # "Dezumidificator de inchiriat", "Purificator de aer Filtru antibacterian"
    if qwords & {"laptop", "notebook"} and not qwords & {"memorie", "ram", "ssd", "tastatura"} and words[:1] and words[0] in {"memorie", "memorii", "ram", "ssd", "tastatura", "cooler"} - qwords:
        return True
    if "selfie" in words and "stick" in words and "selfie" not in qwords and "cu" not in words[:words.index("selfie")]:
        return True
    if {"raspberry", "arduino"} & qwords and not {"placa", "sursa"} & qwords and (
            "expansiune" in words or "power supply" in " ".join(words) or words[:1] == ["sursa"]):
        return True
    if any(w in ACCESSORY_BRANDS for w in words[:3]) and not qwords & ACCESSORY_BRANDS:
        return True
    if re.fullmatch(r"\d+(huse|folii|baterii|cabluri)", words[0] if words else ""):  # "2Huse+5folii Xiaomi 14T Pro"
        return True
    if "jucarie" in words and "jucarie" not in qwords or any(w.startswith("papus") for w in words) and not any(w.startswith("papus") for w in qwords):
        return True
    if any(w.startswith("dezmembr") for w in words[:4]) or {"repar", "reparam"} & set(words) or is_console_game(words, qn):
        return True
    if "consola" in words[:3] and not {"joc", "jocuri", "husa", "suport", "stand"} & set(words[:words.index("consola")]) and CONSOLE_WORDS & qwords and "consola" not in words[words.index("consola") + 1:]:
        return False  # "Nou! Consola Nintendo Switch OLED modata, jocuri Mario, card 512GB"
    # "Espressor capsule Nespresso" is the machine; the Dyson Airwrap is itself a hair brush
    itself = words[:1] and words[0] in {"espressor", "expresor", "aspirator", "imprimanta"} or "airwrap" in qwords \
        or ("portal" in qwords and {"remote", "player"} <= set(words))  # "Gamepad Sony PlayStation Portal Remote Player"
    for family, own in () if itself else FAMILY_ACCESSORIES:
        ends = {len(words) - 1, len(words) - 2} if "xbox" in family else set()  # "Xbox Series X/S - Wireless Controller"
        if qwords & family and not qwords & own and any(
                w in own and (i < 4 or i in ends) and not (w == "card" and i > 2 and re.match(r"\d+(gb|tb)", nxt_word(words, i))) and not (i and (words[i - 1] in WITH_WORDS | {"si", "plus", "o", "un"} or re.fullmatch(r"\d", words[i - 1])))
                for i, w in enumerate(words)):
            return True
    if qwords & DRONE_CAMERA:
        if words[1:3] == ["care", "refresh"] and "care" not in qwords:
            return True
        alone = words[:words.index("cu")] if "cu" in words else words  # "Osmo Pocket 3 Wide-Angle Lens", "... Battery Handle"
        if not qwords & DRONE_PARTS and DRONE_PARTS & set(alone[:9]) and "combo" not in alone:
            return True
        if any(w in {"battery", "acumulator"} and w not in qwords and words[i - 1] not in WITH_WORDS
               for i, w in enumerate(words) if i >= len(words) - 2):
            return True
    if words[:1] == ["cooler"] and "cooler" not in qwords and {"ryzen", "intel", "core", "threadripper", "i3", "i5", "i7", "i9"} & qwords:
        return True  # "Cooler original intel i5-14400F"
    if re.search(r"\bmouse feet\b|\bpatine (?:pentru )?mouse\b", " ".join(words)) and not {"feet", "patine"} & qwords:
        return True
    if words[:1] == ["skates"] and {"mouse", "logitech", "razer", "steelseries"} & qwords:
        return True
    if "cloud" in qwords and re.search(r"\bplaca de sunet\b|\bsound card\b", " ".join(words)) and not {"placa", "sound"} & qwords:
        return True  # "Placa de Sunet Externa USB HyperX Cloud II"
    if (part := _SPARE.match(" ".join(words))) and "rezerva" not in qwords and not set(part[1].split()) & qwords:
        return True
    if (part := _HEAD_OF.search(" ".join(words))) and part[1] in qwords and not set(part[0].split()[:1]) & qwords and "cu" not in words[:4]:
        return True  # "EINHELL GC-ET 4530 cap de motocoasa"
    if (part := _HOLDS.search(" ".join(words))) and part[2] in qwords and not {part[1], part[1] + "uri"} & qwords and not {"cu", "si"} & set(" ".join(words)[:part.start()].split()[-1:]) \
            and part[2] not in words[:words.index(part[1])]:
        return True  # "Nowsonic Spin Doctor Suport Tableta"
    if words[:2] == ["tech", "protect"] and "protect" not in qwords:
        return True
    if "stand" not in qwords and STAND_RE.search(" ".join(words)):
        return True
    # "Garmin QuickFit 22 Curea Smartwatch Fenix 7": the accessory is named before the model it fits
    model = next(("".join(g) for g in query_groups(query) if has_digit("".join(g)) and not is_spec("".join(g))), None)
    if model:
        at = next((i for i in range(len(words)) if "".join(words[i:i + 3]).startswith(model)), 0)
        if any(w in ACCESSORY_NOUNS and w not in qwords and words[i - 1] not in CHARGING_WORDS
               for i, w in enumerate(words[:at]) if i):
            return True
        # "DJI RC 2 Telecomanda pentru DJI Air 3/DJI Mini 4 Pro"
        if not qwords & FOR_WORDS and any(w in FOR_WORDS and (
                words[i + 1] in BRANDS or words[i + 1] in PRODUCT_LINES
                or any(len(w2) >= 6 and words[i + 1][:6] == w2[:6] for w2 in qwords - {"gaming", "wireless"}))  # "aspiratoarele"
                                          for i, w in enumerate(words[:at])):
            return True
    plural = {s for w in qwords for s in SYNONYMS.get(w, ())}  # "Anvelopa iarna" for "anvelope iarna"

    # "Borcan sticla", "Foarfeca electrica cu acumulator": a name that starts with the thing itself, in Romanian word order
    itself = words[0] in qwords | plural and words[0] not in BRANDS | PRODUCT_LINES | OTHER_BRANDS and not has_digit(words[0]) and len(words[0]) > 2

    def named(i: int) -> bool:
        """"trepied telefon": the title says "Trepied" itself before "pentru telefon", so it is what is searched."""
        return len(qn) > 1 and any(x in qwords | plural and x not in BRANDS and x not in PRODUCT_LINES and not has_digit(x) and len(x) > 3 and x not in words[i:] for x in words[:i])
    if any((w in ACCESSORY_WORDS or w in extra) and w not in qwords and w not in plural
           and not (w in FOR_WORDS and (i and words[i - 1] in qwords | plural or named(i)) and nxt_word(words, i) in qwords | plural)  # "Hrana pentru caini"
           and not (i and itself and w not in _ENGLISH_PARTS and w not in FOR_WORDS) and not (w == "flex" and "polizor" in words) and not (i and words[i - 1] in WITH_WORDS)
           and not (w == "set" and ("lego" in qwords or any(len(x) >= 4 and x != "gaming" and "".join(words[i + 2 if nxt_word(words, i).isdigit() else i + 1:][:1]).startswith(x) for x in qwords))) and not (w == "kit" and ("body" in words or nxt_is(words, i, "memorie", "memorii", "ram", "microfon", "microfoane"))) and not (w == "bratara" and nxt_is(words, i, "ceas", "smart", "smartwatch", "inteligenta")) and not (w in FOR_WORDS and words[i + 1:i + 2] and words[i + 1] in USE_WORDS - ({"mac", "windows"} & qwords))
           for i, w in enumerate(words[:3])):
        return True
    # "Scaun Gaming Covor pentru scaun gaming": whatever stands before "for <the searched thing>" is made for it
    if not qwords & FOR_WORDS and any(w in FOR_WORDS and words[i + 1:i + 2] == qn[:1] and not named(i) for i, w in enumerate(words) if i > 1):
        return True
    if words[0] in DEVICE_LEAD:
        return False
    if (part := _LAPTOP_PART.match(" ".join(words))) and not set(part[0].split()[:2]) & (qwords | plural):
        return True  # "Tastatura Laptop Lenovo LEGION 5" for "lenovo legion 5"
    if (part := _GOES_WITH.match(" ".join(words))) and (pair := [g[:5] for g in part.groups() if g]) and pair[0] not in {w[:5] for w in qwords} and pair[1] in {w[:5] for w in qwords}:
        return True
    if (part := _MACHINE_PART.match(" ".join(words))) and not {part[0].removeprefix("set ").split()[0]} & (qwords | plural):
        return True
    if "samsung" in words and _SAMSUNG_EXTRA.search(title) and {"galaxy", "tab", "watch"} & qwords and not (ACCESSORY_WORDS | set(ACCESSORY_NAMES)) & qwords:
        return True  # "SAMSUNG ET-SOL30SPEGEU Galaxy Watch7 curea sport"
    # "KONIX Nintendo Switch/OLED rucsac Gaming", "SONY PlayStation 5 Slim suport vertical": what it really is stands at the end
    if ((PRODUCT_LINES | BRANDS | OTHER_BRANDS | {"kindle", "dualsense", "delonghi", "meta", "karcher", "nespresso", "krups"}) & qwords or names_a_model(query)) and _NAMED_LAST.search(own_part := norm(re.split(r",|;|\(|\s[+|]\s", title)[0])) \
            and not _NAMED_LAST.search(norm(query)) and ("pack for" in own_part or not _COMES_WITH.search(own_part[:_NAMED_LAST.search(own_part).start()])):
        return True
    # "AirPods Pro Case", "Galaxy S24 Cover": cases/protectors named after the product (but not "charging case")
    # "Apple Watch Series 9 GPS 45mm Case Aluminium": the body of the watch
    watch_body = "watch" in words and CASE_MATERIALS & set(words) and re.search(r"\d\d ?mm\b", " ".join(words)) and {"gps", "cellular", "curea", "band", "strap"} & set(words)
    for i, w in enumerate(words):
        if w == "case" and watch_body:
            continue
        if w == "cu" and i > 2 and words[i + 1:i + 2] and (words[i + 1] in ACCESSORY_WORDS or words[i + 1:i + 3] == ["smart", "folio"] or re.fullmatch(r"\d", words[i + 1])):
            break  # "... 512GB cu folie, husa si incarcator": from here on, what comes with it
        if i > 2 and (w in {"impecabil", "impecabila", "garantie", "cadou"} or (w == "ca" and nxt_is(words, i, "nou", "noua"))
                      or (w in {"baterie", "bateria"} and words[i + 1:] and words[i + 1][:2].isdigit())):  # "baterie 88%, husa"
            break  # "Redmi Note 14 Pro impecabil 7 huse": a used device being described
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if (w in TRAILING_ACCESSORY and w not in qwords and i > 0 and words[i - 1] not in CHARGING_WORDS
                and nxt not in GIFT_WORDS and not (w == "carcasa" and CASE_MATERIALS & set(words[i + 1:i + 4]))):
            return True
    # "X pentru <searched product>": the linking word appears before the first searched word
    if qn and not (qwords & FOR_WORDS):
        first = next((i for i, w in enumerate(words) if w == qn[0] or w.startswith(qn[0])), None)
        if first is not None and any(w in FOR_WORDS and words[i + 1] not in USE_WORDS - ({"mac", "windows"} & qwords) and not named(i) for i, w in enumerate(words[:first])):
            return True
    return False


def word_set(text: str) -> frozenset:
    """'husa, folie , cablu' -> {'husa','folie','cablu'} (from the admin settings)."""
    return frozenset(norm(w) for w in (text or "").split(",") if norm(w))


def is_refurbished(title: str, query: str = "") -> bool:
    if REFURB_RE.search(norm(query)):
        return False  # the user explicitly asked for refurbished/second-hand
    return bool(REFURB_RE.search(norm(title)))


def is_out_of_stock(stock: str | None) -> bool:
    return bool(stock) and bool(OUT_OF_STOCK_RE.search(norm(stock)))


KINDS = [{"telefon", "telefoane", "smartphone"}, {"tableta", "tablete", "tab", "ipad"}, {"laptop", "laptopuri", "notebook"}, {"smartwatch", "ceas"},
         {"televizor", "tv"}, {"casti", "casca"}, {"imprimanta", "multifunctionala"}]


_NOT_THAT_TABLET = re.compile(r"\bteleprompter|\bstativ\b|\bcreativa\b|\bciocolat|\bcacao\b|\babsorbant|\bumiditate|\bgrafic|\bdesen|\bluminoasa\b|\binvatare\b|\bmasina de spalat|\bdetergent|\bclor\b|\bpiscin|\bdinti\b|\bvitamin|\beferv|\bcomprimat")


def other_kind(words: list[str], asked: list[str]) -> bool:
    """"tableta samsung s10" is not the phone Galaxy S10, when the title itself says "Telefon"."""
    text = " ".join(words)
    for a, b in (("spalat", "vase"), ("spalat", "geamuri"), ("spalat", "pardoseli"), ("tuns", "iarba"), ("tuns", "gazon")):  # a dishwasher is not a "masina de spalat", a mower not a "masina de tuns"
        if a in asked and b not in asked and not {"iarba", "gazon"} & set(asked) and re.search(rf"\b{a} (?:de )?{b}\b", text):
            return True
    if any(w.startswith("spala") for w in asked) and not {"presiune", "inalta", "auto", "masini"} & set(asked) and re.search(r"\b(?:sub|cu|inalta) presiune\b|\b\d{2,3} ?bar\b", text):
        return True  # a pressure washer is not a washing machine
    if {"acumulator", "baterie"} & set(asked) and "auto" in asked and words[0] in {"borne", "borna", "tester", "clema", "cleme", "redresor"} - set(asked):
        return True
    if {"gratar", "gratare"} & set(asked) and not {"la", "pui", "carnati"} & set(asked) and re.search(r"\bla gratar\b|\bgratare(?:l|scu)\b", text):
        return True  # "Chipsuri cu gust de hamburger la gratar"
    if {"tigaie", "tigai", "cuptor"} & set(asked) and re.match(r"(?:\w+ ){1,4}(?:la|pentru) (?:tigaie|cuptor)\b", text) and words[0] in {"legume", "cartofi", "pui", "peste", "carne", "mix", "amestec", "condimente", "snitel"}:
        return True  # "Legume la tigaie Hortex, 400 g"
    if "aspirator" in asked and "nazal" not in asked and "nazal" in words or asked[0] == "storcator" and "mop" not in asked and words[:2] == ["storcator", "mop"]:
        return True
    if {"tableta", "tablete"} & set(asked) and _NOT_THAT_TABLET.search(text) and not _NOT_THAT_TABLET.search(" ".join(asked)):
        return True  # "Tableta ciocolata cu lapte", "Tableta absorbanta de umiditate"
    if "parfum" in asked and "auto" not in asked and re.search(r"\bparfum auto\b|\bodorizant\b", text) or "parfum" in asked[:1] and {"sampon", "gel", "sapun", "lotiune", "deodorant", "balsam"} & set(words[:3]) - set(asked):
        return True
    if asked[0] in {"pat", "paturi", "saltea", "saltele"} and re.match(r"(?:set (?:de )?)?(?:cearceaf|cearsaf|lenjerie|husa|protectie|cuvertura|pilota|patura)\b", text) and not re.search(r"cear|lenjerie|husa|protectie|cuvertura|pilota|patura", " ".join(asked)):
        return True  # "Cearceaf de pat cu elastic, 140x200"
    if "cuptor" in asked and "microunde" not in asked and "microunde" in words[:4] and {"incorporabil", "electric", "gaz", "pizza"} & set(asked):
        return True
    if "dulap" in asked and not {"retea", "distributie", "rack", "tablou"} & set(asked) and re.search(r"\bdulap (?:de )?(?:retea|distributie|aparent|rack)\b", text):
        return True  # for network or electrical equipment
    if asked[0] in {"vitamina", "vitamine", "colagen", "magneziu", "proteina", "creatina", "omega"} and asked[0][:7] not in {w[:7] for w in words[:4]} and not {"whey", "zer"} & set(words[:5]) \
            and not {"comprimate", "capsule", "tablete", "plicuri", "supliment"} & set(words):
        return True  # "Bomboane cu miere si vitamina C"
    if {"proteina", "proteine", "protein", "whey", "creatina", "bcaa"} & set(asked) and not _SNACK & set(asked) \
            and (_SNACK & set(words[:4]) or {"cookbook", "recipes", "recipe", "cooking", "sample", "mostra", "hypoallergenic", "hipoalergenica"} & set(words)):
        return True  # "Protein Ice Cream", "Low-Carb Protein Cookbook"
    if {"perdea", "perdele", "draperie", "draperii"} & set(asked) and ({"cordon", "sina", "galerie", "instalatie", "inel", "inele", "carlige", "clesti", "motor", "ciucuri", "rejansa", "fluture"} & set(words[:2]) - set(asked)
                                                                       or {"led", "leduri", "microled", "lumini", "petrecere", "litiera"} & set(words) - set(asked)
                                                                       or {"dus", "baie"} & set(words) and not {"dus", "baie"} & set(asked)):
        return True  # what holds a curtain, lights in the shape of one, the one of the shower
    if asked[0] == "cutit" and (words[0] in {"piatra", "masat", "dispozitiv", "bloc", "masina", "aparat"} or words[0].startswith("ascutit") or "ascutire" in words[:4]) and not {"ascutire", "ascutit", "piatra", "masat", "bloc"} & set(asked):
        return True  # "Piatra ascutire cutite, ceramica"
    if asked[0] == "borcan" and (words[0] in {"deschizator", "aparat", "etichete", "rasnita"} or "garnituri" in words[:4]) and words[0] not in asked:
        return True
    if "bujie" in asked and "bujie" not in words[:4] or asked[0] == "bujie" and words[0] in {"lulea", "pipa", "trusa", "cheie", "tester", "tubulara", "generator"} - set(asked):
        return True  # "Lulea pipa bujie", a generator "cu bujii incandescente"
    if asked[0] == "telescop" and ("adaptor" in words or "photographs" in words):
        return True
    if "glob" in asked and {"matrite", "mulaj", "matrita", "carte", "colorat"} & set(words) - set(asked):
        return True  # "Mulaj Silicon Globuri Craciun"
    if "rochie" in asked and "costum" not in asked and (re.search(r"\bcostum tip rochie\b|\bpapusa\b|\bfigurina\b", text)):
        return True
    if _JEWEL & set(asked) and ("argint" in asked and "argint" not in words and "925" not in words or words[0] in {"curea", "suport", "cutie", "jucarie", "husa"} - set(asked)):
        return True  # "Cercei argintii" are not of silver
    if asked[0] in {"inel", "inele"} and {"servetele", "servetel", "prindere", "perdea", "perdele", "draperie", "adaptor", "filtru", "obiectiv", "etansare", "gimnastica"} & set(words) - set(asked):
        return True  # "4 inele argintate pentru servetele"
    if words[:2] == ["bucatarie", "copii"] and "copii" not in asked:
        return True  # a toy with a "Robinet"
    want = [k for k in KINDS if k & set(asked)]
    if len(want) != 1 or want[0] & set(words):
        return False
    return any(k & set(words[:2]) for k in KINDS if k is not want[0])


# "DJI Mini 4K" is a drone, not any Mini that films in 4K
_NAMED_BY_SPEC = re.compile(r"\bdji (mini) ?(4k)\b")


@lru_cache(8192)
def reject_reason(title: str, query: str, allow_accessories: bool, extra_accessories: frozenset = frozenset(),
                  blocked: frozenset = frozenset()) -> str | None:
    """Why a title does not match (None = it matches)."""
    query = plurals.one(query)
    title = plurals.as_searched(title, query)
    head, sep, _ = title.partition(" optional ")
    if sep and len(head.split()) >= 3:
        title = head  # "Nikon Z6 II, optional obiectiv Z 50 1.4"
    nt = norm(title)
    if blocked and any(b in f" {nt} " for b in (f" {w} " for w in blocked)):
        return "blocked word"
    if not allow_accessories and is_accessory(title, query, extra_accessories):
        return "accessory"
    if (named := _NAMED_BY_SPEC.search(norm(query))) and not re.search(rf"\b{named[1]} ?{named[2]}\b(?! ?(?:video|hdr|\d|ultra))", nt):
        return "other model"
    if missing_group(title, query) or other_kind(nt.split(), norm(query).split()):
        return "other model"
    if is_whole_computer(title, query):
        return "computer that contains it"
    if is_other_product_with(title, query):
        return "comes with another product"
    return None


CATEGORY_WORDS = {"telefon", "telefoane", "smartphone", "mobil", "casti", "laptop", "laptopuri", "notebook",
                  "televizor", "televizoare", "tv", "tableta", "monitor", "consola", "ceas", "smartwatch", "boxa",
                  "aparat", "foto", "camera", "imprimanta", "router", "aspirator", "frigider", "procesor",
                  "placa", "video", "obiectiv", "drona", "trotineta", "wireless", "bluetooth", "gaming"}
BRANDS = {"apple", "samsung", "xiaomi", "huawei", "honor", "oppo", "realme", "oneplus", "motorola", "nokia", "google",
          "sony", "microsoft", "nintendo", "lenovo", "asus", "acer", "dell", "hp", "msi", "gigabyte", "logitech", "razer",
          "canon", "nikon", "fujifilm", "panasonic", "gopro", "dji", "garmin", "philips", "jbl", "bose", "sennheiser",
          "lg", "tcl", "hisense", "dyson", "bosch", "anker", "vivo", "nothing", "lensbaby", "lego"}


# product lines that tell the brand by themselves: "Galaxy S24" for "samsung galaxy s24"
PRODUCT_LINES = {"iphone", "ipad", "macbook", "airpods", "imac", "galaxy", "pixel", "playstation", "xbox", "switch", "redmi",
                 "poco", "legion", "thinkpad", "ideapad", "rog", "zenbook", "vivobook", "predator", "nitro", "alienware",
                 "inspiron", "latitude", "xps", "omen", "victus", "pavilion", "elitebook", "bravia", "eos", "watch"}


LINE_BRAND = {"iphone": "apple", "ipad": "apple", "macbook": "apple", "airpods": "apple", "galaxy": "samsung", "pixel": "google",
              "playstation": "sony", "xbox": "microsoft", "redmi": "xiaomi", "poco": "xiaomi", "mi": "xiaomi",
              "legion": "lenovo", "thinkpad": "lenovo", "ideapad": "lenovo", "rog": "asus", "predator": "acer", "nitro": "acer"}
# makers that are not searched by themselves here, but whose name shows that a title is not the searched brand
OTHER_BRANDS = {"amazfit", "fitbit", "suunto", "polar", "coros", "haylou", "mibro", "zeblaze", "kospet", "imilab", "ticwatch", "withings",
                "infinix", "tecno", "doogee", "blackview", "ulefone", "oukitel", "cubot", "umidigi", "zte", "fairphone", "allview",
                "marshall", "beats", "harman", "edifier", "soundcore", "qcy", "baseus", "ugreen", "tozo", "jabra", "akg",
                "roborock", "dreame", "ecovacs", "irobot", "rowenta", "tefal", "electrolux", "shark", "hoover",
                "stairville", "behringer", "yamaha", "pioneer", "numark", "shure", "insta360", "akaso", "tamron", "sigma", "viltrox", "corsair", "steelseries", "hyperx", "benq", "aoc", "viewsonic"}


def title_makers(words: list[str]) -> set[str]:
    """The brands a title starts with, said ("Amazfit") or implied ("Galaxy Watch"). What it is compatible with comes later."""
    head = words[:7]
    return {w for w in head if w in BRANDS or w in OTHER_BRANDS} | {LINE_BRAND[w] for w in head if w in LINE_BRAND}


# small and expensive things, sold second hand as copies more often than not
COPIED = {"airpods", "buds", "casti", "earbuds", "freebuds", "watch", "smartwatch", "ceas", "iphone", "galaxy", "boxa", "jbl", "bose", "beats", "marshall",
          "airwrap", "supersonic", "dualsense", "parfum", "sony", "momentum", "xm4", "xm5", "xm6"}


def often_copied(query: str) -> bool:
    return bool(COPIED & set(norm(query).split()))


# numbers that say what kind of thing it is, not which one: "ups 1000va", "router wifi 7", "cablu hdmi 2.1", "monitor 4k", "laptop i5"
KIND_NUMBER = re.compile(r"\b(?:\d+ ?va|(?:wifi|hdmi|usb|bluetooth) \d(?:[ .]\d)?|[48]k|i[3579]|ryzen [3579])\b(?! ?\d{4})")
PAPER_SIZE = re.compile(r"\ba[3456]\b")
PAPER_WORDS = {"hartie", "copiator", "imprimanta", "multifunctionala", "laminator", "caiet", "coli", "scanner", "agenda", "dosar", "foi"}


def names_a_model(query: str) -> bool:
    """"iphone 13", "macbook air m3" are one product; "lego technic", "aspirator robot" are many, with many prices."""
    query = KIND_NUMBER.sub(" ", norm(query))
    if PAPER_WORDS & set(query.split()):
        query = PAPER_SIZE.sub(" ", query)
    words = set(norm(query).split())
    return bool(PRODUCT_LINES & words and VARIANT_WORDS & words) or any(  # "airpods pro" is one product too
        has_digit("".join(g)) and not is_spec("".join(g)) and not re.fullmatch(r"[12]p[0-4]", g[0]) for g in query_groups(query))


def missing_group(title: str, query: str) -> str | None:
    """Explain why the title is another model: what is missing (missing "128gb") or which variant it is."""
    query = plurals.one(query)
    title = plurals.as_searched(title, query)
    words = norm(title).split()
    while words and words[0] in {"vand", "vind", "ofer", "sau", "ori", "si", "schimb", "de", "vanzare"}:
        if words[:2] == ["schimb", "cu"]:  # "Vand / schimb cu MacBook Air M4 - Lenovo IdeaPad Slim 5"
            return "is wanted in exchange"
        words = words[1:]  # "Vand sau schimb iPhone 13"
    if "schimb" in words:  # "Ryzen 7 7700X schimb cu 7800X3D": what is wanted in exchange is not for sale
        words = words[:words.index("schimb")]
    if "diferenta" in words:  # "7800X3D + diferenta cu 9800X3D"
        words = words[:words.index("diferenta")]
    qwords = set(norm(query).split())
    if qwords & {"laptop", "notebook"} and "laptop" not in words and "notebook" not in words and {"sistem", "desktop", "tower"} & set(words):
        return 'missing "laptop"'
    if "aer" in qwords and not {"multisplit", "multi"} & qwords and ("multisplit" in words or "unitati" in words):
        return "is a set with several indoor units"
    if {"uscator", "rufe"} <= qwords and not {"pliabil", "suport"} & qwords and "electric" not in words and (
            {"pliabil", "umbrela", "extensibil", "telescopic"} & set(words) or "tip suport" in " ".join(words)):
        return "is a drying rack"
    if "tableta" in qwords and not {"grafica", "desen", "scris"} & qwords and {"grafica", "desen", "scris", "creativa"} & set(words[:5]):
        return "is a drawing tablet"
    if {"xbox", "series"} <= qwords and "xbox one" in " ".join(words) and "xbox series" not in " ".join(words).split("xbox one")[0]:
        return "is an older console"
    chip = re.search(r"\bm[1-9]\b(?! (?:pro|max|ultra))", norm(query))  # "macbook pro m5" is not the dearer one with the M5 Pro chip
    if chip and "macbook" in qwords and words.count("pro") >= 2 and re.search(chip[0] + r" pro\b", " ".join(words)):
        return f"is {chip[0]} pro, not {chip[0]}"
    if "momentum" in qwords and not {"earbuds", "true"} & qwords and ("earbuds" in words or "true wireless" in " ".join(words)):
        return "is the in-ear model"
    if any(a == "stil" and b in qwords for a, b in zip(words, words[1:])):
        return "only looks like it"
    size = re.search(r"\bframe (\d\dinch)", " ".join(words))
    if size and "frame" in qwords and size[1] not in qwords and any(re.fullmatch(r"\d\dinch", w) for w in qwords):
        return "is another size"  # 'The Frame 50" + Philips Hue Play Gradient 55"'
    if {"quietcomfort", "ultra"} <= qwords and "earbuds" in words and "earbuds" not in qwords:
        return "is the in-ear model"
    if "macbook" in words:  # "MacBook Air 2017, SSD M2 128GB": the slot of the disk, not the processor
        words = [w for i, w in enumerate(words) if not (w == "m2" and i and (words[i - 1] == "ssd" or re.fullmatch(r"\d*(gb|tb)", words[i - 1]))
                                                        and "m2" not in words[:i])]
    if "windows" in words and "windows" not in qwords:  # "Surface 7th edition ... Windows 11 Pro" is not a "surface pro 11"
        at = words.index("windows")
        end = at + 1
        while end < len(words) and end < at + 3 and words[end] in {"10", "11", "pro", "home"}:
            end += 1
        words = words[:at] + words[end:]
    if re.search(r"\d ?cm\b", norm(query)):  # "28cm" and "28 cm" are the same
        query = re.sub(r"(\d) ?cm\b", r"\1cm", norm(query))
        words = re.sub(r"(\d) ?cm\b", r"\1cm", " ".join(words)).split()
    # "Kindle Paperwhite 2024 (12th Gen)": the year must not come between the name and its number
    words = [w for w in words if w in qwords or not YEAR_RE.fullmatch(w)]
    groups = query_groups(query)
    if {"alarma", "casa"} <= qwords and "alarma" in words[:5] and {"sistem", "kit", "gsm", "antiefractie", "locuinta", "apartament"} & set(words) and "auto" not in words:
        groups = [g for g in groups if g != ["casa"]]  # "Sistem de alarma wireless GSM"
    for g in groups:  # "Moto Edge Fusion 60 / Motorola Edge 60" is the Fusion
        if len(g) == 2 and g[1].isdigit() and any(a == g[0] and b == g[1] and v in VARIANT_WORDS and v not in qwords
                                                  for a, v, b in zip(words, words[1:], words[2:])):
            return f'is another variant of "{" ".join(g)}"'
    title_brands = {w for w in words if w in BRANDS}
    has_model = names_a_model(query)
    says_brand = has_model or bool(PRODUCT_LINES & qwords)
    brand = next((g[0] for g in groups if len(g) == 1 and g[0] in BRANDS), None)
    unbranded = brand is not None and brand not in words
    makers = title_makers(words) if unbranded else set()
    foreign = bool(makers) and brand not in makers  # "Amazfit Cheetah 2 Ultra" for "apple watch ultra 2"
    for group in groups:
        if not group_in_title(words, group, qwords):
            liters = re.fullmatch(r"(\d{3})l", "".join(group))  # no two makers build a freezer of exactly 200 litres
            if liters and qwords & {"frigider", "congelator", "combina", "lada", "boiler"} and any(
                    abs(int(v) - int(liters[1])) <= int(liters[1]) * 0.05 for v in re.findall(r"(?<!\d)(\d{3}) ?l\b", " ".join(words))):
                continue
            if group == ["45cm"] and "vase" in qwords and "slim" in words:
                continue
            screen = re.fullmatch(r"(1\d)p(\d)inch", "".join(group))  # a bag "for 15-16 inch" fits a laptop of 15.6
            if screen and qwords & CARRIED_IN and any(
                    re.fullmatch(r"1\d", a) and re.fullmatch(r"1\d(?:p\d)?inch", b) and float(a) <= float(f"{screen[1]}.{screen[2]}") <= float(b[:-4].replace("p", "."))
                    for a, b in zip(words, words[1:])):
                continue
            if len(group) == 2 and group[0] in words and re.fullmatch(r"[1-9]\d", group[1]) and qwords & MEASURED_IN_CM \
                    and re.search(rf"(?<![\d.,]){group[1]}(?:/\d\d)* ?cm\b", " ".join(words)):
                continue  # "tigaie tefal 28": "Tigaie wok Tefal Cook Natural, 28 cm"
            if len(group) == 2 and re.fullmatch(r"1[3-8]", group[1]) and re.search(rf"\b{re.escape(group[0])} {group[1]}p\dinch\b", " ".join(words)):
                continue  # "Vivobook 15.6" for "vivobook 15"
            if group == ["card"] and "microsd" in qwords:  # "Sandisk Ultra microSDXC 128GB"
                continue
            # the brand may be missing from the title ("iPhone 16" for "apple iphone 16") if it is not another brand
            # and the rest of the search (the model) matches
            # ("Jaluzele Van Gogh V15" is not a "dyson v15": such a short number says nothing without the brand)
            others = ["".join(g) for g in groups if g is not group]
            if "externa" in qwords and re.search(r"\b\d{1,2}[05]00\b", " ".join(others)):
                return 'missing "' + " ".join(group) + '"'  # "baterie externa anker 20000": a capacity, which every brand has
            short = bool(others) and all(len(o) <= 3 for o in others) and not (PRODUCT_LINES | {"eos", "alpha"}) & set(words)
            if len(group) == 1 and group[0] in BRANDS and not title_brands and not foreign and says_brand and not short:
                continue
            if group == ["watch"] and has_model and not unbranded and {"smartwatch", "ceas"} & set(words):  # "Smartwatch Huawei GT4"
                continue
            # "Samsung S24" is a Samsung Galaxy S24
            if group == ["galaxy"] and "samsung" in title_brands and has_model:
                continue
            # "Procesor AMD Ryzen 7800X3D" for "ryzen 7 7800x3d": the full number says it all
            if group[0] == "ryzen" and len(group) == 2 and "ryzen" in words and any(re.match(r"\d{4}", g[0]) for g in groups):
                continue
            # "telefon", "casti", "laptop" may be missing from the title when the search also has a model with digits
            if len(group) == 1 and group[0] in CATEGORY_WORDS and (
                    has_model or ("oled" in words and group[0] in SYNONYMS["tv"])):
                continue
            variant = _variant_after(words, "".join(group))
            g = " ".join(group)
            return f'is "{g} {variant}", not "{g}"' if variant else f'missing "{g}"'
    return None


def _variant_after(words: list[str], target: str) -> str | None:
    """If the title contains the group followed by a variant ("iphone 15 pro"), return the variant."""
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
    """How close the title is to the search: short titles with the model at the start win."""
    words = plurals.one(norm(title)).split()
    qn = plurals.one(norm(query)).split()
    if not words or not qn:
        return 0.0
    first = next((i for i, w in enumerate(words) if w == qn[0] or w.startswith(qn[0])), len(words))
    extra = max(0, len(words) - len(qn))
    return round(1.0 / (1 + first * 0.3) + 1.0 / (1 + extra * 0.08), 3)


def matches(title: str, query: str, allow_accessories: bool) -> bool:
    return reject_reason(title, query, allow_accessories) is None


# ---------- clean product names and suggestions ----------

_SKU_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9-]{5,}$")


def is_code(word: str) -> bool:
    """A manufacturer's code ("XN9018", "GPA-14"), which says nothing to a person."""
    return bool(_SKU_RE.match(word))


def model_name(title: str) -> str:
    """'Casti OPPO Enco Air5 Pro ETEL1, True Wireless, ANC' -> 'OPPO Enco Air5 Pro'."""
    t = re.split(r",|\s[-–|]\s|\(|/\s|\scu procesor\b", title or "")[0]
    words = t.split()
    while words and norm(words[0]) in TITLE_LEAD_WORDS | {""}:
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
            hits += 0.9  # the last word may be half-typed ("oppo enco bu")
        elif q in cn.replace(" ", ""):
            hits += 0.7
        else:
            best = max(difflib.SequenceMatcher(None, q, w).ratio() for w in cw)
            if strict and best <= 0.75 and len(q) >= 4 and not has_digit(q):
                return 0.0  # an important word ("airpods") is missing entirely: not a good suggestion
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
        if not key or key in seen or key == norm(query) and by_ear(query) == query:
            continue
        seen.add(key)
        s = _score(name, query, strict)
        if s >= min_score:
            scored.append((s, len(name), name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [n for _, _, n in scored[:limit]]


def _known_products() -> list[tuple[str, str]]:
    out = []
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "products.txt"), encoding="utf-8") as f:
        for line in f:
            family, _, versions = line.strip().partition(":")
            if not versions or line.startswith("#"):
                continue
            out += [(n, norm(n)) for n in (family if v.strip() == "-" else f"{family} {v.strip()}" for v in versions.split(","))]
    return out


KNOWN_PRODUCTS = _known_products()


def complete(query: str, names=(), limit: int = 8) -> list[str]:
    """Names that contain every typed word, the last one possibly half-typed: `names` first, then the known products."""
    qw = norm(query).split()
    if not qw:
        return []
    last = qw[-1]
    out, seen = [], {" ".join(qw)}
    for group in ([(n, norm(n)) for n in names], KNOWN_PRODUCTS):
        found = []
        for name, key in group:
            words = key.split()
            if any(w.startswith("play") for w in qw):  # norm() writes "PlayStation 5" as "ps5", but not the half-typed one
                words = re.findall(r"[a-z0-9]+", name.lower())
            if key in seen or not all(w in words or SYNONYMS.get(w, set()) & set(words) for w in qw[:-1]):
                continue
            at = next((i for i, w in enumerate(words) if w.startswith(last) and (w == last or w not in qw[:-1])), None)
            if at is None:
                continue
            seen.add(key)
            # "ip" -> what starts with it (or has only the brand before it) goes first; "s2" -> an exact word goes first
            found.append((at > len(qw), last not in words, name))
        found.sort(key=lambda x: x[:2])
        out += [n for *_, n in found]
    return out[:limit]


def did_you_mean(query: str, titles, limit: int = 5) -> list[str]:
    """When the exact model is not found: close models from what the stores returned."""
    titles = [t for t in titles if not is_accessory(t, query)]
    fuller = _fuller_names(query, titles)
    names = [model_name(t) for t in titles]
    first = norm(query).split()[:1]
    if first and len(first[0]) >= 3 and not has_digit(first[0]):
        # the brand / first word must appear (otherwise "iPad Pro" would be a suggestion for "oppo ... pro")
        names = [n for n in names if first[0] in norm(n).replace(" ", "") or first[0] not in BRANDS | KNOWN_WORDS]
    return (fuller + rank_suggestions(query, names, limit=limit, min_score=0.45, strict=False))[:limit]


def _fuller_names(query: str, titles) -> list[str]:
    """"synology ds224" when only the DS224+ is sold: the search itself, with what is missing from its name."""
    seen: dict[str, int] = {}
    words = norm(query).split()
    for t in titles:
        m = re.match(r'is "(.+) (\w+)", not', missing_group(t, query) or "")
        if not m:
            continue
        group = m[1].split()
        at = next((i for i in range(len(words)) if words[i:i + len(group)] == group), None)
        if at is None:
            continue
        name = " ".join(words[:at + len(group)] + [m[2]] + words[at + len(group):])
        if missing_group(t, name) is None:
            seen[name] = seen.get(name, 0) + 1
    return sorted(seen, key=lambda n: -seen[n])[:2]


_SPEC_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(gb|tb|mb|mah|hz|inch|mp|wh)$")
_SPEC_WORDS = {"inch", "inci", "inchi", "toli", "ram", "rom", "memorie", "stocare", "dual", "sim", "dualsim", "5g", "4g", "lte", "wifi", "cu", "si",
               "de", "la"}


def relaxed_query(q: str) -> str | None:
    """A shorter version of the search for stores that find nothing with the full text
    ("samsung galaxy s24 256gb negru" -> "samsung galaxy s24"). Filtering still uses the full text,
    so the results stay exact; only the candidate list is wider."""
    words = q.split()
    kept = [w for w in words
            if norm(w) not in COLOR_OF and norm(w) not in _SPEC_WORDS and not _SPEC_RE.match(norm(w))]
    # a plain capacity number (128/256/512/1024) after the model already kept
    kept = [w for i, w in enumerate(kept) if not (i >= 2 and norm(w) in {"64", "128", "256", "512", "1024"})]
    if len(kept) < 2 or len(kept) == len(words):
        return None
    return " ".join(kept)


# words known from the start (brands and products); the vocabulary grows with the names seen in stores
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
nothing sonos roborock dreame tineco bambu creality zotac sapphire palit gainward inno3d powercolor noctua arctic
deepcool cooler thermaltake seasonic fractal kingston crucial seagate sandisk synology toshiba western digital archer
deco tapo mikrotik ubiquiti zyxel casio fossil suunto polar withings oura remington babyliss gillette sonicare
lavazza sage smeg kitchenaid kenwood heinner vortex samus albalux tesla yale aqara sonoff shelly hoover bissell
cecotec viomi mova laifen eufy reolink viewsonic benq mobiuz odyssey ultragear epson ecotank brother pixma laserjet
makita dewalt milwaukee parkside karcher stihl metabo hilti ryobi einhell krups jura siemens liebherr candy daewoo
zanussi hansa miele neff grundig segway ninebot kugoo navee instax polaroid sigma tamron tokina zeiss leica godox
soundcore soundbar subwoofer amplificator pickup mackie yamaha pioneer denon onkyo steam deck quest meta oculus
fier calcat perie epilator placa ondulator toaster prajitor fierbator cantar aragaz plita hota congelator lada
bormasina ciocan rotopercutor polizor flex ferastrau surubelnita compresor generator scaun birou ghiozdan rucsac
celestron bresser vanguard bushnell fender squier gibson ibanez epiphone behringer focusrite shure audient presonus casio citizen tissot orient
azur chicco lionelo joie maxi cosi cybex britax nuna bugaboo kinderkraft avent tommee medela oral ghd wahl moser rowenta polti ariete nespresso
dolce gusto tassimo husqvarna oleomac stiga honda ducati nolan shoei scorpion thule decathlon salomon garett mibro haylou soundpeats edifier
carte cartus toner hartie cablu incarcator husa folie baterie acumulator suport adaptor telecomanda antena
""".split())


def _common_words(name: str = "words.txt") -> frozenset:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="ascii") as f:
        return frozenset(f.read().split())


# ordinary words from store titles ("gaming", "motor"): correct as they are, but never offered as a correction
NOUNS = _common_words("nouns.txt")  # what people buy: "topor", "miere", "trambulina"; the long ones are also offered ("trambulna")
MAKERS = _common_words("brands.txt")  # "milka" is not "milk", "puma" is not "pump"
COMMON_WORDS = _common_words() | NOUNS | MAKERS | {w for _, key in KNOWN_PRODUCTS for w in key.split()}


PRODUCT_WORDS = {w for _, key in KNOWN_PRODUCTS for w in key.split() if len(w) >= 5 and w.isalpha()} | {w for w in NOUNS | MAKERS if len(w) >= 7}


def _typos_apart(a: str, b: str) -> int:
    """How many typing mistakes separate two words: a letter wrong, missing, added, or two letters swapped."""
    before, prev = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (x != y)))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[-1] = min(row[-1], before[j - 2] + 1)
        before, prev = prev, row
    return prev[-1]


def _other_ending(a: str, b: str) -> bool:
    """"dormit" / "dormir", "drumetie" / "drumet": two forms of one word, not a typing mistake."""
    same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return same >= 5 and len(a) - same <= 3 and len(b) - same <= 3


def correct_query(q: str, vocab: dict[str, int]) -> str:
    """Fix typos ("samsng" -> "samsung") using the known words.
    Only fixes words of at least 4 letters (4-letter ones only by one replaced letter: "enko", not "fier" -> "fir"), without digits, that are not in the vocabulary at all."""
    words = norm(q).split()
    known = set(vocab) | KNOWN_WORDS
    targets = {w for w, n in vocab.items() if n >= 3} | KNOWN_WORDS | PRODUCT_WORDS  # a word seen once may itself be a typo or a rarity
    out, changed = [], False
    for w in words:
        if len(w) < 4 or has_digit(w) or w in COMMON_WORDS or w in known or w in COLOR_OF or w in SYNONYMS or w in FILLER_WORDS:
            out.append(w)
            continue
        cands = difflib.get_close_matches(w, [k for k in targets if k[:1] == w[:1] and abs(len(k) - len(w)) <= (2 if len(w) > 4 else 0)],
                                          n=3, cutoff=0.75 if len(w) <= 5 else 0.8)
        cands = [k for k in cands if _typos_apart(w, k) <= (1 if len(w) < 8 else 2)]  # "portal" is not "portabil"
        cands = [k for k in cands if k in KNOWN_WORDS or k in PRODUCT_WORDS or not _other_ending(w, k)]
        if cands:
            best = max(cands, key=lambda c: (difflib.SequenceMatcher(None, w, c).ratio(), vocab.get(c, 0)))
            out.append(best)
            changed = True
        else:
            out.append(w)
    return " ".join(out) if changed else by_ear(q)


def fallback_queries(q: str, limit: int = 2) -> list[str]:
    """Ever shorter variants for a store that finds nothing: without color/capacity,
    without category words ("telefon"), then without the brand. At most `limit`, so we do not insist."""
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
