#!/usr/bin/env python3
"""What the report needs and no page says outright, worked out from the records before anybody is asked.

- `charges`: hotels and flights the person paid for with money, found among the saved card transactions. Each one is
  looked up (booking email, bookings page) and recorded as `paid_trip:<id>` `booking` (`references/finding-answers.md`).
- `stays`: the paid nights a hotel program itself lists, matched with those charges: dates, nights and price are known
  without any email, and only the purpose is left to judge.
- `profile`: from those trips, the level of hotel and the cabin the person really pays for, by the purpose of the stay
  and the kind of flight. A night on the way somewhere says nothing about a holiday, so the two are never mixed.
- `prices`: for every trip paid with points, what the profile says about its price without points: the same hotel or
  seat, or what to look up instead.
- `hidden_cards`: points a program keeps receiving from a card that no sign-in has shown.
- `phone_bills`, `held_since`: which card paid the phone bill, and since when a card is held.

Usage: lookups.py --ledger <folder>/ledger.json [--today YYYY-MM-DD]
Python 3.9+, standard library only.
"""
import argparse
import datetime as dt
import json
import re
import statistics
import sys

import fpledger as fl

I = re.I
PURPOSES, CABINS = fl.CHOICES["purpose"], fl.CHOICES["cabin"]
STATES = ("taken", "ahead", "cancelled", "not_a_trip", "no_payment", "not_found", "other_account")
TRACES = ("trip", "points_moved", "points_bought", "charge", "account")
SMALL = 40  # a coffee in the lobby or wifi on board is no booking

HOTEL = re.compile(
    r"\bhotel|hoteles\b|hotell\b|\bh[oô]tel|\binns?\b|\bresorts?\b|\blodge\b|\bsuites\b|hostel|\bschloss\b|airbnb|vrbo|booking\.com|\bbkg\*|agoda|hotels\.com|"
    r"\bhyatt|\bhilton|marriott|\bihg\b|intercontinental|holiday inn|\baccor|radisson|wyndham|sheraton|westin|four seasons|mr &(amp;)? mrs smith|"
    r"fine hotels|hotel collect", I)
FLIGHT = re.compile(
    r"\bairlines?\b|\bairways\b|\baerol|\bair (canada|france|serbia|europa|asia|india|china|new zealand|baltic)|alaska air|vueling|ryanair|easyjet|"
    r"wizz ?air|\biberia\b(?! s\.)|\bklm\b|lufthansa|\bswiss\b.*air|austrian|eurowings|transavia|norwegian|finnair|\bsas\b.*air|jetblue|delta air|"
    r"\bunited\b.*\d{6}|southwest|emirates|etihad|qatar ?air|turkish|singapore air|cathay|qantas|latam|avianca|\btap\b.*(air|portugal)|\blot\b.*air|porter air", I)
EITHER = re.compile(r"amex ?travel|chase travel|bilt travel|capital one travel|citi travel|expedia|trip\.com|kiwi\.com|opodo|edreams|priceline|hopper", I)
AGENT_FLIGHT = re.compile(r"(booking\.com|agoda|expedia|travel)\W+(flights?|air)\b", I)  # a booking site that names what it sold
LOW_COST = re.compile(r"ryanair|wizz ?air|vueling|easyjet|transavia|volotea|eurowings|norwegian air|jet2|pegasus air|flynas|flydubai|"
                      r"spirit air|frontier air|allegiant|jetsmart|sky airline|viva ?aero|volaris|indigo air|airasia|scoot|jetstar", I)  # they sell economy only
NEITHER = re.compile(r"points?\b|\bmiles\b|gate retail|on ?board|wifi|\bbar\b|restaur|parking|\blounge\b|souvenir|gift|\bspa\b|cork(age)?|\bcar\b|rent[- ]a|\btfl\b", I)
PHONE = re.compile(
    r"google ?\*? ?fi\b|t-?mobile|verizon|\bat&(amp;)?t\b|mint mobile|visible service|us cellular|cricket wireless|xfinity mobile|spectrum mobile|"
    r"vodafone|movistar|\borange\b(?!.*(juice|county))|telef[oó]nica|\bo2\b|three uk|\bgiffgaff|telekom|swisscom|sunrise\b.*mobile|proximus|\bkpn\b|"
    r"rogers wireless|bell mobility|telus|telstra|optus", I)
PREPAID = re.compile(r"recarga|top-?up|prepaid|prepago", I)
# Rows a program writes when a co-branded card sends its points.
CARD_ROW = re.compile(r"\b(credit )?card\b|everyday spend|reward bonus|visa|mastercard|amex|chase|barclays|bank", I)


def _day(x):
    try:
        return dt.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def _name(t):
    """The merchant of a charge without the numbers a bank adds to it."""
    s = re.sub(r"&amp;", "&", " ".join(filter(None, (t.get("merchant"), t.get("description")))))
    return re.sub(r"\s+", " ", re.sub(r"[*#]?\b\w*\d{3,}\w*\b|\[removed\]", "", s)).strip()


def kind_of(t):
    s = _name(t)
    if NEITHER.search(s):
        return None
    if AGENT_FLIGHT.search(s):
        return "flight"
    return "either" if EITHER.search(s) else "hotel" if HOTEL.search(s) else "flight" if FLIGHT.search(s) else None


SITES = (("Amex Travel", r"amex ?travel|fine hotels|hotel collect"), ("Chase Travel", r"chase travel"), ("Bilt Travel", r"bilt travel"),
         ("Capital One Travel", r"capital one travel"), ("Citi Travel", r"citi travel"), ("Booking.com", r"booking\.com|\bbkg\*"), ("Airbnb", r"airbnb"),
         ("Expedia", r"expedia"), ("eDreams", r"edreams"), ("Air Canada", r"air canada"), ("American Airlines", r"american air"),
         ("British Airways", r"british air"), ("Delta", r"delta air"), ("Iberia", r"\biberia"), ("LATAM", r"latam"), ("Lufthansa", r"lufthansa"),
         ("Qatar Airways", r"qatar ?air"), ("Turkish Airlines", r"turkish|\bthy\b"), ("United", r"\bunited\b.*air|\bunited \d"))


def booking_sites(rows):
    """Whose bookings page can show what these charges paid for, the largest sums first."""
    total = {}
    for c in rows:
        site = next((n for n, rx in SITES if re.search(rx, c["merchant"], I)), None)
        if site:
            total[site] = total.get(site, 0) + c["amount"]
    return sorted(total, key=lambda s: -total[s])


