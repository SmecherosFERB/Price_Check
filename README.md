# PRICE CHECKER (PretRadar)

Search for a product and compare offers from online stores in Romania, in real time.

## Running it in Dockge

Paste `docker-compose.yml` as a new stack and press **Deploy**. The image is built straight from this repo.

- Search: `http://SERVER-IP:8180`
- Admin: `http://SERVER-IP:8180/admin` — no username or password (the app runs on your private server)

The data (stores, settings, price history) lives in the `pretradar-data` volume, so it survives updates.
To update: in Dockge, press **Update** on the stack.

## What it does

- **Live search:** results appear as each store answers.
- **Exact model:** "Buds 5 Pro" does not show Buds 3 Pro, "iPhone 15" does not show iPhone 15 Pro, "EOS R50" does not show R50 V.
- **Understands titles:** 55" = 55 inch = 139 cm, "8/256GB", "2nd generation" = "Gen 2" = "2", tv = televizor, laptop = notebook, PS5 = PlayStation 5 (games and cases are hidden when you search for the console or the phone).
- **One and many are the same:** "trotinete electrice" finds "Trotineta electrica Xiaomi", "oglinda rotunda" finds "Oglinzi rotunde".
- **Limits written in the search:** `iphone 15 sub 2000 lei`, `laptop 3000-5000 lei`, `canon r50 peste 1000`, `ps5 -digital`
  (a word with `-` in front is left out, together with its synonyms: `-negru` also removes "black").
- **Paste a product link** from any store: the app reads the name from the address and searches for it everywhere else.
- **Type a barcode** (EAN or UPC, the number under the lines on the box): the app finds which product it is and searches for it by name.
- **Cheaper than usual:** the first page lists offers that cost clearly less than their own usual price, from what the app has seen on
  different days, not from the price a store crosses out. When a crossed out price was never seen here, the offer says so.
- **"Find in PretRadar" button:** drag it from the first page to the bookmarks bar; pressed on a product page of any store, it
  searches for that product here and says whether another store has it for less than the price on that page. On a phone with the app installed (needs https), use Share → PretRadar.
- **Price with delivery:** fill in the delivery cost of a store (and the amount from which it is free) in Admin → Stores → Edit; its
  offers then show the total, and the list can be sorted by it. Stores without a cost are sorted by the price alone.
- **Shopping list:** press "Add to list" on a search, or paste several lines at once on the first page. The app finds from which stores to
  buy so that everything together, with delivery, costs the least, and compares it with buying from a single store. Where the delivery cost
  is not filled in, 20 RON is assumed and marked as such (the amount is in Admin → Settings).
- **Stores that sell only certain things** (games, phone parts, kitchen, books, wine, shoes, clothes, furniture, lighting, health,
  fishing, watches, sports nutrition, jewellery, curtains, motorcycle gear, tyres…) are not asked for others; "N not asked" above the list
  names them. The topics of a store are set in Admin → Stores → Edit → "Sells only".
- **Models found:** a general search ("airfryer", "bormasina") lists the models it found, each with its lowest price and number of
  stores; press one to compare exactly that model everywhere.
- **Show more from these stores:** a button under the list lifts the per-store limit for that search only.
- **Quick filters** above the list: brand, storage, size, color, condition and new ads, each with its number of offers.
- **Save / Hide on every offer:** saved offers stay on the first page with a note, the price change since then and, for ads, a
  "Still there?" button that tells whether the ad was taken down; hidden ones
  never come back in that search (undo from the hidden list or from Admin → Overview).
- **New ad** badge on second-hand ads that were not there when you searched for the product on an earlier day.
- **The same model elsewhere:** in a general search ("airfryer philips") an offer also shows the price of the same model at other
  stores, recognised by the maker's code (`NA230/00`), and says when it is cheaper there.
- **Stores that do not answer the app** (press "N unavailable") have a link that opens the same search on their own site.
- **Compare** on an offer searches for exactly that model in every store.
- **Near you:** write your city in the Second hand list; ads from there are always shown, even over the per-store limit, and have
  their own filter.
- **Link button:** copies a link that opens the same search with the same options and filters.
- **Fixes typos:** "samsng galaxi s24" is searched as "samsung galaxy s24" (with a link for the exact text), and names
  written by ear are understood in searches and in ads: "ifon 13", "eirpods", "pleistation 5".
