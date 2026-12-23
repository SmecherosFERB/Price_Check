"""Exchange rates for ads priced in euro, dollars or pounds: the European Central Bank's public daily list."""
import re
import time

import db
from stores import FX_RON

ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
MAX_AGE = 20 * 3600

info: dict = {"date": None, "checked": 0.0}  # date=None: the approximate built-in rates are in use


def parse_ecb(xml: str) -> tuple[str | None, dict[str, float]]:
    """RON for one unit of each currency (the list gives how much one euro is worth)."""
    per_euro = {c: float(r) for c, r in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)['\"]", xml)}
    day = re.search(r"time=['\"](\d{4}-\d\d-\d\d)['\"]", xml)
    ron = per_euro.get("RON")
    if not ron or not 3 < ron < 15:  # not the list we expect: keep the rates we already have
        return None, {}
    rates = {"EUR": round(ron, 4), **{c: round(ron / r, 4) for c, r in per_euro.items() if c != "RON" and r > 0}}
    return (day.group(1) if day else None), rates


def load():
    """At startup: the last rates saved in the database."""
    saved = db.get_value("fx_rates")
    if saved and saved.get("rates"):
        FX_RON.update(saved["rates"])
        info.update(date=saved.get("date"), checked=saved.get("checked", 0.0))


async def refresh(client):
    """Once a day; on any problem the previous rates stay in use."""
    if time.time() - info["checked"] < MAX_AGE:
        return
    try:
        r = await client.get(ECB_URL, timeout=15)
        day, rates = parse_ecb(r.text) if r.status_code == 200 else (None, {})
    except Exception:  # noqa: BLE001 - no internet: try again at the next check
        return
    if rates:
        FX_RON.update(rates)
        info.update(date=day, checked=time.time())
        db.set_value("fx_rates", {"rates": rates, **info})