def bookings(led):
    """[{id, **booking}] as last recorded: a price found later completes the stay that the hotel's history gave."""
    out = {}
    for o in fl.active_observations(led):
        if o["subject"].startswith("paid_trip:") and o["field"] == "booking":
            out[o["subject"]] = {"id": o["subject"][10:], **o["value"]}
    return list(out.values())


def check_booking(v):
    """The first thing wrong with a recorded booking, or None. Its shape is in `references/finding-answers.md`."""
    known = {"kind", "status", "name", "place", "route", "starts_on", "ends_on", "nights", "rooms", "price", "currency", "fx_rate", "stars",
             "guest_score", "local_rank", "purpose", "purpose_why", "price_from", "fx_on", "fx_source", "cabin", "hours", "overnight", "travellers", "for_guest", "charges", "note"}
    if not isinstance(v, dict) or set(v) - known:
        return "booking has the fields " + ", ".join(sorted(known))
    if v.get("status") not in STATES:
        return "booking status is one of " + ", ".join(STATES)
    if not isinstance(v.get("charges", []), list) or not all(re.fullmatch(r"\d{4}-\d\d-\d\d -?\d+(\.\d+)?", str(c)) for c in v.get("charges", [])):
        return "charges is a list like [\"2026-03-28 412.50\"]"
    if v["status"] == "not_a_trip":
        return None if v.get("charges") else "not_a_trip names the charges it settles"
    if v["status"] == "not_found" and not (v.get("charges") and v.get("note")):
        return "not_found names its charges, and in note the places that were searched"
    if v["status"] == "other_account" and not (v.get("charges") and v.get("note")):
        return "other_account names its charges, and in note whose own bookings page was opened and does not show it"
    if v.get("kind") not in ("hotel", "flight"):
        return "booking kind is hotel or flight"
    if v["status"] == "no_payment" and not (v["kind"] == "hotel" and v.get("name") and _day(v.get("starts_on")) and _day(v.get("ends_on"))):
        return "no_payment is a hotel stay with name, starts_on and ends_on, for which no payment was found"
    if v.get("purpose") not in (None, *PURPOSES) or v.get("cabin") not in (None, *CABINS):
        return f"purpose is one of {', '.join(PURPOSES)}; cabin one of {', '.join(CABINS)}"
    if v["kind"] == "hotel" and v.get("purpose") == "sleep" and not v.get("purpose_why"):
        return "a night on the way needs purpose_why: where they came from and where they went on to; one night alone proves nothing, so without that leave the purpose out"
    if v.get("price_from") not in (None, *ROOM_PRICE):
        return f"price_from says what shows the price of the room: {', '.join(ROOM_PRICE)}"
    if v.get("fx_rate") is not None and not (fl.is_date(v.get("fx_on")) and v.get("fx_source")):
        return "fx_rate needs fx_on, the day of the rate, and fx_source"
    if v.get("route") is not None and not ROUTE.fullmatch(str(v["route"])):
        return "route is the airport codes, like BCN–LIS or BCN–DOH–SYD"
    for k in ("price", "nights", "rooms", "stars", "guest_score", "local_rank", "hours", "travellers", "fx_rate"):
        if v.get(k) is not None and (isinstance(v[k], bool) or not isinstance(v[k], (int, float)) or v[k] < 0):
            return f"{k} is a number"
    return None


def by_others(led, txns, today):
    """Operations that turn recorded bookings into somebody else's when an authorized user's card paid for them."""
    paid, shared, sure = {}, shared_cards(led), {o["subject"][10:]: o["confidence"] == "confirmed" for o in fl.active_observations(led)
                                              if o["subject"].startswith("paid_trip:") and o["field"] == "booking"}
    for t in txns:
        if t["direction"] == "debit":
            who = t.get("paid_by") or ("shared" if t["account_id"].split(":")[-1] in shared else None)
            paid.setdefault(f"{t['date']} {t['amount']:.2f}", set()).add(who)
    out = []
    for b in bookings(led):
        v = {k: x for k, x in b.items() if k != "id"}
        cs = [f"{c[:10]} {float(c.split()[1]):.2f}" for c in v.get("charges") or []]
        if cs and not v.get("for_guest") and v["status"] != "not_a_trip" and all(paid.get(c) == {"other"} for c in cs):
            out.append({"op": "observe", "subject": "paid_trip:" + b["id"], "field": "booking",
                        "value": {**v, "status": "taken" if v["status"] in ("other_account", "not_found") else v["status"], "for_guest": True,
                                  "note": "Paid with an authorized user's card"},
                        "source": {"kind": "statement", "name": "Card transactions"}, "as_of": today.isoformat(), "confidence": "confirmed"})
        elif cs and not sure[b["id"]] and v["status"] == "taken" and not v.get("for_guest") and LOW_COST.search(v.get("name") or "") \
                and all(paid.get(c) == {"shared"} for c in cs):  # taken from the charge alone, before the card was known to be shared
            out.append({"op": "observe", "subject": "paid_trip:" + b["id"], "field": "booking",
                        "value": {**v, "status": "not_found", "note": "Somebody else pays with this card too, and the file does not say who paid"},
                        "source": {"kind": "statement", "name": "Card transactions"}, "as_of": today.isoformat(), "confidence": "likely"})
    return out


def business_cards(led):
    """The cards whose travel may be somebody else's: what the person said about the card, else the issuer's own kind."""
    import fpfacts
    import spend
    catalog = fpfacts.load_catalog()
    return {c["id"] for c in led["cards"] if spend.card_segment(c, catalog) == "business"}


def shared_cards(led):
    """Cards somebody else pays with too, whose transactions do not name who paid."""
    return {c["id"] for c in led["cards"] if (fl.current(led, f"card:{c['id']}", "other_users") or {}).get("value") is True}


def payer_unknown(led, txns):
    """Cards that paid for travel, where neither the file nor a record says whether somebody else pays with them."""
    travel, named = set(), set()
    for t in txns:
        cid = t["account_id"].split(":")[-1]
        if t.get("paid_by"):
            named.add(cid)
        elif t["kind"] == "purchase" and kind_of(t):
            travel.add(cid)
    return [c["id"] for c in led["cards"] if c["id"] in travel - named and not fl.current(led, f"card:{c['id']}", "other_users")]