- **Short names work:** "ip 15 pro", "s25u", "mbp 14 m4", "sony xm5" are searched under their full names.
- **Finds incomplete titles too:** "iPhone 16 128GB" for "apple iphone 16", "Galaxy S24" for
  "telefon samsung galaxy s24" (the brand and words like phone/headphones/laptop may be missing when the model matches).
- **No color or size duplicates:** the same offer in 5 colors at the same price shows once, with "+4 colors"; the same clothes in
  other sizes are one offer that lists its sizes.
- **Is it a good price?** After a few days of searches the summary says how far the best price is from its usual one and when it was lowest.
- **Short retry:** if a store finds nothing for "samsung galaxy s24 256gb negru", it also searches "samsung galaxy s24",
  then "galaxy s24" (at most two extra requests; the results are still filtered exactly). A store that knows a thing under another
  name is asked again with that one: "bormasina" / "masina de gaurit", "flex" / "polizor unghiular", "foen" / "uscator de par".
- **Explains what it hides:** "is iphone 15 pro, not iphone 15", "missing 128gb", "accessory"; a "Search more broadly" link when nothing matches,
  and "Looking for more?" buttons that also search second hand or show refurbished and out-of-stock products.
- **Knows what is not the product:** spare parts, empty boxes, batteries sold alone, games for a console, laptops that only
  contain the searched graphics card, bundles where the product comes with something else, "schimb cu…" ads.
- **Accessories hidden:** "Cage pentru Canon EOS R50" or "Husă pentru…" do not show (they can optionally be included).
- **Refurbished / second-hand** hidden by default; **out of stock** at the end or hidden.
- **Check the price** badge on prices that are suspiciously low compared with the other offers (second-hand ads are compared
  with each other, and with the price of a new product, known from this search or an earlier one, which shows up copies; general searches such as "lego technic" are treated more loosely).
- **Price per piece, kilogram or litre** (also per roll or wash) for things sold in packs, such as nappies, coffee or detergent, with sorting by it; the pack with
  the best unit price of each store is kept even when its total price is higher.
- **Other currencies** are converted with the daily rates of the European Central Bank.
- **Per-store limit**, no duplicates; a list of everything that was hidden and why.
- **Autocomplete** from the products seen, popular searches and ShopMania; "Did you mean…" when the model does not exist.
- **Second hand:** its own switch and its own site selection (OLX, Publi24, Lajumate, Vinted, eBay…), separate from the stores.
  Each ad has a small **Description** drawer that loads the full ad text on demand (only from the configured second-hand sites).
- **Every offer on one price line:** a dot for each offer, new and second hand on their own lanes, with the best one marked and the
  median drawn; point at a dot to light up its row, click it to go there.
- **New and used side by side:** when both are searched, stores and second hand each get their own best price and median;
  press one of them to see only those offers.
- **Watched products (☆):** automatic re-check every few hours and a notification (ntfy, Discord, Telegram, Gotify) when the price
  reaches the target, drops by at least X% or the product is available again; optionally also for **every new second-hand ad** at or
  below the target. With second hand on, the card shows the best new and used price, and a drop in stores is told even when an ad is
  cheaper. An optional daily summary lists them all. The notification URL and the summary hour go in Admin → Settings. The target can be
  only for a new product from stores, so a used one does not reach it on the first day.
- **Works from the keyboard and on a phone:** `/` jumps to the search box, arrows pick a suggestion, Escape closes; the browser's
  Back button returns to the previous search; "Add to home screen" gives it an icon.
- **Best price over time** for each search, in stores and second hand, with the lowest one of the last 90 days.
- **Price history** over 30 days for each offer, with "30-day low" and "↓ X%" badges compared with the month's maximum.

## Admin

- **Stores:** enable/disable, edit, test, take off pause; find, filter by status and sort (problems first, slowest first).
- **Add stores from links:** paste the link of a store (or of a results page). The app recognises the platform
  (Shopify, WooCommerce, Magento, VTEX, PrestaShop, OpenCart, MerchantPro or generic), runs a test and saves it.
- **Global settings:** in groups, each with its default and its limits; changed values are marked before you save. The values are validated
  and kept within safe limits (a timeout of 0 or a typo cannot break the app).
