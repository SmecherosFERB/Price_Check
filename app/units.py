"""Price per piece, kilogram or litre, for things sold in packs of different sizes (nappies, coffee, detergent)."""
import re
import unicodedata

PIECES = r"(?:buc(?:ati|ata|\.)?|bc|pcs|pc\(s\)|pieces|capsule|tablete|comprimate|pastile|pliculete|plicuri|doze|role|spalari|scutece)"
NUMBER = r"(\d{1,4}(?:[.,]\d{1,3})?)"
_PIECES = re.compile(rf"(?<![\d.,-])(?:(\d{{1,2}}) ?[x*] ?)?(\d{{1,4}}) ?(?:de )?{PIECES}(?![a-z0-9])")
_AMOUNT = re.compile(rf"(?<![\d.,-])(?:(\d{{1,2}}) ?[x*] ?)?{NUMBER} ?(kg|g|gr|grame|l|litri|litru|ml)(?![a-z0-9/])")
# an amount is what you pay for only here: "9 kg" is the load of a washing machine, "1.8 l" the tank of a coffee machine
SOLD_BY_AMOUNT = re.compile(r"\b(cafea|coffee|detergent|balsam|hrana|croquettes|ulei|zahar|orez|faina|vopsea|lavabila|ciment|adeziv|glet|rasina|filament|antigel"
                            r"|lapte|bere|vin|whisky|ciocolata|miere|protein\w*|whey|creatin\w*|sampon|inalbitor|granule|asternut|nisip|seminte|ingrasamant)\b")
NOT_BY_AMOUNT = re.compile(r"\b(espressor|expresor|cafetiera|filtru|rasnita|masina|aparat|cana|cani|cutie|recipient|dozator|pahar|imprimanta|scutece?|pampers|pistol)\b")
TO_BASE = {"kg": ("kg", 1), "g": ("kg", 0.001), "gr": ("kg", 0.001), "grame": ("kg", 0.001),
           "l": ("l", 1), "litri": ("l", 1), "litru": ("l", 1), "ml": ("l", 0.001)}


def pack_size(title: str) -> tuple[float, str] | None:
    """"Scutece Pampers, 62 bucati" -> (62, "pc"); "Cafea boabe 2 x 500 g" -> (1, "kg")."""
    text = unicodedata.normalize("NFKD", title.replace("×", "x")).encode("ascii", "ignore").decode().lower()
    sizes = {int(m[1] or 1) * int(m[2]) for m in _PIECES.finditer(text)}
    if sizes:  # "4 x 80 buc (320 buc)" says it twice; two different sizes say nothing certain
        return (sizes.pop(), "pc") if len(sizes) == 1 and max(sizes) > 1 else None
    if not SOLD_BY_AMOUNT.search(text) or NOT_BY_AMOUNT.search(text):
        return None
    found = set()
    for m in _AMOUNT.finditer(text):
        unit, factor = TO_BASE[m[3]]
        amount = int(m[1] or 1) * float(m[2].replace(",", ".")) * factor
        if amount > 0:
            found.add((round(amount, 4), unit))
    return found.pop() if len(found) == 1 else None


def add_unit_prices(offers: list[dict]) -> None:
    """Only when many offers have a size in the same unit: then the unit price tells which pack is cheaper."""
    sizes = [(o, pack_size(o["title"])) for o in offers]
    count: dict[str, int] = {}
    for _, s in sizes:
        if s:
            count[s[1]] = count.get(s[1], 0) + 1
    if not count:
        return
    unit = max(count, key=count.get)
    mine = [(o, s[0]) for o, s in sizes if s and s[1] == unit]
    if len(mine) < 3 or len(mine) < 0.3 * len(offers) or len({n for _, n in mine}) < 2:
        return
    for o, n in mine:
        o["unit"] = {"price": round(o["price"] / n, 2 if o["price"] / n >= 0.1 else 3), "per": unit, "size": n}