def charges(led, txns, today):
    """Hotels and flights paid with money and not looked up yet. Left out: what came back, the fees and extras of trips
    paid with points, and small amounts."""
    start = str(led["_meta"]["setup"].get("history_from") or "")
    rows = [(t, kind_of(t)) for t in txns if t["kind"] in ("purchase", "refund") and t.get("paid_by") != "other" and not t.get("pending") and start <= t["date"] <= today.isoformat()]
    rows = [(t, k) for t, k in rows if k]
    back = [t for t, _ in rows if t["direction"] == "credit"]
    done = {c for b in bookings(led) for c in b.get("charges", [])}
    business, shared = business_cards(led), shared_cards(led)
    out = []
    for t, k in sorted((x for x in rows if x[0]["direction"] == "debit"), key=lambda x: x[0]["date"]):
        name = _name(t)
        hit = next((b for b in back if b["account_id"] == t["account_id"] and abs(b["amount"] - t["amount"]) < .01
                    and _name(b)[:10] == name[:10] and -3 <= (_day(b["date"]) - _day(t["date"])).days <= 200), None)
        if hit:
            back.remove(hit)
            continue
        if t["amount"] < SMALL or f"{t['date']} {t['amount']:g}" in done or f"{t['date']} {t['amount']:.2f}" in done:
            continue
        out.append({"date": t["date"], "amount": t["amount"], "currency": t["currency"], "card": t["account_id"].split(":")[-1], "merchant": name[:60], "kind": k,
                    "business": t["account_id"].split(":")[-1] in business,
                    "shared": t["account_id"].split(":")[-1] in shared and not t.get("paid_by")})
    return [c for c in out if not _of_points_trip(led, c, out)]


def _of_points_trip(led, c, rows):
    day = _day(c["date"])
    same = sum(r["amount"] for r in rows if r["merchant"][:8] == c["merchant"][:8] and r["card"] == c["card"] and abs((_day(r["date"]) - day).days) <= 1)
    words = set(re.findall(r"[a-z]{5,}", c["merchant"].lower())) - GENERIC
    for r in led["redemptions"]:
        fees, booked = (r.get("fees") or 0) * (r.get("fx_rate") or 1), _day(r["booked_on"])
        if fees and booked and abs((day - booked).days) <= 5 and any(abs(x - fees) <= max(1, fees * .03) for x in (c["amount"], same)):
            return True
        s, e = _day(r.get("starts_on")), _day(r.get("ends_on"))
        if e and (s or e) - dt.timedelta(days=1) <= day <= e + dt.timedelta(days=3) and words & set(re.findall(r"[a-z]{5,}", (r.get("description") or "").lower())):
            return True  # breakfast, parking or a resort fee during that stay
    return False


GENERIC = {"hotel", "hotels", "hyatt", "hilton", "regency", "resort", "resorts", "airlines", "airways", "travel", "house", "place", "centric", "suites", "collection", "beach", "lodge", "hotel's", "grand", "palace"}
STAY = re.compile(r"\bstay\b(?!.*(reversal|reward night))", I)
SPAN = re.compile(r"(\d{4}-\d\d-\d\d|[A-Z][a-z]{2} \d{1,2})(?:, \d{4})?\s*(?:to|-|–)\s*(\d{4}-\d\d-\d\d|[A-Z][a-z]{2} \d{1,2})")


def _span(text, posted):
    """(start, end) of a stay named in its row; a date without a year is the last such day before the row was posted."""
    m = SPAN.search(text)
    if not m:
        return None, None

    def day(x):
        if _day(x):
            return _day(x)
        for y in (posted.year, posted.year - 1):
            try:
                d = dt.datetime.strptime(f"{x} {y}", "%b %d %Y").date()
            except ValueError:
                return None
            if d <= posted + dt.timedelta(days=1):
                return d
    return day(m[1]), day(m[2])


def stays(led, txns, today):
    """[booking] for the stays that earned points in a hotel program: money was paid for them. A charge before the first
    night is the room, paid in advance. What was paid at the hotel can hold dinners and parking as well, so it names no
    price: the bill or the booking email does."""
    import points_flow as pf
    done = [(b.get("name"), b.get("starts_on")) for b in bookings(led)]
    award = [(r["program"], r.get("starts_on")) for r in led["redemptions"] if r["status"] == "booked"]
    program = {a["id"]: a["program"] for a in led["accounts"]}
    out = []
    for aid, rs in pf.histories(led).items():
        for r in pf.account_rows(rs):
            posted = _day(r["date"])
            if not posted or r["points"] <= 0 or not STAY.search(r["text"]):
                continue
            start, end = _span(r["text"], posted)
            if not start or not end or end <= start:
                continue
            name = next((p.strip() for p in re.split(r"[·|]", r["text"]) if not STAY.fullmatch(p.strip()) and not SPAN.search(p)), r["text"])[:80]
            if (name, start.isoformat()) in done or (program[aid], start.isoformat()) in award:
                continue
            words = set(re.findall(r"[a-z]{5,}", name.lower()))
            words = words - GENERIC or words
            near = [t for t in txns if t["kind"] == "purchase" and t.get("paid_by") != "other" and t["direction"] == "debit" and t["amount"] >= SMALL
                    and start - dt.timedelta(days=60) <= _day(t["date"]) <= end + dt.timedelta(days=4)
                    and any(w[:7] in _name(t).lower() for w in words) and (kind_of(t) == "hotel" or _day(t["date"]) >= start)]
            top = max(near, key=lambda t: t["amount"], default=None)
            price = top and round(sum(t["amount"] for t in near if t["date"] == top["date"] and t["amount"] >= top["amount"] / 2), 2)  # one bill on two cards
            if price and top["date"] >= start.isoformat() or price and price / (end - start).days < SMALL * 1.5:
                price = None  # paid at the hotel, extras included, or only breakfast
            same = next((b for b in out if b["name"] == name and b["starts_on"] == start.isoformat()), None)
            if same:
                same["rooms"] += 1
                continue
            out.append({"kind": "hotel", "status": "taken", "name": name, "starts_on": start.isoformat(), "ends_on": end.isoformat(), "nights": (end - start).days,
                        "rooms": 1, "price": price, "currency": top["currency"] if price else None, **({"price_from": "prepaid"} if price else {}), "charges": [f"{t['date']} {t['amount']:.2f}" for t in near]})
    return sorted(out, key=lambda b: b["starts_on"])


# ---------------------------------------------------------------- the profile

ROOM_PRICE = ("bill", "booking", "prepaid")


def purpose(b):
    """What a stay was for, as judged when it was recorded; only a very long stay speaks for itself. One night can be a
    stopover, a city or a place worth a trip."""
    return b.get("purpose") or ("long_stay" if (b.get("nights") or 0) >= 14 else None)


def known_purpose(b):
    """The purpose of a paid stay, when it is clear enough to compare with: «on the way» only with its reason."""
    return None if purpose(b) == "sleep" and not b.get("purpose_why") else purpose(b)


