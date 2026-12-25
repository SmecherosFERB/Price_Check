"""Add a store from a pasted link: find the platform and the search address."""
import re
from html import unescape
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

import topics
from stores import FIXED_TEMPLATES, PLATFORMS, host_of

SEARCH_KEYS = ("q", "s", "search", "query", "keyword", "keywords", "search_query", "term", "k", "text", "st",
               "sn.q", "search_value", "searchword", "filter_name", "search_text", "cauta", "w")
SEARCH_PATH = re.compile(r"/(cauta|cautare|search|catalogsearch/result|rezultate|find)/([^/?#]+)", re.I)

SIGNATURES = [
    ("shopify", re.compile(r"cdn\.shopify\.com|Shopify\.shop|shopify-section", re.I)),
    ("vtex", re.compile(r"vteximg\.com|vtexassets\.com|vtex\.render|__RUNTIME__", re.I)),
    ("woocommerce", re.compile(r"woocommerce|wc-block|wp-content/plugins/woocommerce", re.I)),
    ("magento", re.compile(r"Magento_|mage/cookies|catalogsearch/result|data-mage-init", re.I)),
    ("prestashop", re.compile(r"prestashop|var prestashop\s*=|/modules/ps_", re.I)),
    ("opencart", re.compile(r"route=common/home|catalog/view/theme|route=product/", re.I)),
    ("merchantpro", re.compile(r"cdnmp\.net|merchantpro", re.I)),
]


def base_of(url: str) -> str:
    p = urlparse(url if "://" in url else "https://" + url)
    return f"{p.scheme or 'https'}://{p.netloc}"


def template_from_search_url(url: str, sample: str | None = None) -> str | None:
    """From the link of a results page (e.g. .../cauta?q=iphone) build a template with {q}."""
    p = urlparse(url)
    params = parse_qsl(p.query, keep_blank_values=True)
    for i, (k, v) in enumerate(params):
        if k.lower() in SEARCH_KEYS or (sample and v.lower() == sample.lower()):
            rest = params[:i] + [(k, "__Q__")] + params[i + 1:]
            return urlunparse(p._replace(query=urlencode(rest, safe="/"))).replace("__Q__", "{q+}")
    m = SEARCH_PATH.search(p.path)
    if m:
        path = p.path[:m.start(2)] + "{q}" + p.path[m.end(2):]
        return urlunparse(p._replace(path=path))
    return None


def normalize_search_url(url: str, sample: str | None = None) -> str | None:
    """Repair a hand-written search address: {q} used as a parameter name (?{q}=), a missing {q}
    (?q= or ?q=SAMSUNG) and sites with a fixed address (altex.ro -> /cauta/?q={q+})."""
    url = (url or "").strip()
    if not url:
        return None
    if re.match(r"[a-zA-Z][\w+.-]*:", url) and not url.lower().startswith(("http://", "https://")):
        return url  # other scheme (javascript:, ftp:) -> validation rejects it
    if "://" not in url:
        url = "https://" + url
    if host_of(url) in FIXED_TEMPLATES:
        return FIXED_TEMPLATES[host_of(url)]
    p = urlparse(url)
    params = parse_qsl(p.query, keep_blank_values=True)
    if any("{q" in k for k, _ in params):  # ?{q}= -> ?q={q+}
        fixed = [("q", "__Q__") if "{q" in k else (k, v) for k, v in params]
        return urlunparse(p._replace(query=urlencode(fixed, safe="/{}+"))).replace("__Q__", "{q+}")
    if "{q" in url:
        return url
    return template_from_search_url(url, sample)


SEARCH_WORDS = re.compile(r"\bcaut|\bcăut|search", re.I)
DECLARED = re.compile(r'"SearchAction".{0,400}?"(?:urlTemplate|target)"\s*:\s*"([^"]+)"', re.S)


def template_declared(html: str, base: str) -> str | None:
    """The search address a site declares for search engines (schema.org SearchAction)."""
    for m in DECLARED.finditer(html):
        url = unescape(m[1].replace("\\/", "/")).replace("%7B", "{").replace("%7D", "}")
        if url.count("{") != 1 or "}" not in url:
            continue
        url = urljoin(base + "/", url)
        before, rest = url.split("{", 1)
        after = rest.split("}", 1)[1]
        if host_of(before) == host_of(base):
            return before + ("{q+}" if "?" in before else "{q}") + after
    return None


