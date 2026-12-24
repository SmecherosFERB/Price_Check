"""The shopping list: from which stores to buy several products, so that everything together, with delivery, costs the least."""


def sellers_of(item: dict) -> dict[str, dict]:
    """The cheapest offer of each seller. A comparator lists many stores, so each of its offers is a seller of its own."""
    out: dict[str, dict] = {}
    for o in item["offers"]:
        key = (o["store"] if " via " in o["store"] else o["url"]) if o.get("comparator") else o["store_id"]
        if key not in out or o["price"] < out[key]["price"]:
            out[key] = o
    return out


def delivery_cost(offer: dict, subtotal: float, stores: dict, guess: float) -> tuple[float, bool]:
    """(what delivery costs, whether that is known or only assumed)."""
    if offer.get("free"):
        return 0.0, True
    s = stores.get(offer["store_id"]) or {}
    if s.get("free_from") is not None and subtotal >= s["free_from"]:
        return 0.0, True
    if s.get("delivery") is not None and not offer.get("comparator"):
        return float(s["delivery"]), True
    return guess, False


def cost(choice: dict, items: list[dict], options: dict, stores: dict, guess: float) -> float:
    """The price of the products chosen ({item id: seller}), with one delivery for each seller."""
    subtotal: dict[str, float] = {}
    for i in items:
        if i["id"] in choice:
            key = choice[i["id"]]
            subtotal[key] = subtotal.get(key, 0) + options[i["id"]][key]["price"] * i["qty"]
    sample = {key: options[i][key] for i, key in choice.items()}
    return sum(v + delivery_cost(sample[k], v, stores, guess)[0] for k, v in subtotal.items())


def improve(choice: dict, items: list[dict], options: dict, stores: dict, guess: float) -> tuple[float, dict]:
    """Move products between sellers, one by one or all that a seller has, for as long as the total gets smaller."""
    best = cost(choice, items, options, stores, guess)
    sellers = {k for o in options.values() for k in o}
    while True:
        moves = [{**choice, i: k} for i in choice for k in options[i] if k != choice[i]]
        for k in sellers:  # everything this seller has is bought from it
            moves.append({i: k if k in options[i] else c for i, c in choice.items()})
        for gone in set(choice.values()):  # nothing is bought from this one: each product goes to its next cheapest
            left = {i: {k: o for k, o in options[i].items() if k != gone} for i in choice}
            if all(left.values()):
                moves.append({i: c if c != gone else min(left[i], key=lambda k, i=i: left[i][k]["price"]) for i, c in choice.items()})
        totals = [(cost(m, items, options, stores, guess), n) for n, m in enumerate(moves)]
        low, n = min(totals, default=(best, 0))
        if low >= best - 0.005:
            return best, choice
        best, choice = low, moves[n]


def describe(choice: dict, items: list[dict], options: dict, stores: dict, guess: float) -> dict:
    groups: dict[str, dict] = {}
    for i in items:
        if i["id"] not in choice:
            continue
        o = options[i["id"]][choice[i["id"]]]
        g = groups.setdefault(choice[i["id"]], {"store": o["store"], "store_id": o["store_id"], "items": [], "subtotal": 0.0, "_o": o})
        g["items"].append({"id": i["id"], "q": i["q"], "qty": i["qty"], "title": o["title"], "url": o["url"], "price": o["price"]})
        g["subtotal"] = round(g["subtotal"] + o["price"] * i["qty"], 2)
    for g in groups.values():
        g["delivery"], g["delivery_known"] = delivery_cost(g.pop("_o"), g["subtotal"], stores, guess)
    out = sorted(groups.values(), key=lambda g: -g["subtotal"])
    return {"stores": out, "products": round(sum(g["subtotal"] for g in out), 2), "delivery": round(sum(g["delivery"] for g in out), 2),
            "total": round(sum(g["subtotal"] + g["delivery"] for g in out), 2), "assumed": any(not g["delivery_known"] for g in out),
            "missing": [i["q"] for i in items if i["id"] not in choice]}


def plan(items: list[dict], stores: dict, guess: float = 0.0) -> dict:
    """{"cheapest": the lowest total, from any stores, "single": everything (or the most) from one store}; None without offers."""
    options = {i["id"]: sellers_of(i) for i in items if i["offers"]}
    found = [i for i in items if i["id"] in options]
    if not found:
        return {"cheapest": None, "single": None}
    starts = [{i: min(o, key=lambda k, o=o: o[k]["price"]) for i, o in options.items()}]
    sellers = {k for o in options.values() for k in o}
    ranked = []
    for k in sellers:
        have = {i: k for i, o in options.items() if k in o}
        ranked.append(((-len(have), cost(have, items, options, stores, guess)), have))
    ranked.sort(key=lambda r: r[0])
    single = ranked[0]
    starts += [{**starts[0], **have} for _, have in ranked[:6]]
    best = min((improve(s, items, options, stores, guess) for s in starts), key=lambda r: (round(r[0], 2), len(set(r[1].values()))))
    one = describe(single[1], items, options, stores, guess) if len(found) > 1 and len(single[1]) > 1 else None
    return {"cheapest": describe(best[1], items, options, stores, guess), "single": one}