def room_price(b, report):
    """What the room of a paid stay cost, or None. A charge from the first day on is the hotel's whole bill, with dinners
    and parking, unless the bill or the booking shows that it is the room."""
    if not b.get("price_from"):
        at_hotel = [float(c.split()[1]) for c in b.get("charges") or [] if b.get("starts_on") and c[:10] >= b["starts_on"]]
        if at_hotel and b.get("price") is not None and any(abs(x - b["price"]) < .01 for x in (*at_hotel, sum(at_hotel), max(at_hotel))) or any(
                abs(b["price"] - x - y) < .01 for i, x in enumerate(at_hotel) for y in at_hotel[i + 1:] if b.get("price") is not None):
            return None
    return _money(b, report)


def flight_kind(b):
    if b.get("hours") is None:
        return "short" if LOW_COST.search(b.get("name") or "") else None  # a low-cost airline: the charge itself is enough
    return "short" if b["hours"] < 6 else "overnight" if b.get("overnight") else "long_day"


def _money(b, report):
    if b.get("price") is None:
        return None
    if b.get("currency") in (None, report):
        return b["price"]
    return b["price"] * b["fx_rate"] if b.get("fx_rate") else None


def profile(led):
    """{"hotels": {purpose: …}, "flights": {kind: …}}: what the person pays for with their own money. Bookings for
    somebody else, cancelled ones and those without a price or a cabin do not count."""
    report = led["_meta"]["setup"]["report_currency"]
    hotels, flights = {}, {}
    for b in bookings(led):
        if b["status"] not in ("taken", "ahead") or b.get("for_guest"):
            continue
        if b["kind"] == "hotel" and known_purpose(b) and b.get("nights") and room_price(b, report) is not None:
            hotels.setdefault(purpose(b), []).append({**b, "night": room_price(b, report) / b["nights"] / (b.get("rooms") or 1)})
        elif b["kind"] == "flight" and flight_kind(b) and b.get("cabin"):
            flights.setdefault(flight_kind(b), []).append(b)

    def mid(bs, k):
        have = [b[k] for b in bs if b.get(k) is not None]
        return statistics.median(have) if have else None
    ranks = {p: [b["local_rank"] for b in bs if b.get("local_rank") is not None] for p, bs in hotels.items()}
    # Never an amount: the same kind of hotel costs ten times more in one city than in another. Only the class travels, and where among the hotels
    # of that place and those dates the person's choice stood.
    return {"hotels": {p: {"stays": len(bs), "stars": mid(bs, "stars"), "guest_score": mid(bs, "guest_score"),
                           "local_rank": round(statistics.median(ranks[p]), 2) if len(ranks[p]) >= 3 else None,
                           "examples": [b.get("name") for b in sorted(bs, key=lambda b: -b["night"])[:3]]}
                       for p, bs in hotels.items()},
            "paid_flights": [b for bs in flights.values() for b in bs],
            "flights": {k: {"flights": len(bs), "cabin": _middle(bs), "best": max((b["cabin"] for b in bs), key=CABINS.index),
                            "examples": [b["route"] for b in bs if b.get("route")][:3]} for k, bs in flights.items()}}


def low_cost(led, txns, today):
    """Operations that record the charges of low-cost airlines as flights in economy: no email has to be read for them."""
    out = []
    for c in charges(led, txns, today):
        # a business card may have paid for an employee, a shared one for its other user: those are looked up like any other
        if c["kind"] == "flight" and LOW_COST.search(c["merchant"]) and not c["business"] and not c["shared"]:
            day = f"{c['date']} {c['amount']:.2f}"
            out.append({"op": "observe", "subject": f"paid_trip:flight-{day.replace(' ', '-').replace('.', '-')}", "field": "booking",
                        "value": {"kind": "flight", "status": "taken", "name": c["merchant"], "cabin": "economy", "price": c["amount"], "currency": c["currency"],
                                  "charges": [day]},
                        "source": {"kind": "statement", "name": "Card transactions"}, "as_of": today.isoformat(), "confidence": "likely"})
    return list({o["subject"]: o for o in out}.values())  # the same airline, day and amount twice is settled by one


def on_business(led, txns, rows):
    """Was every one of these charges («date amount») made with a business card?"""
    cards = business_cards(led)
    paid = {f"{t['date']} {t['amount']:.2f}" for t in txns if t["account_id"].split(":")[-1] in cards}
    return bool(rows) and all(f"{c[:10]} {float(c.split()[1]):.2f}" in paid for c in rows)


def large_lost(lost, least=1000):
    """Payments without a trip that are worth one question: {seller: [charges]}, a thousand or more at one seller."""
    by = {}
    for b in lost:
        if b.get("name"):
            by.setdefault(b["name"], []).extend(b["charges"])
    return {n: sorted(cs) for n, cs in by.items() if sum(float(c.split()[1]) for c in cs) >= least}


def one_date(led):
    """Trips priced from one single later date: a fair, a match or a holiday may have made it. [redemption]"""
    return [r for r in led["redemptions"] if r["status"] == "booked" and r.get("kind") in ("hotel", "flight") and r.get("price_source") == "estimate" and
            (f := r.get("price_from") or {}).get("from") and r.get("starts_on") and f["from"] > r["starts_on"] and len(f.get("around") or {}) < 5]


def without_room_price(led):
    """Paid stays whose own room price is not known: [(booking, what the hotel charged)]. They say nothing about what the person pays."""
    report = led["_meta"]["setup"]["report_currency"]
    return [b for b in bookings(led) if b["status"] == "taken" and b["kind"] == "hotel" and b.get("name") and b.get("nights") and not b.get("for_guest") and
            b.get("charges") and room_price(b, report) is None]


def not_found(led):
    """Bookings whose charges were searched everywhere without finding the trip."""
    return [b for b in bookings(led) if b["status"] == "not_found"]


def comfort(led, prof=None):
    """Do they spend on comfort with their own money? One sign alone is weak (a seat with more legroom, hotels of four
    stars), so two are needed; a paid premium or business seat, or five-star hotels, say it alone. Without it a business
    class seat on points is a treat the points made possible, not what they would have bought."""
    prof = prof or profile(led)
    seat = max((CABINS.index(f["best"]) for f in prof["flights"].values()), default=0)
    stars = max((h["stars"] or 0 for h in prof["hotels"].values()), default=0)
    return min(seat, 2) + (2 if stars >= 5 else stars >= 4) >= 2


def pattern(r):
    """The kind of flight one answer is good for: `overnight:business`, `long_day:premium_economy`."""
    return f"{flight_kind(r)}:{r['cabin']}" if flight_kind(r) and r.get("cabin") else None