- **Overview:** most searched, recent searches, **searches with no results** (where a store is missing) and the log
  of blocks/pauses. For a blocked store the log names the anti-bot protection that answered.
- **Version:** at the bottom of the admin menu (and in `/api/health`) the code fingerprint appears; after Update in Dockge it must change.
- **Backup:** made by itself every day in `/data/backups` (the last 7 are kept, with a Restore button in the admin), plus JSON export/import with settings, stores, watched products, saved and hidden offers (the file name carries the date); on import, stores
  with invalid links are skipped and reported.

### Product lists (for stores that refuse automated requests)

Many stores publish a CSV or XML file with all their products and prices, for comparison sites and affiliates. Networks
such as 2Performant or Profitshare give you its address after you sign up. In **Admin → Add stores → Product lists**
write the store's name (an existing one, e.g. `eMAG`, or a new one) and paste the address, or upload the file.

- The store is then searched in the list, on your server. Its site receives no request during a search.
- The list is downloaded again every 12 hours (*Global settings → Read product lists again*). If a download fails, the
  older list stays in use and the reason is shown.
- Accepted: CSV with any separator, Google Merchant XML and similar, also `.gz` and `.zip`. Columns are recognised by name,
  in English or Romanian; only prices **with** VAT are used.
- The address usually holds your private key. It is shown only as a site name, but it is part of the exported backup.

## Use it from other apps

The search page works over a small JSON API, open on your network like the page itself:

| Address | What it gives |
| --- | --- |
| `GET /api/search?q=iphone+15+sub+2000+lei&sh=1` | the offers, the best price in stores (`best.shop`) and second hand (`best.sh`) |
| `GET /api/watches` | the watched products: `best`, `best_store`, `best_url`, `target`, `lowest`, `new_ads` |
| `GET /api/trend?q=iphone+15` | the best price of each day |
| `GET /api/saved` | the saved offers |

For example, the best price of the first watched product as a Home Assistant sensor:

```yaml
sensor:
  - platform: rest
    name: Watched product
    resource: http://SERVER-IP:8180/api/watches
    value_template: "{{ value_json[0].best }}"
    unit_of_measurement: RON
    scan_interval: 1800
```

`/api/watches` only reads what is already saved, so it can be read as often as you like; `/api/search` asks the stores (or their
recent answers), so use it sparingly.

## Protections, so the stores do not limit us

- at most 2 simultaneous requests per store and a minimum pause between requests;
- retry only on temporary errors (5xx), never after a timeout or a block;
- on 403/429 the store is paused (we honour `Retry-After`) instead of insisting, and longer each time (15 min → 1 h → 6 h → 24 h);
- a results cache, and if a store does not answer the last good results are used;
- the results are saved, so a restart or an update does not mean asking every store again;
- identical simultaneous searches share the same request; a per-IP limit of searches per minute;
- an hourly request limit per store, longer caching for popular searches, and `ETag` / `304` reuse;
- a "check you are human" page counts as a block even when it lists products (their prices are not real);
- a blocked store gets its prices from ShopMania, marked "via ShopMania".

Some large stores (eMAG, Flanco, PC Garage etc.) use anti-bot protection. From a home server in Romania they
usually work; if a store blocks you, it shows as "blocked" / "paused" and the app carries on with the others.
The app never tries to get around a store's protection.

## Security

- the admin is open by default. If you expose the app to the internet, put `ADMIN_AUTH: "on"` and
  `ADMIN_PASSWORD: "..."` in compose: then a password is required (PBKDF2 hash), and after 10 wrong passwords from the same IP
  within 10 minutes the login is blocked temporarily;
- requests that change something are refused when they come from another website open in your browser, and a content policy
  keeps the pages from loading foreign scripts;
- `nosniff`, `SAMEORIGIN` and `no-referrer` headers; admin responses are not cached;
- `X-Forwarded-For` is trusted only from proxies on private networks (Nginx Proxy Manager, Traefik etc.).
  If your proxy is elsewhere, set `FORWARDED_ALLOW_IPS` in compose.

## Development

```bash
pip install fastapi uvicorn httpx beautifulsoup4 lxml tzdata pytest
cd app && DATA_DIR=./data uvicorn app:app --reload
pytest tests
```