def template_from_form(html: str, base: str) -> str | None:
    s = BeautifulSoup(html, "lxml")
    for form in s.find_all("form"):
        inp = form.find("input", attrs={"type": "search"}) or next(
            (i for i in form.find_all("input") if (i.get("name") or "").lower() in SEARCH_KEYS), None) or next(
            (i for i in form.find_all("input", attrs={"type": "text"})  # any name, as long as it says "Search..."
             if SEARCH_WORDS.search(f"{i.get('placeholder')} {i.get('aria-label')} {i.get('title')}")), None)
        if inp is None or not inp.get("name"):
            continue
        if (form.get("method") or "get").lower() != "get":
            continue
        action = urljoin(base + "/", form.get("action") or "/")
        hidden = [(h["name"], h.get("value", "")) for h in form.find_all("input", attrs={"type": "hidden"})
                  if h.get("name")]
        # a browser replaces what the address of the form had after "?" with its fields; and a token is only good once
        hidden = [(k, v) for k, v in hidden if "token" not in k.lower() and k != inp["name"]]
        query = urlencode(hidden + [(inp["name"], "__Q__")], safe="/")
        return f"{action.partition('?')[0]}?{query}".replace("__Q__", "{q+}")
    return None


HOST_PLATFORMS = {"altex.ro": "altex", "olx.ro": "olx", "publi24.ro": "publi24", "lajumate.ro": "lajumate",
                  "vinted.ro": "vinted", "ebay.com": "ebay"}
# classified-ads sites: added straight to the "Second hand" list, with a known search address
SH_SITES = {"olx.ro": "https://www.olx.ro/oferte/q-{q-}/", "publi24.ro": "https://www.publi24.ro/anunturi/?q={q+}",
            "lajumate.ro": "https://lajumate.ro/cauta_{q+}.html",
            "vinted.ro": "https://www.vinted.ro/catalog?search_text={q+}",
            "okazii.ro": "https://www.okazii.ro/cautare/{q+}.html",
            "ebay.com": "https://www.ebay.com/sch/i.html?_nkw={q+}&_ipg=60"}


def detect_platform(html: str) -> str | None:
    for name, rx in SIGNATURES:
        if rx.search(html):
            return name
    return None


def site_name(html: str, base: str) -> str:
    s = BeautifulSoup(html, "lxml")
    og = s.find("meta", attrs={"property": "og:site_name"})
    if og and og.get("content"):
        return og["content"].strip()[:40]
    host = urlparse(base).netloc.replace("www.", "")
    return host.split(".")[0].capitalize() + "." + host.split(".")[-1] if "." in host else host


async def analyse(client, url: str, headers: dict) -> dict:
    """Returns {name, homepage, platform, search_url, notes} for a pasted link."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    base = base_of(url)
    notes, html = [], ""
    try:
        r = await client.get(base + "/", headers=headers, timeout=12)
        html = r.text if r.status_code == 200 else ""
        if r.status_code != 200:
            notes.append(f"the home page answered {r.status_code}")
        base = base_of(str(r.url)) if r.status_code == 200 else base
    except Exception as e:  # noqa: BLE001
        scheme, _, host = base.partition("://")
        if not host.startswith("www.") and host.count(".") == 1:  # some stores answer only at www.
            other = await analyse(client, url.replace(f"://{host}", f"://www.{host}", 1), headers)
            if not (other["notes"] or "").startswith("the home page did not open"):
                return other
        notes.append(f"the home page did not open ({type(e).__name__})")

    platform = detect_platform(html) if html else None
    host = urlparse(base).netloc.replace("www.", "")
    if host in HOST_PLATFORMS:  # sites with a dedicated parser (e.g. altex.ro/cauta/?q=)
        platform = HOST_PLATFORMS[host]
    from_link = normalize_search_url(url) if (host_of(url) in FIXED_TEMPLATES or "{q" in url) \
        else template_from_search_url(url)
    if host in FIXED_TEMPLATES:
        search_url = FIXED_TEMPLATES[host]
    elif host in SH_SITES:
        search_url = SH_SITES[host]
    elif platform and PLATFORMS[platform].get("template") and (PLATFORMS[platform].get("json") or not from_link):
        search_url = PLATFORMS[platform]["template"].replace("{base}", base)
    elif from_link:
        search_url = from_link
    else:
        search_url = (template_from_form(html, base) or template_declared(html, base)) if html else None
    if not search_url:
        search_url = base + "/search?q={q+}"
        notes.append("search form not found; used /search?q= (please check)")
    if not platform or not PLATFORMS[platform].get("template"):
        platform = platform if platform in PLATFORMS else "generic"
    others = []  # other addresses worth trying when the first one finds nothing: (platform, search address)
    if html and host not in FIXED_TEMPLATES and host not in SH_SITES:
        for found in (from_link, template_from_form(html, base), template_declared(html, base)):
            if found and found != search_url and all(found != o[1] for o in others):
                others.append(("generic" if PLATFORMS[platform].get("json") else platform, found))
    return {"name": site_name(html, base) if html else urlparse(base).netloc.replace("www.", ""),
            "homepage": base, "platform": platform, "search_url": search_url, "notes": "; ".join(notes) or None,
            "kind": "sh" if host in SH_SITES else "shop", "others": others[:3],
            "try": topics.words_of_site([a.get_text(" ", strip=True) for a in BeautifulSoup(html, "lxml").find_all("a")]) if html else ()}