def _booked_flights(led):
    away = fl.by_file(led)  # what somebody else flies says nothing about this person's choices
    return [r for r in led["redemptions"] if r["person"] not in away and r["status"] == "booked" and r.get("kind") == "flight" and pattern(r)]


def said_cabin(led, r):
    """The cabin the person named for flights like this one (`question:cabin:<pattern>`), or None."""
    answer = fl.current(led, f"question:cabin:{pattern(r)}", "answer")
    word = str((answer or {}).get("value") or "").strip().lower().replace(" ", "_")
    return word if word in CABINS else None


def cabin_without_points(led, r, prof=None):
    """(cabin, basis) for a flight on points: what they would have bought with money. How long a flight is and whether it
    takes the night decide which cabin people pay for, so only flights as demanding as this one say anything about it.
    basis: `said` their answer; `paid` flights they paid for; `points` the cabin they take on every such flight, when they
    also spend on comfort elsewhere; `none` nothing like it is on record: the best cabin they ever paid for, else economy."""
    said, prof, kind = said_cabin(led, r), prof or profile(led), flight_kind(r)
    if said:
        return said, "said"
    flights = prof["flights"]
    if kind == "short":
        if "short" in flights:
            return flights["short"]["cabin"], "paid"
    else:
        # who sat in a cabin for longer, or for a whole night, sits in it for this flight too; the reverse does not hold
        like = [b for b in prof["paid_flights"] if b.get("hours") is not None and b["hours"] >= (r.get("hours") or 0) - .5
                and flight_kind(b) in ((kind,) if kind == "overnight" else ("long_day", "overnight"))]
        if like:
            return _middle(like), "paid"
    best = max((CABINS.index(f["best"]) for f in flights.values()), default=0)
    if kind != "short" and comfort(led, prof):
        h = r.get("hours") or 0
        like = [x for x in _booked_flights(led) if flight_kind(x) == kind and not x.get("for_guest") and (kind == "overnight" or .75 * h <= x["hours"] <= h / .75)]
        if like:
            return CABINS[max(best, CABINS.index(_middle(like)))], "points"
    return CABINS[best], "none"


def _middle(flights):
    return CABINS[int(statistics.median_low([CABINS.index(b["cabin"]) for b in flights]))]


def assumed(led):
    """{trip id: (cabin, basis)} for the flights whose price without points rests on no flight the person paid for and on no
    answer. A seat no better than a cabin they pay for has its own price, and nothing is assumed."""
    prof, out = profile(led), {}
    for r in _booked_flights(led):
        if r.get("price_source") != "person":
            cabin, basis = cabin_without_points(led, r, prof)
            if basis == "points" and r["cabin"] != "economy" or basis == "none" and CABINS.index(r["cabin"]) > CABINS.index(cabin):
                out[r["id"]] = (min(cabin, r["cabin"], key=CABINS.index), basis)
    return out


PRICE_FROM = {"site", "seen_on", "from", "to", "of", "amount", "currency", "fx_rate", "fx_on", "fx_source", "why", "instead", "around", "local"}


def check_price_from(v, inner=False):
    """Where a price was seen, as parts, so that the report can say it in whole sentences."""
    if not isinstance(v, dict) or set(v) - (PRICE_FROM - {"instead", "around", "local"} | {"place"} if inner else PRICE_FROM):
        return f"price_from holds only {', '.join(sorted(PRICE_FROM))}, and instead also place"
    if not inner and not v.get("site") or inner and not v.get("of"):
        return "price_from needs site, and instead needs of (the hotel, or «the middle price of …»)"
    for k in ("seen_on", "from", "to"):
        if v.get(k) is not None and not fl.is_date(v[k]):
            return f"price_from {k} is a date, YYYY-MM-DD"
    if v.get("seen_on") and v.get("from") and v["from"] < v["seen_on"]:
        return f"price_from is for {v['from']}, a past date on {v['seen_on']}: no site showed that price, so check the dates that were searched"
    if v.get("amount") is not None and (not isinstance(v["amount"], (int, float)) or not v.get("currency")):
        return "price_from amount is the number the site showed for one night or ticket, with its currency"
    if v.get("fx_rate") is not None:
        if not isinstance(v["fx_rate"], (int, float)) or not fl.is_date(v.get("fx_on")) or not v.get("fx_source"):
            return "price_from fx_rate is a number and needs fx_on, the day of the rate, and fx_source"
        gap = (_day(v["seen_on"]) - _day(v["fx_on"])).days if v.get("seen_on") else 0
        if not 0 <= gap <= 7:
            return f"price_from has a price of {v['seen_on']} with the rate of {v['fx_on']}: take the rate of the day the price was seen, or the last one before it"
    around, local = v.get("around"), v.get("local")
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0  # noqa: E731
    if around is not None and not (isinstance(around, dict) and all(fl.is_date(k) and number(x) for k, x in around.items())):
        return "price_from around is {day: price}, what the site showed for the days around"
    if around and v.get("from") in around and v.get("amount") is not None and v["amount"] > 1.5 * statistics.median(around.values()):
        return (f"price_from takes {v['amount']:g} of {v['from']}, far above the days around it (middle {statistics.median(around.values()):g}): "
                "take the typical day (`lookups.py --typical`)")
    if local is not None and not (isinstance(local, dict) and local.get("place") and isinstance(local.get("prices"), list) and all(map(number, local["prices"]))):
        return "price_from local is {place, stars, prices: every hotel of that class found there, one night each, same dates}"
    return check_price_from(v["instead"], True) if v.get("instead") is not None else None


def plain_note(note):
    """A free note as whole sentences. Notes from before 0.5.7 carry the reason in front, and hotels that were not used."""
    s = re.sub(r"The price of the same (hotel|seat): [^.]*?(\(\d+ paid stays?\))?\.(?=\s|$)", "", str(note or ""))
    s = re.sub(r"\bIn [a-z ]+ it was [\d,]+\.", "", s)
    s = re.sub(r"; cheaper: [^.;]+", "", s).strip(" ;")
    site = re.match(r"(Google (?:Hotels|Flights)), (?:the )?same (weekdays?(?: and season)? next year|dates?)(?=$|[.;:,])", s)
    if site:
        s = f"The price is from {site[1]}, for {'your dates' if site[2].startswith('date') else 'the same weekday a year later'}" + s[site.end():]
    return s + "." if s and s[-1] not in ".!?" else s


def reason(led, r, prof=None):
    """What decided a trip's price without points, for the report to say: {same, purpose, lower} for a hotel, with the local hotels
    and the person's level when both are known; {cabin, basis, on} for a flight."""
    prof = prof or profile(led)
    if r.get("fallback") is None or r.get("price_source") == "person" or r.get("wallet_credit"):
        return None
    if r.get("kind") == "flight" and r.get("cabin") and flight_kind(r):
        cabin, basis = cabin_without_points(led, r, prof)
        return {"cabin": r.get("priced_cabin") or r["cabin"], "basis": basis, "on": WORDS[flight_kind(r)]} if (r.get("priced_cabin") or r["cabin"]) == min(cabin, r["cabin"], key=CABINS.index) else None
    if r.get("kind") != "hotel" or r.get("normalized") is None:
        return None
    units, fx, want = max(r.get("nights") or 1, r.get("certificates") or 0), r.get("fx_rate") or 1, purpose(r)
    local = (r.get("price_from") or {}).get("local")
    return {"same": abs(r["fallback"] - r["normalized"]) < 1, "purpose": want, "lower": round(r["fallback"] * fx / units, 2), **({
        **hotel_level(prof, want), "place": local["place"], "stars": local.get("stars"), "hotels": len(local["prices"])} if local and want and want != "rest" else {})}


FEW = 5  # with fewer hotels to compare with, nothing is concluded


def hotel_level(prof, want):
    """The kind of hotel the person pays for: {stars, rank, from}. rank: where their choices stood among the local hotels, 0 the
    cheapest, 1 the dearest. from: `paid`, or `usual` when their own stays do not show it."""
    own = prof["hotels"].get(want) or {}
    if want == "sleep":  # any convenient good hotel near the route
        return {"stars": own.get("stars") or 4, "rank": .5, "from": "paid" if own.get("stars") else "usual"}
    if own.get("local_rank") is None:
        return {"stars": own.get("stars"), "rank": .5, "from": "usual"}
    return {"stars": own.get("stars"), "rank": own["local_rank"], "from": "paid"}


def level_price(local, level):
    """The price at the person's level among the hotels of that place and those dates. local: {prices: [one night of each hotel of that class], …}."""
    prices = sorted(local["prices"])
    at = level["rank"] * (len(prices) - 1)
    low = int(at)
    return round(prices[low] + (prices[min(low + 1, len(prices) - 1)] - prices[low]) * (at - low), 2)


def typical_night(around, wanted, nights=1):
    """(day, price, days far above the rest) for a price that had to be read on later dates. around: {day: price of one night}, a month of the hotel's
    calendar. Nights of the same kind (Sunday to Thursday, or Friday and Saturday; all of them from three nights on) within two weeks are compared; days
    more than half above their middle are a fair or a holiday and are left out; the typical day is the middle of the rest, nearest to the wanted one."""
    want, weekend = _day(wanted), lambda d: d.weekday() in (4, 5)
    near = {_day(k): v for k, v in around.items() if abs((_day(k) - want).days) <= 14}
    same = {d: v for d, v in near.items() if nights >= 3 or weekend(d) == weekend(want)}
    if len(same) < 5:
        return None
    top = 1.5 * statistics.median(same.values())
    calm = {d: v for d, v in same.items() if v <= top}
    price = statistics.median_low(sorted(calm.values()))
    day = min((d for d, v in calm.items() if v == price), key=lambda d: (abs((d - want).days), d))
    return day.isoformat(), price, sorted(d.isoformat() for d in same if d not in calm)


def lower_price(r):
    """The price of the cheaper cabin this trip was once given, for a question that shows both."""
    seen = [r.get("fallback")] + [a.get(k) for a in reversed(r.get("amendments") or []) if a["field"] == "fallback" for k in ("new", "old")]
    # an older value may be from before the prices were converted or corrected: only the last one below the seat's own price counts
    return next((x for x in seen if x is not None and r.get("normalized") and x < .95 * r["normalized"]), None)


REASON = {"said": "The person named the cabin", "points": "From the cabin they take on every flight like this one"}


def prices(led, today):
    """For every booked trip on points without a price without points: what the profile says, and the ledger operations
    where the trip itself is at the level the person pays for."""
    prof, out, ops, away = profile(led), [], [], fl.by_file(led)
    for r in led["redemptions"]:
        if r["person"] in away:
            continue  # priced on their own computer, from what they pay for themselves
        if r["status"] != "booked" or r.get("price_source") == "person" or r.get("kind") not in ("hotel", "flight"):
            continue
        if r.get("fallback") is not None:
            now = r.get("priced_cabin") and r.get("cabin") and min(cabin_without_points(led, r, prof)[0], r["cabin"], key=CABINS.index)
            if not now or now == r["priced_cabin"]:
                continue  # else flights found later show another cabin than the one it was priced in
        t = {"trip": r["id"], "description": r.get("description")}
        fair = r.get("normalized")
        if r["kind"] == "hotel":
            want = purpose(r)
            if not want:
                out.append({**t, "do": "purpose"})
                continue
            level = hotel_level(prof, want)
            local = (r.get("price_from") or {}).get("local")
            t.update(purpose=want, level=level)
            if fair is None or not local and want != "rest":
                out.append({**t, "do": "normalized" if fair is None else "local"})
                continue
            units, rate = max(r.get("nights") or 1, r.get("certificates") or 0), (r["price_from"].get("fx_rate") or 1) / (r.get("fx_rate") or 1) if local else 1
            # where the hotel itself is why they go, or hardly another one is there, its own price stays
            at_level = level_price(local, level) * rate * units if want != "rest" and len(local["prices"]) >= FEW else None
            cheaper = at_level and sum(p * rate * units < fair for p in local["prices"]) / len(local["prices"])
            if at_level is not None and fair * .9 > at_level and cheaper > level["rank"] + .1:  # a little above the level is still the level
                ops.append({"op": "amend", "target": "redemptions", "id": r["id"], "field": "fallback", "value": round(at_level),
                            "reason": "The price at the person's level among the hotels of that place and those dates"})
                out.append({**t, "do": "level"})
                continue
            fits = True
        else:
            want = flight_kind(r)
            if not want or not r.get("cabin"):
                out.append({**t, "do": "cabin"})
                continue
            cabin, basis = cabin_without_points(led, r, prof)
            fits = CABINS.index(r["cabin"]) <= CABINS.index(cabin)
            t.update(flight=want, cabin=r["cabin"] if fits else cabin, basis=basis)
        if fair is None:
            out.append({**t, "do": "normalized"})
        elif fits:
            ops += [{"op": "amend", "target": "redemptions", "id": r["id"], "field": f, "value": v, "reason": REASON.get(t.get("basis"), "From the trips the person paid for with money")}
                    for f, v in (("fallback", fair), *([("priced_cabin", r["cabin"])] if r["kind"] == "flight" else []))]
            out.append({**t, "do": "same"})
        else:
            out.append({**t, "do": "look_up"})
    return {"trips": out, "operations": ops}


WORDS = {"rest": "stays where the hotel is part of the trip", "base": "city and road trips", "sleep": "a night on the way", "long_stay": "long stays",
         "overnight": "long flights overnight", "long_day": "long flights by day", "short": "short flights"}


# ---------------------------------------------------------------- nights given away

GIFT = re.compile(r"\bgift(ed)?\b", I)
NIGHT = re.compile(r"free night|\bcat(egory)?\b|\bnight award", I)


def gifts(led):
    """Free nights given to somebody else: they leave the account without a stay, and the stay is in the other person's
    booking email. [{account, person, program, date, text, nights}], one entry per day."""
    import points_flow as pf
    accounts, out = {a["id"]: a for a in led["accounts"]}, {}
    for aid, rs in pf.histories(led).items():
        for r in pf.account_rows(rs):
            if r["points"] <= 0 and GIFT.search(r["text"]) and NIGHT.search(r["text"]) and "credit" not in r["text"].lower():
                g = out.setdefault((aid, r["date"]), {"account": aid, "person": accounts[aid]["person"], "program": accounts[aid]["program"],
                                                      "date": r["date"], "text": r["text"], "nights": 0})
                g["nights"] += 1
    return sorted(out.values(), key=lambda g: g["date"])


def unexplained(led):
    """Stays that a ride receipt or charges in the city prove, with no payment on any card and no award on record:
    somebody's points or free nights paid. A stay on points recorded for the same nights settles it."""
    award = [(_day(r.get("starts_on")), _day(r.get("ends_on"))) for r in led["redemptions"] if r["status"] == "booked" and r.get("kind") == "hotel"]
    out = []
    for b in bookings(led):
        if b["status"] == "no_payment":
            a, z = _day(b["starts_on"]), _day(b["ends_on"])
            if not any(x and y and x < z and y > a for x, y in award):
                out.append(b)
    return sorted(out, key=lambda b: b["starts_on"])


# ---------------------------------------------------------------- somebody else's accounts

def check_trace(v):
    """The first thing wrong with a recorded trace of another person, or None (`references/finding-answers.md`, `others`)."""
    known = {"what", "text", "date", "program", "points", "amount", "currency"}
    if not isinstance(v, dict) or set(v) - known or v.get("what") not in TRACES or not str(v.get("text") or "").strip():
        return f"a trace has what (one of {', '.join(TRACES)}) and text, and may have {', '.join(sorted(known - {'what', 'text'}))}"
    if v.get("date") and not _day(v["date"]):
        return "the date of a trace is YYYY-MM-DD"
    return None


def traces(led, person):
    """What the owner's own data shows about somebody whose accounts are not connected."""
    return [o["value"] for o in fl.active_observations(led) if o["subject"].startswith(f"found:{person}/") and o["field"] == "trace"]


def not_connected(led):
    return [p for p in led["people"] if not (p.get("consent") or {}).get("given")]


def twice(led):
    """Trips of a person's own file that look like one already here under somebody else: [(theirs, the other)]. Two people
    can book two rooms for the same nights, so nothing is taken out; it is one question."""
    away, out = fl.by_file(led), []
    booked = [r for r in led["redemptions"] if r["status"] == "booked"]
    for r in booked if away else ():
        same = [x for x in booked if r["person"] in away and x["person"] not in away and x["program"] == r["program"] and x["points"] == r["points"]
                and (x["points"] or x.get("certificates")) and (x["starts_on"] == r["starts_on"] if x.get("starts_on") and r.get("starts_on")
                                                                else abs((_day(x["booked_on"]) - _day(r["booked_on"])).days) <= 3)]
        out += [(r, x) for x in same[:1]]
    return out


def one_booking(led):
    """The ledger as the report counts it: a trip the person called one booking stands once, under the one it was first recorded for."""
    gone = {r["id"] for r, _ in twice(led) if (fl.current(led, f"question:twice:{r['id']}", "answer") or {}).get("value") == "One booking"}
    return {**led, "redemptions": [r for r in led["redemptions"] if r["id"] not in gone]} if gone else led


ROUTE = re.compile(r"\b[A-Z]{3}(?:\s*[–—→>-]+\s*[A-Z]{3})+\b")


def nights_without_a_stay(led, longest=21):
    """Nights between two flights, away from home, with no hotel on any card or in any program: [{place, from, to, nights}].
    Somebody else's points or card may have paid for them."""
    flights, stays_, away = [], [], fl.by_file(led)
    for r in [r for r in led["redemptions"] if r["status"] == "booked"] + [b for b in bookings(led) if b["status"] in ("taken", "ahead", "no_payment", "not_found", "other_account")]:
        a, z = _day(r.get("starts_on")), _day(r.get("ends_on"))
        if r.get("kind") == "hotel" and (a or z):
            stays_.append((a or z - dt.timedelta(days=1), z or a + dt.timedelta(days=1)))
        route = ROUTE.search(r.get("route") or r.get("description") or "")
        if r.get("kind") == "flight" and a and route and not r.get("for_guest") and r.get("person") not in away:
            stops = re.findall(r"[A-Z]{3}", route[0])
            flights.append((a, z if z and z > a else a + dt.timedelta(days=bool(r.get("overnight"))), stops[0], stops[-1]))
    ends = [x for f in flights for x in f[2:]]
    home = max(sorted(set(ends)), key=ends.count) if ends else None
    out, flights = [], sorted(set(flights))
    for (_, there, _, place), (back, _, start, _) in zip(flights, flights[1:]):
        if place == start != home and 0 < (back - there).days <= longest and not any(a < back and z > there for a, z in stays_):
            out.append({"place": place, "from": there.isoformat(), "to": back.isoformat(), "nights": (back - there).days})
    return out


# ---------------------------------------------------------------- years a site no longer shows

def short_histories(led):
    """Histories that start later than the ledger, because the site shows only its last 12 months or so. What was spent
    before is in emails, statements and the banks' transfers. [{account, person, program, from, shown_from}]"""
    start, out = str(led["_meta"]["setup"].get("history_from") or ""), []
    if not fl.is_date(start):
        return out
    for a in led["accounts"]:
        spans = [c["covered"][0] for s in led["sources"] for x in s.get("accounts", []) if a["id"] in (x.get("inventory"), x["id"])
                 for c in s.get("coverage", []) if c["account"] == x["id"] and c["section"] == "activity" and c.get("covered") and c["state"] in ("complete", "ends_unreconciled")]
        if spans and (dt.date.fromisoformat(min(spans)) - dt.date.fromisoformat(start)).days > 31:
            out.append({"account": a["id"], "person": a["person"], "program": a["program"], "from": start, "shown_from": min(spans)})
    return out


# ---------------------------------------------------------------- cards

def companies(led, catalog, txns):
    """Companies with tiers the person pays or gets points from, where no account of theirs is known:
    [{program, person, seen}]. seen: one charge or row that shows it."""
    have = {(a["program"], a["person"]) for a in led["accounts"]}
    owner = {(c.get("finance_link") or {}).get("account_id"): c["person"] for c in led["cards"]}
    whose = {a["id"]: a["person"] for a in led["accounts"]}
    rows = [(t["date"], _name(t), owner.get(t["account_id"])) for t in txns if t["kind"] == "purchase" and t.get("paid_by") != "other"]
    rows += [(r["date"], r.get("description") or "", whose.get(r.get("account"))) for r in led.get("records", []) if r.get("state") != "removed"]
    out = {}
    for p, fact in catalog.get("programs", {}).items():
        words = fact.get("charged_as")
        rx = words and re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", I)
        for day, text, person in sorted(rows, key=lambda x: str(x[0]), reverse=True) if rx else ():
            if person and (p, person) not in have and (p, person) not in out and rx.search(text):
                out[p, person] = {"program": p, "person": person, "seen": day}
    return list(out.values())


def hidden_cards(led, today):
    """A co-branded card pays its points into the program once a month, a few days after its statement closes. A day of
    the month that comes back month after month, while fewer cards of that program were held than such days, means a card
    that no sign-in has shown. [{program, person, day, from, to, points}]"""
    import points_flow as pf
    cards, out, histories = {}, [], pf.histories(led)
    for c in led["cards"]:
        cards.setdefault((_program_of(c), c.get("person")), []).append(c)
    for a in led["accounts"]:
        held = cards.get((a["program"], a["person"]))
        if not held or pf.is_bank(a["program"]):
            continue  # no card of this program at all: its points may come from anywhere
        days = {}
        for r in pf.account_rows(histories.get(a["id"], [])):
            day = _day(r["date"])
            if day and r["points"] > 0 and CARD_ROW.search(r["text"]):
                days.setdefault(day.day, {}).setdefault((day.year, day.month), 0)
                days[day.day][(day.year, day.month)] += r["points"]
        groups = []
        for d in sorted(days, key=lambda d: -len(days[d])):  # weekends move a posting by a day
            near = next((g for g in groups if abs(g["day"] - d) <= 1), None)
            if near:
                for m, n in days[d].items():
                    near["months"][m] = near["months"].get(m, 0) + n
            else:
                groups.append({"day": d, "months": dict(days[d])})
        runs = []
        for g in groups:  # a single promotion on the same day half a year earlier is not that card
            run = []
            for m in sorted(g["months"]) + [None]:
                if run and (m is None or (m[0] - run[-1][0]) * 12 + m[1] - run[-1][1] > 2):
                    if len(run) >= 3:
                        runs.append({"day": g["day"], "months": {x: g["months"][x] for x in run},
                                     "from": dt.date(*run[0], 1), "to": dt.date(*run[-1], min(g["day"], 28))})
                    run = []
                run.append(m)
        free = list(held)
        for g in sorted(runs, key=lambda g: -len(g["months"])):
            own = next((c for c in free if (_day(c.get("opened_on") or c.get("held_from")) or dt.date.min) <= g["from"] + dt.timedelta(days=31)
                        and (_day(c.get("closed_on")) or dt.date.max) >= g["to"] - dt.timedelta(days=62)), None)
            if own:
                free.remove(own)
            else:
                out.append({"program": a["program"], "account": a["id"], "person": a["person"], "day": g["day"], "from": f"{g['from']:%Y-%m}", "to": f"{g['to']:%Y-%m}",
                            "months": len(g["months"]), "points": sum(g["months"].values())})
    return out


def _program_of(card):
    try:
        import fpfacts as ff
        return ff.load_catalog()["cards"].get(card.get("catalog_ref") or "", {}).get("rewards_program")
    except Exception:
        return None


def phone_bills(led, txns, year):
    """{card id: months with a phone bill} for the year. Topping up a prepaid card is no bill."""
    out = {}
    for t in txns:
        if t["date"][:4] == str(year) and t["kind"] == "purchase" and t["direction"] == "debit" and PHONE.search(_name(t)) and not PREPAID.search(_name(t)):
            out.setdefault(t["account_id"].split(":")[-1], set()).add(t["date"][:7])
    return {c: len(m) for c, m in out.items()}


def held_since(led, card, txns):
    """(day, why) when the card's own saved transactions tell it. A card used in the first weeks of the history was held
    before it; one whose saved history starts there but stays empty until later was opened about its first charge."""
    start = _day(led["_meta"]["setup"].get("history_from"))
    link = card.get("finance_link") or {}
    first = min((_day(t["date"]) for t in txns if t["account_id"] == link.get("account_id")), default=None)
    if not start or not first:
        return None
    if first <= start + dt.timedelta(days=31):
        return start, "It was in use when the history starts, so it was held before"
    if any(a <= start.isoformat() for a, _ in link.get("intervals", [])):
        return first, "Its first transaction; the statements before it are empty"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ledger")
    ap.add_argument("--today")
    ap.add_argument("--typical", help='the typical day of a month of prices: {"around": {"2027-03-10": 180, …}, "wanted": "2027-03-10", "nights": 1}')
    a = ap.parse_args()
    if a.typical:
        q = json.loads(a.typical)
        got = typical_night(q["around"], q["wanted"], q.get("nights") or 1)
        print(json.dumps({"day": got[0], "price": got[1], "far_above": got[2]} if got else {"refused": "at least 5 nights of the same kind within two weeks are needed"}))
        return
    import cardstore  # only the skills that build the report carry these two
    import credits as crd
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    try:
        led = fl.load(a.ledger)
        paths = cardstore.local_inputs(led, a.ledger, [])
        txns = crd.load_txns(paths)[1] if paths else []
    except fl.LedgerError as e:
        print(json.dumps({"refused": str(e)}))
        sys.exit(2)
    print(json.dumps({"charges": charges(led, txns, today), "stays": stays(led, txns, today), "profile": profile(led), "prices": prices(led, today), "hidden_cards": hidden_cards(led, today), "gifts": gifts(led), "short_histories": short_histories(led),
                      "phone_bills": {str(y): phone_bills(led, txns, y) for y in range(today.year - 1, today.year + 1)},
                      "held_since": {c["id"]: [str(x) for x in h] for c in led["cards"] if (h := held_since(led, c, txns))}}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
