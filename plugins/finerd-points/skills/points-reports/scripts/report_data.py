#!/usr/bin/env python3
"""Everything the report page shows, as one JSON object (Python 3.9+, standard library only).

Usage:
  report_data.py --ledger <folder>/ledger.json [--today YYYY-MM-DD]     the data; `missing` lists what to ask
  report_data.py --ledger <folder>/ledger.json --missed                 charges that may have fitted an unused credit
  report_data.py --ledger <folder>/ledger.json --prices <file>          trip prices changed on the page, as ledger operations

The rules (references/year-in-review-formula.md, «The report page»):
- Net profit = cash avoided on trips + cash back + credits used + estimated services
  − bought points − annual fees − other costs − what a flat cash-back card would have paid on the same spending.
- A free night or a wallet such as Bilt Cash that paid for a trip counts in that trip's cash avoided, so the card
  table shows it as used and the profit does not count it again.
- A lounge visit and phone cover are estimates (settings lounge_visit_value, phone_cover_value).
- What is not known is null and is listed in `missing`; nothing is filled in silently."""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import balances as bal  # noqa: E402
import credits as crd  # noqa: E402
import fpfacts as ff  # noqa: E402
import fpledger as fl  # noqa: E402
import lookups as lk  # noqa: E402
import points_flow as pf  # noqa: E402
import spend as sp  # noqa: E402
import status_goals as sg  # noqa: E402
import yir  # noqa: E402

LOUNGE, PHONE, RATE = 15.0, 108.0, 0.02
PALETTE = ("#6f8fb3", "#a1806d", "#6f9c86", "#9a7fb0", "#b08a4e", "#5f9aa8")
CATEGORIES = [(n, re.compile(rx, re.I)) for n, rx in (
    ("Technology", r"wireless|phone|adobe|chatgpt|software|\bai\b|\bdell\b|best buy|electronic"),
    ("Business services", r"workspace|one ap\b|squarespace|indeed|\bzo\b|flexible business|shipping|office"),
    ("Airport security", r"clear|global entry|tsa|precheck"),
    ("Loyalty awards", r"bilt cash"),
    ("Hotels", r"hilton|hyatt|marriott|ihg|property credit|hotel|lodging|resort|stay"),
    ("Dining & lifestyle", r"dining|resy|dunkin|restaurant|food|beverage|grubhub|uber|lyft|rideshare|car rental|walmart|membership|saks|equinox"),
    ("Air travel", r"air|flight|travelbank|united|delta"))]
CASH_BACK = re.compile(r"cash ?back|travel credit|rewards? (redemption|credit)|statement credit.*reward", re.I)
CARD_CASH = re.compile(CASH_BACK.pattern + r"|statement credit adj", re.I)  # how a bank books cash back on a cash-back card
WHOLE = re.compile(r"(miles|points|avios)_(expiry|expires|expiration)$|^expires_on$")
DATED = re.compile(r"(.+?)_(expires|expiry|expiration|choice_due|use_by)$")
GENERIC = {"points", "point", "miles", "mile", "rewards", "travel", "customized", "free", "night", "award", "club", "one", "cash", "the", "all"}
ISO = re.compile(r"\d{4}-\d\d-\d\d")


def _date(x):
    try:
        return dt.date.fromisoformat(str(x))
    except ValueError:
        return None


class Names:
    """What a program, a person and a card are called on the page. People are Player 1 and Player 2, so the page
    can be shown to somebody else; the first person in the ledger is Player 1."""

    def __init__(self, led, catalog):
        self.v = catalog.get("valuations") or {}
        self.programs = self.v.get("programs", {})
        self.fixed = self.v.get("fixed", {})
        self.cash = self.v.get("cash_back", {})
        self.status = (catalog.get("status") or {}).get("programs", {})
        people = [p["id"] for p in led["people"]] or ["me"]
        self.owner, self.player = people[0], {p: f"Player {i}" for i, p in enumerate(people, 1)}
        self.words = sorted(((w, self.player[p["id"]]) for p in led["people"] for w in {p["name"], *p["name"].split()}
                             if len(w) > 2), key=lambda x: -len(x[0]))
        self.cards, names = {}, [self._short(c["nickname"]) for c in led["cards"]]
        for i, (c, n) in enumerate(zip(led["cards"], names)):
            who = c.get("person")
            if names.count(n) > 1:
                n += f" {names[:i].count(n) + 1}"
            self.cards[c["id"]] = n + (f" · {self.player[who]}" if who in self.player and who != self.owner else "")
        self.alias = {a: k for k, p in {**self.programs, **self.fixed}.items() for a in p.get("aliases", [])}
        self.accounts = {a["program"]: a for a in led["accounts"]}
        self.shared = self.v.get("shared_currency", {})

    def clean(self, text):
        for w, player in self.words:
            text = re.sub(rf"\b{re.escape(w)}\b", player, text or "", flags=re.I)
        return text

    def key(self, program):
        return self.alias.get(program, program)

    def program(self, program):
        k = self.key(program)
        for book in (self.programs, self.fixed, self.cash, self.status):
            if k in book:
                return book[k]["name"]
        a = self.accounts.get(program)
        words = program.replace("-", " ").title()
        return words if words else self.clean(a["nickname"])

    def label(self, program):
        """The shortest name that still says which program it is: «World of Hyatt» → «Hyatt»."""
        name = self.program(program)
        return " ".join(re.sub(r"\b(World of|One Rewards|Honors|Bonvoy|Rewards|ALL|Privilege Club)\b", " ", name).split()) or name

    def paid(self, r, text):
        """«45,000 Hyatt points + suite upgrade» → «45,000 + SUA»: the tile beside it names the program, so its points
        are the bare number. A free night, a wallet, cash and another program's points keep their names."""
        own = self.key(r["program"])
        mine = set(re.findall(r"\w+", self.program(own).lower()))
        others = {w for k in {**self.programs, **self.fixed, **self.cash, **self.status} if k != own
                  for w in re.findall(r"\w{3,}", self.program(k).lower())} - mine - GENERIC
        out = []
        for part in text.split(" + "):
            n = re.match(r"([\d,]+) (?!×|x )(.+)", part)
            if n and int(n[1].replace(",", "") or 0) == r["points"] and not others & set(re.findall(r"\w+", n[2].lower())):
                part = n[1]
            part = re.sub(r"\bsuite upgrade( award)?s?\b", "SUA", part, flags=re.I)
            part = re.sub(rf"\b{re.escape(self.label(own))} (?=(free|certificate|award|companion)\b)", "", part, flags=re.I)
            out.append("" if part.lower() in (self.label(own).lower(), self.program(own).lower()) else part[:1].upper() + part[1:] if not out else part)
        return " + ".join(filter(None, out)) or "—"

    def of(self, name, person):
        return name if person in (None, self.owner) or len(self.player) < 2 else f"{name} · {self.player.get(person, person)}"

    def card(self, c):
        return self.cards[c["id"]]

    def _short(self, nickname):
        """«Bank · World of Hyatt Visa Signature» → «Hyatt»: what fits on a card in the table."""
        name = [p for p in self.clean(nickname).split(" · ") if p != "Player 1"]
        name = name[1] if len(name) > 1 else name[0]
        short = re.sub(r"\bAmerican Express\b", "Amex", name)
        short = re.sub(r"\b(World of|The|Credit Card|Card|from Amex|Visa (Signature|Infinite)|World Elite|Mastercard|Rewards(?! Visa)|One Rewards)\b", " ", short)
        return " ".join(short.split()) or name


def valuations(names):
    """Blended average first, then each source; the rate of a program for each of them, cents per point."""
    src = names.v.get("sources", {})
    ids = sorted(src, key=lambda s: src[s]["name"].lower().replace("the points guy", "points guy"))
    views = [{"id": "blended", "name": "Blended average"}] + [{"id": s, "name": src[s]["name"], "url": src[s]["url"]} for s in ids]

    def rates(program):
        k = names.key(program)
        if k in names.fixed or k in names.cash:
            return [names.fixed.get(k, names.cash.get(k))["cents"]] * len(views)
        k = names.shared.get(k, k)
        p = names.programs.get(k)
        if not p or not p["values"]:
            return None
        mean = round(sum(p["values"].values()) / len(p["values"]), 6)
        return [mean] + [p["values"].get(s, mean) for s in ids]
    return views, rates


def _category(name, card=""):
    # The benefit's own words decide; "business" in a card's name must not.
    for cat, rx in CATEGORIES:
        if rx.search(name):
            return cat
    return "Other credits"


# ---------------------------------------------------------------- trips

def trip_key(led, r):
    """Names a trip on the page and in the browser's memory without showing the ledger's own id."""
    return hashlib.sha256(f"{led.get('ledger_id')}|{r['id']}".encode()).hexdigest()[:10]


PRICE_FIELDS = ("fallback", "normalized", "fees")
CHANGED = re.compile(r"\[([0-9a-f]{10})((?: (?:fallback|normalized|fees)=\d+(?:\.\d+)?)+)\]")


def changed_prices(led, text):
    """The lines the page's «Save to my records» gives → amend operations for the ledger. The page speaks the report
    currency; a trip in another currency is turned back with its own rate."""
    report, ops, unknown = led["_meta"]["setup"]["report_currency"], [], []
    trips_ = {trip_key(led, r): r for r in led["redemptions"]}
    for key, values in CHANGED.findall(text):
        r = trips_.get(key)
        fx = _fx(r, report) if r else None
        if not fx:
            unknown.append(key)
            continue
        new = {}
        for pair in values.split():
            f, v = pair.split("=")
            v = round(float(v) / fx, 2)
            if r.get(f) is None or abs(v - r[f]) >= .01:
                new[f] = v
        if {"fallback", "normalized"} & set(new) and r.get("price_source") != "person":
            new["price_source"] = "person"
        if "fallback" in new and r.get("price_note"):
            new["price_note"] = None  # it explained the old price
        if "fallback" in new and r.get("price_from"):
            new["price_from"] = None
        ops += [{"op": "amend", "target": "redemptions", "id": r["id"], "field": f, "value": v, "reason": "The person changed it on the report page."}
                for f, v in new.items()]
    return {"operations": ops, "not_found": unknown}


def trips(led, names, today):
    out, report, guess, prof = [], led["_meta"]["setup"]["report_currency"], lk.assumed(led), lk.profile(led)
    for r in led["redemptions"]:
        start, end = _date(r.get("starts_on")), _date(r.get("ends_on"))
        kind = r.get("kind")
        off = r["status"] != "booked"
        ahead = not off and (end or start) is not None and (end or start) > today
        cash = None if off or r.get("fallback") is None or _fx(r, report) is None else round((r["fallback"] - (r["fees"] or 0)) * _fx(r, report), 2)
        unit = next((a["unit"] for a in led["accounts"] if a["program"] == r["program"]), "points")
        paid = r.get("paid_with") or " + ".join(filter(None, [
            f"{r['points']:,} {names.program(r['program'])} {unit}" if r["points"] else "",
            f"{r['certificates']} × free night" if (r.get("certificates") or 0) > 1 else "free night" if r.get("certificates") else "",
            f"${r['wallet_credit']:,.0f} {names.program(r['program'])}" if r.get("wallet_credit") else ""])) or "—"
        when = ""
        if start and start == end:
            when = f"{start:%b} {start.day}, {start.year}"
        elif start and end:
            when = f"{start:%b} {start.day} – {'' if start.month == end.month else f'{end:%b} '}{end.day}, {end.year}"
        elif end:
            when = f"{'Checkout' if kind == 'hotel' else 'Arrival' if kind == 'flight' else 'Ends'} {end:%b} {end.day}, {end.year}"
        booked = _date(r["booked_on"])
        out.append({
            "id": r["id"], "key": trip_key(led, r), "year": booked.year, "month": f"{booked:%b %Y}", "sort": (end or start or booked).isoformat(),
            "travel": (end or start or booked).year, "name": names.clean(r.get("description") or "Trip"), "kind": kind,
            "nights": r.get("nights"), "guest": bool(r.get("for_guest")), "paidWith": names.clean(paid), "paid": names.clean(names.paid(r, paid)),
            "program": names.key(r["program"]), "points": r["points"], "certificates": r.get("certificates") or 0,
            "wallet": bool(r.get("wallet_credit")), "fallback": _amt(r, "fallback", report), "normalized": _amt(r, "normalized", report),
            "fees": _amt(r, "fees", report), "cost": _amt(r, "purchased_points_cost", report), "cash": cash, "ahead": ahead, "off": off,
            "when": when, "bookedApprox": bool(r.get("booked_approx")), "starts": r.get("starts_on"), "cabin": r.get("cabin"),
            "price": r.get("price_source"), "priceNote": names.clean(lk.plain_note(r.get("price_note"))), "priceFrom": r.get("price_from"), "priceWhy": lk.reason(led, r, prof),
            "assumed": guess[r["id"]][0].replace("_", " ") if r["id"] in guess and r.get("fallback") is not None else None,
            "assumedFrom": guess[r["id"]][1] if r["id"] in guess else None,
            "person": names.player.get(r["person"]) if r["person"] != names.owner else None})
    return sorted(out, key=lambda t: (t["year"], next(r["booked_on"] for r in led["redemptions"] if r["id"] == t["id"])))


def _fx(r, report):
    """The rate into the report currency; None when the amount is in another one and no rate is recorded."""
    return yir._fx(r, report)[0]


def _amt(r, key, report):
    fx = _fx(r, report)
    return None if r.get(key) is None or fx is None else round(r[key] * fx, 2)


# ---------------------------------------------------------------- cards

def card_records(led, catalog, names, accounts, txns, today, years, trip_rows):
    """One record per card, benefit and year: what it was worth, what was used, and what is left or lost."""
    rec = []
    lounge = led["_meta"]["settings"].get("lounge_visit_value")
    phone = led["_meta"]["settings"].get("phone_cover_value")
    lounge, phone = LOUNGE if lounge is None else lounge, PHONE if phone is None else phone
    cards = {c["id"]: c for c in led["cards"]}
    for year in years:
        res = crd.analyze(led, catalog, accounts, txns, today, year)
        for c in res["cards"]:
            cf = catalog["cards"].get(c.get("catalog_ref") or "") or {}
            card = cards[c["card"]]
            for b in c["benefits"]:
                if b.get("counted_on_card") or b["kind"] == "redemption_option":
                    continue
                per = [p for p in b["periods"] if p["in_year"]]
                used = b["year_to_date"]["used"]
                optional = b.get("cap_only") or b.get("event_like") or b.get("gated")
                closed = card.get("closed_on")
                per = [p for p in per if not closed or p["start"] <= closed]  # a card of `analyze` has this already; kept for a day in the future
                if (optional and used <= 0) or (not per and used <= 0):
                    continue
                face = used if optional else round(sum(p["allowance"] for p in per), 2)
                cur = next((p for p in per if p["current"]), None)
                known = [p for p in per if p["status"] not in ("unknown", "ask")]
                left = 0 if optional or not cur else (cur["remaining"] if cur["remaining"] is not None else cur["allowance"])
                lost = 0 if optional else round(sum(p["remaining"] or 0 for p in known if not p["current"]), 2)
                unsure = 0 if optional else round(sum(p["allowance"] for p in per if p not in known and not p["current"]), 2)
                family = (cf.get("rewards_program") or "").split("-")[0]
                in_trips = b["evidence"] == "wallet" and any(names.key(a["program"]) in names.fixed and
                                                             a["program"].startswith(family) for a in led["accounts"])
                share = (led["_meta"]["settings"].get("credit_values") or {}).get(f"{c['card']}/{b['benefit']}", 1)
                rec.append({"card": c["card"], "year": year, "name": b["name"], "counted": round(used * share, 2),
                            "note": f"In the result it counts at {share:.0%}, what you said it is worth to you." if share != 1 and used else "", "category": "Loyalty awards" if in_trips
                            else _category(b["benefit"].replace("-", " ") + " " + b["name"]),
                            "period": {"month": "Monthly", "quarter": "Quarterly", "half_year": "Every six months"}.get(b["period"], ""),
                            "face": max(face, used), "used": used, "open": left if cur else 0, "lost": lost, "unsure": unsure,
                            "until": cur["end"] if cur else None, "inTrips": bool(in_trips),
                            "seen": names.clean((fl.current(led, f"benefit:{c['card']}/{b['benefit']}/{year}", "missed_purchase") or {}).get("value") or "")})
        rec += _estimates(led, catalog, names, today, year, lounge, phone, txns)
        rec += _also(led, catalog, names, res["cards"], [r for r in rec if r["year"] == year], today, year, phone)
        rec += _awards(led, catalog, names, today, year, trip_rows)
    return _one_line(rec)


def _one_line(rec):
    """A benefit whose terms changed during the year is one line: months add up, a yearly amount is not doubled."""
    out = {}
    for r in rec:
        old = out.get((r["card"], r["year"], r["name"], bool(r.get("estimate")), bool(r.get("also"))))
        if not old:
            out[(r["card"], r["year"], r["name"], bool(r.get("estimate")), bool(r.get("also")))] = r
        elif r.get("estimate") or r["period"]:
            old["counted"] = round(old.get("counted", old["used"]) + r.get("counted", r["used"]), 2)
            for k in ("face", "used", "open", "lost", "unsure"):
                old[k] = round(old[k] + r[k], 2)
            old["until"] = r["until"] or old["until"]
            if r.get("note"):
                old["note"] = old["note"].replace(" each.", " each; ") + r["note"]
        else:
            used = round(old["used"] + r["used"], 2)
            out[(r["card"], r["year"], r["name"], False, False)] = {**r, "used": used, "counted": round(old["counted"] + r["counted"], 2), "open": max(0, round(r["face"] - used, 2)) if r["until"] else 0}
    return list(out.values())


def _with_start(led, card, txns):
    since = None if card.get("opened_on") or card.get("held_from") else lk.held_since(led, card, txns)
    return {**card, "held_from": since[0].isoformat()} if since else card


def _shut(card, today):
    return bool(card.get("closed_on")) and card["closed_on"] <= today.isoformat()


def _held(card, year, today):
    """The days of the year the card was held, up to today; None when it was not."""
    since = _date(card.get("opened_on") or card.get("held_from") or "") or dt.date(year, 1, 1)
    start, end = max(since, dt.date(year, 1, 1)), min(_date(card.get("closed_on") or "") or dt.date.max, dt.date(year, 12, 31))
    return (start, end) if start <= end and start <= today else None


def _gives(led, catalog, card, year, today, what):
    held = _held(card, year, today)
    return bool(held) and any((b.get("gives") or {}).get("what") == what and ff._active(b, min(held[1], today))
                              for b in (catalog["cards"].get(card.get("catalog_ref") or "") or {}).get("benefits", []))


def _estimates(led, catalog, names, today, year, lounge, phone, txns=()):
    """Lounge visits (guests included), lounge passes and phone cover: no money moved, so all are marked as estimates."""
    out, covers = [], {}
    cards = {c["id"]: c for c in led["cards"]}
    seen = {}
    for o in fl.active_observations(led):
        parts = o["subject"].split("/")
        if o["subject"].startswith("benefit:") and len(parts) == 3 and parts[2] == str(year) and parts[0][8:] in cards:
            if o["field"].endswith("_visits"):
                seen.setdefault((parts[0][8:], parts[1]), {})[o["field"]] = fl.current(led, o["subject"], o["field"])["value"]
            elif parts[1].startswith("phone") and o["field"] == "used" and fl.current(led, o["subject"], "used")["value"] is True:
                covers.setdefault(cards[parts[0][8:]].get("person"), set()).add(parts[0][8:])
    said = {o["subject"].split("/")[0][8:] for o in fl.active_observations(led) if re.fullmatch(rf"benefit:[^/]+/phone[^/]*/{year}", o["subject"]) and o["field"] == "used"}
    paid = lk.phone_bills(led, txns, year)
    for c in led["cards"]:  # the cover comes with paying the phone bill by the card, which its transactions show
        if (c.get("finance_link") or {}).get("account_id", "").split(":")[-1] in paid and c["id"] not in said and _gives(led, catalog, c, year, today, "phone"):
            covers.setdefault(c.get("person"), set()).add(c["id"])
    for c in led["cards"]:  # a card that gives a counted number of passes
        held = _held(c, year, today)
        for b in (catalog["cards"].get(c.get("catalog_ref") or "") or {}).get("benefits", []) if held else []:
            passes = (b.get("gives") or {}).get("passes")
            if not passes:
                continue
            quarters = [q for q in range(4) if held[0] <= ff.period_of("quarter", dt.date(year, q * 3 + 1, 1))[2] and dt.date(year, q * 3 + 1, 1) <= held[1]]
            went = sum(v for k in [k for k in seen if k[0] == c["id"]] for v in seen.pop(k).values())
            now = year == today.year and (today.month - 1) // 3 in quarters and not c.get("closed_on")
            total = passes * len(quarters)
            out.append({"card": c["id"], "year": year, "name": b["name"], "category": "Airport lounges", "estimate": True, "face": max(total, went) * lounge,
                        "used": went * lounge, "open": min(passes, max(total - went, 0)) * lounge if now else 0, "lost": 0, "unsure": 0,
                        "until": ff.period_of("quarter", today)[2].isoformat() if now else None, "period": "Quarterly", "inTrips": False,
                        "note": f"{went:g} visit{'s' * (went != 1)} on record of {total} passes, at an estimated ${lounge:g} each. {passes} passes come every quarter and expire at its end."})
    for (cid, _), visits in seen.items():
        own = sum(v for f, v in visits.items() if "guest" not in f)
        guests = sum(v for f, v in visits.items() if "guest" in f)
        if own + guests:
            out.append({"card": cid, "year": year, "name": "Airport lounges", "category": "Airport lounges", "estimate": True,
                        "face": (own + guests) * lounge, "used": (own + guests) * lounge, "open": 0, "lost": 0, "unsure": 0,
                        "until": None, "period": "", "inTrips": False,
                        "note": f"{own:g} visit{'s' * (own != 1)}" + (f" and {guests:g} guest{'s' * (guests != 1)}" if guests else "")
                                + f" at an estimated ${lounge:g} each."})
    for ids in covers.values():
        for cid in sorted(ids):
            out.append({"card": cid, "year": year, "name": "Phone protection", "category": "Phone protection", "estimate": True,
                        "face": round(phone / len(ids), 2), "used": round(phone / len(ids), 2), "open": 0, "lost": 0, "unsure": 0,
                        "until": None, "period": "", "inTrips": False,
                        "note": f"What the same cover would cost, an estimated ${phone:g} a year."})
    return out


def _also(led, catalog, names, analyzed, rec, today, year, phone):
    """What a card gives as well, not used this year: a credit that comes once in some years, a credit that opens only
    after more spending, lounge entry without a fixed number of visits, phone cover. It is shown, and its value is
    never added to the year's face value: nobody loses it by the end of the year."""
    out, cards = [], {c["id"]: c for c in led["cards"]}
    covered = {(cards[r["card"]].get("person")): names.card(cards[r["card"]]) for r in rec if r["category"] == "Phone protection"}
    for c in analyzed:
        held = _held(cards[c["card"]], year, today)
        if not held or _shut(cards[c["card"]], today) and cards[c["card"]]["closed_on"][:4] <= str(year):
            continue
        facts = (catalog["cards"].get(c.get("catalog_ref") or "") or {}).get("benefits", [])
        used = {b["benefit"]: b["year_to_date"]["used"] for b in c["benefits"]}
        mine = {r["category"] for r in rec if r["card"] == c["card"] and r.get("estimate")}

        def add(b, category, offer, note):
            out.append({"card": c["card"], "year": year, "name": b["name"], "category": category, "also": True, "offer": offer, "note": note,
                        "face": 0, "used": 0, "open": 0, "lost": 0, "unsure": 0, "until": None, "period": "", "inTrips": False})
        for b in facts:
            if not ff._active(b, min(held[1], today)) or used.get(b["id"], 0) > 0:
                continue
            what, passes = (b.get("gives") or {}).get("what"), (b.get("gives") or {}).get("passes")
            words = b["id"].replace("-", " ") + " " + b["name"]
            if what == "lounge" and not passes and "Airport lounges" not in mine:
                add(b, "Airport lounges", "Included", "Included with the card, with no fixed number of visits. No visit is on record this year.")
            elif what == "phone" and "Phone protection" not in mine:
                other = covered.get(cards[c["card"]].get("person"))
                add(b, "Phone protection", phone, f"The cover works when you pay the phone bill with this card. It covers {b['note'][0].lower() + b['note'][1:]}"
                    + (f" Your phone already has cover from {other}." if other else ""))
            elif b.get("every_years") and not _used_before(led, c["card"], b, year):
                add(b, _category(words), (b["amount"], b["every_years"]), f"Up to {{amount}} once every {b['every_years']} years. No use is on record.")
            elif b.get("requires") and b["requires"]["kind"] == "spend_threshold" and b.get("amount"):
                add(b, _category(words), b.get("annual_max") or b["amount"], f"Up to {{amount}} a year, only after {b['requires']['note'].rstrip('.')}. It counts here once you use it.")
    return out


def _used_before(led, cid, b, year):
    """A credit that comes once in some years, already used in one of the years before."""
    return any(o["subject"].startswith(f"benefit:{cid}/{b['id']}/") and o["field"] in ("credited", "used_amount") and o["value"]
               and year - b["every_years"] < int(o["as_of"][:4]) < year for o in fl.active_observations(led))


def _awards(led, catalog, names, today, year, trip_rows):
    """The free night or companion award a card gives every year after the first. The night with the lowest cost
    is taken as the one it paid for, so the card is never credited with more than it surely gave. Only trips of the card's own person count,
    and a stay paid with points and a free night together only where no stay was paid with free nights alone: each of its nights is worth the same."""
    owner = names.owner
    out, taken = [], set()
    for c in led["cards"]:
        cf = catalog["cards"].get(c.get("catalog_ref") or "")
        fees = [_date(x["date"]) for x in led["costs"] if x["kind"] == "annual_fee" and x.get("card") == c["id"] and
                x["date"].startswith(str(year))]
        since = _date(c.get("opened_on") or c.get("held_from") or "")
        if not cf or not fees or (since and (min(fees) - since).days < 300) or min(fees) > today:
            continue
        for cert in cf.get("certificates", []):
            if cert["trigger"] != "card_anniversary":
                continue
            program = names.key(cf["rewards_program"])
            who = names.player.get(c.get("person")) if c.get("person") != owner else None
            count = lambda t: t["nights"] if t["points"] else t["certificates"]  # noqa: E731
            fit = [t for t in trip_rows if t["program"] == program and t["person"] == who and t["certificates"] and (not t["points"] or (t["nights"] or 0) > t["certificates"])
                   and not t["off"] and t["year"] == year and t["cash"] is not None and t["id"] not in taken]
            fit = [t for t in fit if not t["points"]] or fit
            best = min(fit, key=lambda t: (max(0, t["cash"]) / count(t), t["sort"]), default=None)
            if best and best["certificates"] == 1:
                taken.add(best["id"])
            if not best and _shut(c, today):
                continue  # nobody knows whether the night was used before the card was closed, and it cannot be offered any more
            ends = min(fees) + dt.timedelta(days=365)
            out.append({"card": c["id"], "year": year, "name": cert["name"], "award": program,
                        "category": "Loyalty awards", "worth": cert.get("typical_points"),
                        "used": round(max(0, best["cash"]) / count(best), 2) if best else 0, "taken": bool(best),
                        "trip": best["key"] if best else None, "nights": count(best) if best else 0,
                        "face": 0, "open": 0, "lost": 0, "unsure": 0, "until": None if best else ends.isoformat(),
                        "period": "Every year", "inTrips": False,
                        "note": f"Matched to {best['name']}" + (", the lowest cost per eligible night." if len(fit) > 1 else ".")
                                if best else ""})
    return out


def own_cash(t):
    """What a trip adds to «Cash avoided»: without the nights that a card gave for its annual fee, which count as a benefit of that card."""
    return (t["cash"] or 0) - max(0, t["cash"] or 0) * t["byCard"]


def _by_card(trip_rows, records, names, led):
    """`byCard`: the share of a trip that cards' yearly awards paid for (one of two nights = .5), and `cardNames`, which cards."""
    cards = {c["id"]: c for c in led["cards"]}
    for t in trip_rows:
        gave = [r for r in records if r.get("award") and r["taken"] and r["trip"] == t["key"]]
        t["byCard"] = min(1, sum(1 / r["nights"] for r in gave))
        t["cardNames"] = [names.card(cards[r["card"]]) for r in gave]


def renewals(led, today):
    out = {}
    for c in led["cards"]:
        subj = f"card:{c['id']}"
        o = fl.current(led, subj, "next_annual_fee_date") or fl.current(led, subj, "estimated_next_annual_fee_date")
        day = _date(o["value"]) if o else None
        if not day:
            paid = [_date(x["date"]) for x in led["costs"] if x["kind"] == "annual_fee" and x.get("card") == c["id"]]
            if paid:
                last = max(paid)
                day = last.replace(year=last.year + 1, day=min(last.day, 28))
        if day and day >= today and not c.get("closed_on"):
            out[c["id"]] = day.isoformat()
    return out


def missed_candidates(led, catalog, accounts, txns, today, year):
    """Charges on other cards that name the merchant of a credit still unused: for the assistant to judge against
    the credit's terms, never counted by themselves. What holds is recorded as `missed_purchase`."""
    out = []
    of = {(c.get("finance_link") or {}).get("account_id"): c["id"] for c in led["cards"]}
    for c in crd.analyze(led, catalog, accounts, txns, today, year)["cards"]:
        cf = catalog["cards"].get(c.get("catalog_ref") or "") or {}
        facts = {b["id"]: b for b in cf.get("benefits", [])}
        for b in c["benefits"]:
            words = [w for w in (facts.get(b["benefit"], {}).get("match") or {}).get("keywords", []) if len(w) > 3 and w.upper() not in ("CREDIT", "HOTEL", "HOTELS")]
            open_periods = [p for p in b["periods"] if p["in_year"] and (p["used"] or 0) < p["allowance"]]
            if not words or not open_periods or b.get("gated"):
                continue
            rx = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.I)
            hits = [t for t in txns if of.get(t["account_id"], c["card"]) != c["card"] and t["kind"] == "purchase" and rx.search(t["description"])
                    and any(p["start"] <= t["date"] <= p["end"] for p in open_periods)]
            if hits:
                out.append({"card": c["card"], "benefit": b["benefit"], "terms": facts[b["benefit"]].get("qualifying"),
                            "charges": [{"date": t["date"], "amount": t["amount"], "text": t["description"][:60], "card": of[t["account_id"]]}
                                        for t in hits[:8]]})
    return out


# ---------------------------------------------------------------- money

def cash_back(led, names, txns, year, today):
    """Rewards that came as money: what the page of the program or the card says was redeemed in the year, else the
    credits the card itself received."""
    out, counted = [], set()

    def add(subject, name, links, wording=CASH_BACK):
        o = fl.current(led, subject, f"redeemed_value_{year}")
        value = o["value"] if o else round(sum(
            t["amount"] for t in txns if t["account_id"] in links and t["direction"] == "credit" and not t.get("pending")
            and t["date"].startswith(str(year)) and t["date"] <= today.isoformat() and t["kind"] != "refund"
            and wording.search(t["description"])), 2)
        if value:
            counted.update(links)
            out.append({"name": name, "amount": value})
    for a in led["accounts"]:
        if names.key(a["program"]) in names.cash:
            add(f"account:{a['id']}", names.program(a["program"]), {(c.get("finance_link") or {}).get("account_id") for c in led["cards"]
                if c["id"].startswith(a["id"].replace("-rewards", ""))} - {None})
    for c in led["cards"]:
        link = {(c.get("finance_link") or {}).get("account_id")} - {None}
        if not link & counted and (c.get("rewards") == "cashback" or not c.get("catalog_ref")):
            add(f"card:{c['id']}", names.card(c), link, CARD_CASH if c.get("rewards") == "cashback" else CASH_BACK)
    return out


def money(led, catalog, names, accounts, txns, today, year):
    cards = {c["id"]: c for c in led["cards"]}
    s = sp.summarize(led, catalog, accounts, txns, year, until=today)
    bought, other = [], []
    report = led["_meta"]["setup"]["report_currency"]
    points = {m["cost"]["id"]: m["entry"]["points"] for m in pf.purchases(led, txns, today)["matched"] if m["entry"]}
    for c in sorted(led["costs"], key=lambda c: c["date"]):
        if not c["date"].startswith(str(year)) or c["date"] > today.isoformat():
            continue
        amount = _amt(c, "amount", report)
        if amount is None:
            continue
        if c["kind"] == "annual_fee" and c.get("card"):
            continue  # counted for every year in build(), also where nothing else is on record
        elif c["kind"] == "points_purchase":
            d = _date(c["date"])
            who = c.get("person")
            what = names.clean(c.get("description") or "")
            short = names.program(c["program"]).split()[0] if c.get("program") else ""
            label = " · ".join(filter(None, [short, f"{d:%b} {d.day}", f"{points[c['id']]:,} points" if c["id"] in points else what if re.search(r"\d", what) and len(what) < 40 else ""]))
            bought.append({"label": label + (f", {names.player[who]}" if who in names.player and who != names.owner else ""),
                           "amount": amount})
        else:
            other.append({"label": names.clean(c.get("description") or c["kind"].replace("_", " ").capitalize()), "amount": amount})
    for r in led["redemptions"]:
        if r["status"] == "cancelled_with_fee" and r.get("cancellation_fee") and str(r.get("cancelled_on") or r["booked_on"])[:4] == str(year):
            other.append({"label": f"Cancelled: {names.clean(r.get('description') or 'trip')}", "amount": _amt(r, "cancellation_fee", report) or 0})
    spent = [{"card": x["card"], "segment": x["segment"], "amount": round(x["spend"] - x["excluded"], 2),
              "partial": x["coverage"] != "full"} for x in s["by_card"]
             if cards[x["card"]].get("rewards") != "cashback" and (x["spend"] or x["coverage"] != "none")]
    alone = []  # partners whose own file has no total, so that their part of the opportunity cost is missing
    for person in sorted(fl.by_file(led)):
        said = (fl.current(led, f"file:{person}", "taken") or {}).get("value") or {}
        spent += [{"card": person, "person": names.player[person], "segment": x["segment"], "amount": x["amount"], "partial": bool(x.get("partial"))}
                  for x in said.get("spending") or [] if x["year"] == year]
        if not said.get("spending"):
            alone.append(names.player[person])
    back = {c["nickname"] for c in led["cards"] if c.get("rewards") == "cashback"}
    notes = [n for n in s["notes"] if "no transactions supplied" not in n and n.split(": ")[0] not in back]
    return {"notes": [names.clean(n) for n in notes], "bought": bought, "other": other, "spend": spent, "notShared": alone,
            "excluded": [names.card(c) for c in led["cards"] if c.get("rewards") == "cashback"],
            "cashback": cash_back(led, names, txns, year, today)}


# ---------------------------------------------------------------- balances and deadlines

def balances(led, names, today, rates, catalog=None):
    """What the household holds, one row for each program: {rows, unread, unpriced, cash}. A row's `parts` say how much is whose and when
    it was read; `person` is set when the whole row belongs to one partner. unread: a program whose balance
    nobody has read is named, never left out silently; so is one that a partner's card earns in and their file does not have."""
    rows, unpriced, cash, unread = {}, [], [], []
    programs = (catalog or {}).get("programs", {})
    for a in bal.table(led, today)["accounts"]:
        k, who = names.key(a["program"]), names.player.get(a["person"]) if a["person"] not in (None, names.owner) else None
        name = names.of(names.program(a["program"]), a["person"])
        if a["balance"] is None and "balance" in ((programs.get(a["program"]) or {}).get("reads") or ("balance",)):
            unread.append({"program": k, "person": who})
        if not a["balance"]:
            continue
        if k in names.cash:
            cash.append(name)
            continue
        if rates(a["program"]) is None:
            unpriced.append(f"{name} {a['balance']:,.0f}")
            continue
        r = rows.setdefault(k, {"program": k, "amount": 0, "as_of": a["as_of"], "stale": False, "parts": {}})
        part = r["parts"].setdefault(who, {"person": who, "amount": 0, "as_of": a["as_of"]})
        for x in (r, part):
            x["amount"] = round(x["amount"] + a["balance"], 2)
            x["as_of"] = min(x["as_of"], a["as_of"])
        r["stale"] = r["stale"] or a["state"] == "stale"
    have = {(a["program"], a["person"]) for a in led["accounts"]}
    for c in led["cards"]:
        program = ((catalog or {}).get("cards", {}).get(c.get("catalog_ref") or "") or {}).get("rewards_program")
        if program and c.get("person") in fl.by_file(led) and not c.get("closed_on") and (program, c["person"]) not in have:
            have.add((program, c["person"]))
            unread.append({"program": names.key(program), "person": names.player.get(c["person"])})
    for r in rows.values():
        r["parts"] = sorted(r["parts"].values(), key=lambda p: p["person"] or "")
        r["person"] = r["parts"][0]["person"] if len(r["parts"]) == 1 else None
    for u in unread:
        if not u["person"] and u["program"] in rows:  # the row above it is the partner's
            u["person"] = "Player 1"
    return {"rows": list(rows.values()), "unread": unread, "unpriced": unpriced, "cash": cash}


def not_in_flow(led, names, years, rows, catalog):
    """[year, program, person] of every program whose points history nobody read, so that the chart cannot say what came in: named, never
    left out silently. An account counts as read for a year when its history reaches into that year or its sources are on record; a
    program that a card earned in, without an account here, was not read at all."""
    import progress as pg
    start = str(led["_meta"]["setup"].get("history_from") or f"{min(years)}-01-01")
    links, have, out = pg._links(led)[0], {(y, aid) for y, _, aid, _ in rows}, set()
    reached = {}
    for a in led["accounts"]:
        said = ((fl.current(led, f"file:{a['person']}", "taken") or {}).get("value") or {}) if a["person"] in fl.by_file(led) else None
        h = pg._history(links.get(a["id"], []), start) if said is None else (said.get("histories") or {}).get(a["id"]) or {}
        reached[a["id"]] = "0" if h.get("state") == "read" else str(h.get("from") or "9")[:4]

    def counts(program):
        return names.key(program) not in names.cash and "reads" not in ((catalog or {}).get("programs", {}).get(program) or {})
    for y in years:
        for a in led["accounts"]:
            if counts(a["program"]) and (y, a["id"]) not in have and reached[a["id"]] > str(y):
                out.add((y, names.key(a["program"]), names.player.get(a["person"]) if a["person"] != names.owner else None))
        known = {(a["program"], a["person"]) for a in led["accounts"]}
        for c in led["cards"]:
            program = ((catalog or {}).get("cards", {}).get(c.get("catalog_ref") or "") or {}).get("rewards_program")
            who = c.get("person") or names.owner
            if program and counts(program) and (program, who) not in known and str(c.get("opened_on") or "0")[:4] <= str(y) <= str(c.get("closed_on") or "9")[:4]:
                out.add((y, names.key(program), names.player.get(who) if who != names.owner else None))
    return [list(x) for x in sorted(out, key=str)]


def deadlines(led, names, today):
    """Everything with a date that is still unused: awards and passes, whole balances, and choices to make."""
    out, schedule = [], []
    acc = {a["id"]: a for a in led["accounts"]}
    label = {a["id"]: names.of(names.program(a["program"]), a["person"]) for a in led["accounts"]}

    def add(day, aid, what, action="Use"):
        d = _date(day)
        if d:
            out.append({"date": d.isoformat(), "account": aid, "program": label[aid], "key": names.key(acc[aid]["program"]), "what": what, "action": action})

    groups = {}
    for c in led["certificates"]:
        subj = f"certificate:{c['id']}"
        state = fl.current(led, subj, "state")
        if state and state["value"] in ("used", "expired"):
            continue
        exp = fl.current(led, subj, "expires_on")
        day = exp["value"] if exp else c.get("expires_on")
        if day and c["account"] in acc:
            groups.setdefault((day, c["account"], names.clean(c["type"])), []).append(c)
    for (day, aid, what), cs in groups.items():
        add(day, aid, f"{len(cs)} × {what}" if len(cs) > 1 else what)
    held = {(a, d) for d, a, _ in groups}
    for a in led["accounts"]:
        subj, fields = f"account:{a['id']}", {}
        for o in fl.active_observations(led):
            if o["subject"] == subj:
                fields[o["field"]] = o
        now = {f: fl.current(led, subj, f)["value"] for f in fields}
        for f, v in now.items():
            if WHOLE.search(f):
                n = now.get("balance")
                if _date(v) and n:
                    unit = a["unit"].lower() if a["unit"].lower() in ("points", "miles", "avios") else a["unit"]
                    add(v, a["id"], f"{n:,.0f} {unit}, your whole balance")
                continue
            choose = re.match(r"Choose by (\d{4}-\d\d-\d\d)\b", str(v))
            if choose:
                n = re.search(r"_(\d+)$", f)
                add(choose[1], a["id"], f"your {n[1]}-night award" if n else "your award", "Choose")
                continue
            m = DATED.match(f)
            if not m or not _date(v) or m[1].startswith(("status", "tier", "cash", "reserved", "selected")):
                continue
            stem = m[1]
            n = next((now[k] for k in (f"{stem}_count", f"{stem}s", f"{stem}_coupons", f"{stem}_balance", f"{stem}_available")
                      if isinstance(now.get(k), (int, float))), None)
            if n == 0 or (n is None and (a["id"], v) in held):
                continue
            words = re.sub(r"\bwifi\b", "Wi-Fi", stem.replace("_", " "))
            words = words[0].upper() + words[1:]
            if m[2] == "choice_due":
                add(v, a["id"], f"your {words[0].lower() + words[1:]} reward", "Choose")
            elif f"{stem}_balance" in now:
                add(v, a["id"], f"${n:,.0f} {words}")
            else:
                kind = " coupons" if f"{stem}_coupons" in now else "s" if n and n > 1 and not words.endswith("s") else ""
                add(v, a["id"], (f"{n:g} × {words}{kind}" if n and n > 1 else words))
        for f, v in now.items():  # a wallet whose money ends month by month
            m = re.fullmatch(r"cash_expiration_(20\d\d_\d\d)", f)
            left = now.get(f"cash_remaining_{m[1]}") if m else None
            if m and _date(v) and left:
                schedule.append({"date": v, "amount": left, "account": label[a["id"]]})
    out = [d for d in out if d["date"] >= today.isoformat()]
    unique = {(d["date"], d["account"], d["what"]): d for d in out}
    return sorted(unique.values(), key=lambda d: (d["date"], d["program"], d["what"])), sorted(schedule, key=lambda x: x["date"])


# ---------------------------------------------------------------- the whole

def _seller_question(t, led, names):
    """The seller's line often names the program («Hilton Honors by Points»); then only the account is left to ask."""
    text = f"{t.get('merchant') or ''} {t['description']}".lower()
    known = sorted({names.program(a["program"]) for a in led["accounts"]} | {p["name"] for p in names.programs.values()}, key=len, reverse=True)
    name = next((n for n in known if n.lower() in text), None)
    if name:
        return (f"{name} points were bought for ${t['amount']:,.2f} on {t['date']}, and the {name} history read here does not show them. "
                "Whose account got them?")
    return f"A points seller charged ${t['amount']:,.2f} on {t['date']}. Which program were the points for, and whose account got them?"


def cabins(led, names, trip_rows):
    """The cabins that rest on an assumption: one entry for each kind of flight, asked about one real trip with its prices.
    A question about all trips at once cannot be answered without remembering every one of them."""
    out, groups = [], {}
    raw = {r["id"]: r for r in led["redemptions"]}
    for t in trip_rows:
        if t["assumed"] and not t["off"]:
            groups.setdefault(lk.pattern(raw[t["id"]]), []).append(t)
    for ident, ts in groups.items():
        def gap(t):
            return (t["normalized"] or 0) - (lk.lower_price(raw[t["id"]]) or t["normalized"] or 0)
        mine = [t for t in ts if not t["guest"]] or ts
        t = max(mine, key=lambda t: (gap(t) > 0, t["sort"]))  # the latest one is the easiest to remember
        r, n = raw[t["id"]], len(ts)
        flown, count = r["cabin"].replace("_", " "), ts[0]["assumed"]
        kind = {"overnight": "overnight flights", "long_day": "long flights by day", "short": "short flights"}[lk.flight_kind(r)]
        because = (f"you take {flown} on {kind} with points, and you spend on comfort when you pay with money" if t["assumedFrom"] == "points"
                   else "no flight like this one paid with money was found")
        text = (f"{n} flight{'s' * (n != 1)} in {flown} on points ({kind}): the price without points is that of {count}, because {because}. That is an assumption.")
        low, high = lk.lower_price(r), r.get("normalized")
        prices = f" The {flown} seat{'s' if (r.get('fees') or 0) and '2 pax' in (r.get('description') or '') else ''} cost about ${high:,.0f}" if high else ""
        prices += f", a cheaper cabin about ${low:,.0f}." if high and low else "." if high else ""
        length = f"{r['hours']:g} hours, " + ("overnight" if r.get("overnight") else "by day")
        better = [c for c in reversed(lk.CABINS) if lk.CABINS.index(c) <= lk.CABINS.index(r["cabin"]) and c != "extra_legroom"]
        out.append({"kind": "cabin", "id": f"cabin:{ident}", "text": text, "find": None,
                    "ask": f"{t['name']}, {t['when'] or t['month']} ({length}): you flew {flown} with points.{prices} Without points, which cabin would you have bought?",
                    "why": f"The report counts {count} now, because {because}. Your answer is used for {'all ' + str(n) + ' flights' if n != 1 else 'this flight'} of this kind"
                           + (f" and moves the result by up to ${sum(map(gap, ts)):,.0f}." if sum(map(gap, ts)) else "."),
                    "options": [c.replace("_", " ").capitalize() for c in better], "worth": sum(map(gap, ts))})
    return out


def _date_words(day):
    d = _date(day)
    return f"{d:%b} {d.day}, {d.year}" if d else str(day)


def other_people(led, names, trip_rows, unread):
    """Everything the owner's own data shows about somebody else's points and cards. Each piece is in the report; the
    picture is not complete until that person connects their accounts, and that is what the one question asks for."""
    out, found = [], []
    for b in lk.bookings(led):
        if b["status"] == "other_account":
            found.append(f"{names.clean(b.get('name') or 'a booking')} paid with your card on {_date_words(b['charges'][0][:10])} but not in your own account there")
    for g in lk.nights_without_a_stay(led):
        text = f"{_date_words(g['from'])} to {_date_words(g['to'])} at {g['place']}: {g['nights']} night{'s' * (g['nights'] != 1)} without a hotel on record"
        found.append(text)
        out.append({"kind": "stay", "id": f"stay:{g['place'].lower()}:{g['from']}", "text": text + ".", "ask": None, "find": "stay"})
    people = lk.not_connected(led)
    if not people:
        if (trip_rows or lk.bookings(led)) and not fl.current(led, "question:others:search", "looked"):
            out.append({"kind": "others", "id": "others:search", "text": "Whether somebody else's points or cards paid for a part of these trips was not checked yet.", "ask": None, "find": "others"})
        elif found and len(led["people"]) == 1:
            out.append({"kind": "connect", "id": "connect:somebody", "text": f"Somebody else's account paid for a part of your travel: {'; '.join(found)}.", "find": None,
                        "ask": f"Somebody else's account seems to have paid for a part of your travel: {'; '.join(found[:4])}. Whose is it?",
                        "why": "If it belongs to your household, those trips belong in the report too.",
                        "options": ["My partner's: connect it", "My partner's: not now", "Friends or work: leave it out"], "worth": float("inf")})
    for p in people:
        who, traces = names.player[p["id"]], lk.traces(led, p["id"])
        trips_ = [t for t in trip_rows if t["person"] == who]
        lines = [f"{t['name']} ({t['when'] or t['month']})" for t in trips_] + [names.clean(x["text"]).rstrip(".") for x in traces] + found
        programs = sorted({names.program(x["program"]) for x in traces if x.get("program")} | {names.program(t["program"]) for t in trips_})
        out.insert(0, {"kind": "connect", "id": f"connect:{p['id']}", "find": None, "person": who, "programs": programs,
                       "text": f"{who} is not connected, so the report is incomplete. It has only what your own data shows: {'; '.join(lines) or 'nothing yet'}.",
                       "ask": f"Your own data shows a part of {who}'s points and trips: {'; '.join(lines[:4])}{f'; and {len(lines) - 4} more' if len(lines) > 4 else ''}. "
                              f"Do you want {who}'s part{' (' + ', '.join(programs) + ')' if programs else ''} in the report?",
                       "why": f"Without it {who}'s other trips, points and card fees are missing. {who} collects them on their own computer and sends you one file: programs, trips on "
                              "points and card benefits, never card transactions.",
                       "options": ["Yes, tell me what they have to do", "Later", "No, leave it out"], "worth": float("inf")})
    return out


def _fee_not_seen(led, c, today, txns, away):
    """The day a card's next yearly fee should have come and did not, though its transactions (or the partner's file) reach past that day."""
    paid = [_date(x["date"]) for x in led["costs"] if x["kind"] == "annual_fee" and x.get("card") == c["id"] and x["amount"]]
    if not paid or c.get("closed_on"):
        return None
    last = max(paid)
    due = last.replace(year=last.year + 1, day=min(last.day, 28))
    account = (c.get("finance_link") or {}).get("account_id")
    if c["person"] in away:
        seen = (fl.current(led, f"file:{c['person']}", "taken") or {}).get("as_of")
    else:
        seen = max((t["date"] for t in txns if account and t["account_id"] == account), default=None)
    return due if seen and _date(seen) >= due + dt.timedelta(days=14) else None


def _tiers_without_a_day(status, led, names):
    """Tiers on record, and not since when: a search in the program's history and the email answers it."""
    mine = {a["id"]: a for a in fl.read_here(led)["accounts"]}
    return [{"kind": "reached", "id": f"reached:{g['account']}:{re.sub(r'[^a-z0-9]+', '-', g['tier'].lower()).strip('-')}", "find": "reached", "ask": None,
             "text": f"{g['name']}, {g['tier']}: the day this status was reached is not on record."}
            for g in status["wins"] + status["held"] if g["account"] in mine and not (g["since"] or g["reached_by"])]


def missing(led, names, trip_rows, flow, bought, not_recorded, records, years, accounts, notes, more=(), today=None, txns=(), earns=None):
    """What the report still lacks, most useful first. `find` is the way to the answer and comes first; `ask` is the
    question for the person, only where nobody and nothing else can know it. `id` stays the same, so a search that found
    nothing (`looked`) and an answer «I don't know» are kept."""
    out, apart, here = [], lk.not_connected(led), fl.read_here(led)

    def add(kind, text, ident, ask=None, **k):
        out.append({"kind": kind, "text": text, "id": f"{kind}:{ident}", "ask": ask, **k})
    for p in bought["problems"]:
        e, t = p["entry"], p["charge"]
        if e:
            a = next(a for a in led["accounts"] if a["id"] == e["account"])
            name, ident = names.of(names.program(a["program"]), a["person"]), f"{a['id']}:{e['date']}:{e['points']}"
        if p["why"] == "not a cost yet":
            add("purchase", f"{e['points']:,} {name} points bought on {t['date']} for ${t['amount']:,.2f} are not recorded as a cost yet.",
                ident, find="propose")
        elif p["why"] == "price unknown":
            ask = f"What did the {e['points']:,} {name} points bought on {e['date']} cost?"
            add("purchase", ask, ident, ask, find="purchase", worth=e["points"] / 100, options=["Nothing, they were a gift"],
                why="Without the price the points look free in the report. A rough amount is enough.")
        else:
            ask = _seller_question(t, led, names)
            somebody = [names.player[p["id"]] for p in apart]
            add("purchase", ask if not apart else ask.replace("Whose account got them?", f"Probably {' or '.join(somebody)}.").replace(
                "and whose account got them?", f"and did {' or '.join(somebody)} get them?"), f"charge:{t['id']}", None if apart else ask, find="purchase",
                options=["My own account", "My partner's account", "Somebody else's account"], worth=t["amount"],
                why=f"The report counts ${t['amount']:,.2f} as a cost only when it knows which points it bought.")
    for t in not_recorded:
        line = f"{names.of(names.program(t['program']), t['person'])}: {t['points']:,} points spent on {t['date']} ({names.clean(t['text'])[:60]})"
        add("trip", f"{line} are not recorded as a trip.", f"{t['account']}:{t['date']}:{t['points']}",
            f"{line}: what was it, and for which dates?", find="trip", worth=t["points"] / 100,
            options=["A flight", "A hotel", "Not a trip"], why=f"At a cent a point these points are worth about ${t['points'] / 100:,.0f}, and now they count as nothing.")
    for r in pf.certificate_dates(led):
        add("booked", f"{names.clean(r.get('description') or 'A free night')}: its booking date, {_date_words(r['booked_on'])}, is the date of the free night in the "
            "program history and may be the day the award was given, so the trip may stand in the wrong year.", r["id"], find="booked")
    away = {r["id"] for r in led["redemptions"] if r["person"] in fl.by_file(led)}
    priced = {p["trip"]: p for p in lk.prices(led, today)["trips"]}
    paid = lk.charges(led, txns, today)  # also when every trip has its price: a price set before they are read may be of the wrong level
    if lk.by_others(led, txns, today):
        add("paid", "Trips paid with somebody else's card are still recorded as the person's own.", "others-card", find="propose")
    if any(lk.LOW_COST.search(c["merchant"]) for c in paid if c["kind"] == "flight"):
        add("paid", "Flights with low-cost airlines are not recorded yet.", "low-cost", find="propose")
    if paid:
        add("paid", f"{len(paid)} hotel and flight charge{'s are' if len(paid) != 1 else ' is'} not looked up, so what you usually book with money is known only in part.",
            "trips", find="paid", sites=lk.booking_sites(paid))
    lost = lk.not_found(led)
    for name, rows in lk.large_lost(lost).items():  # too large to leave as a line in a list: the person knows what it was
        text = [f"${float(c.split()[1]):,.2f} on {_date_words(c[:10])}" for c in rows]
        text = " and ".join(filter(None, [", ".join(text[:-1]), text[-1]]))
        work = lk.on_business(led, txns, rows)
        others = ["For an employee or the business", "My own trip", "For my partner or family"] if work else ["My own trip", "For my partner or family", "For friends or work"]
        add("lost", f"{names.clean(name)}: {text}{', with a business card' if work else ''}, and no trip was found behind it.", re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
            f"You paid {names.clean(name)} {text}{' with a business card' if work else ''}. No email, calendar entry or bookings page of yours says what it was. {'Was it for an employee?' if work else 'What was it?'}",
            options=[*others, "Not a trip"], worth=sum(float(c.split()[1]) for c in rows) / 100,
            why="It is a large payment. If it was a trip, it shows what you book with your own money; if somebody else travelled, it must not.")
        lost = [b for b in lost if b.get("name") != name]
    if lost:
        what = ", ".join(sorted({names.clean(b.get("name") or b["charges"][0]) for b in lost}))
        add("paid", f"The trip behind these charges was not found: {what}. They are left out of what you usually book.", "not-found")
    out += other_people(led, names, trip_rows, paid) + cabins(led, names, trip_rows)
    for t in trip_rows:
        if not t["off"] and t["cash"] is not None and priced.get(t["id"], {}).get("do") == "look_up":
            p = priced[t["id"]]
            add("price", f"{t['name']} ({t['month']}): the flights you paid for show {p['cabin'].replace('_', ' ')}, and its price without points is of another cabin.",
                t["id"], find="price", price={k: v for k, v in p.items() if k not in ("trip", "description")})
        if not t["off"] and t["cash"] is None and t["id"] in away:
            add("price", f"{t['name']} ({t['month']}): {t['person']}'s file has no price without points for it.", t["id"])
        elif not t["off"] and t["cash"] is None:
            p = priced.get(t["id"], {})
            add("price", f"{t['name']} ({t['month']}): the price without points is not found yet.", t["id"], find="price", price={k: v for k, v in p.items() if k not in ("trip", "description")})
    for c in led["costs"]:
        if _fx(c, led["_meta"]["setup"]["report_currency"]) is None:
            add("rate", f"A cost of {c['amount']:,.2f} {c['currency']} on {c['date']} needs an exchange rate and is not counted yet.", c["id"])
    out += more
    if flow["unsorted"]:
        n = len(flow["unsorted"])
        add("source", f"{n} row{'s' * (n != 1)} of points without a clear source.", "unsorted", find="sources")
    for w in flow["without"]:
        a = next(a for a in led["accounts"] if a["id"] == w["account"])
        if names.key(a["program"]) not in names.cash:
            add("source", f"{names.of(names.program(a['program']), a['person'])} {w['year']}: only totals are on record, not where the points came from.",
                f"{a['id']}:{w['year']}", find="sources" if a["id"] in {x["id"] for x in here["accounts"]} else None)
    for c in pf.no_welcome(here, flow, earns or {}, today or dt.date.today()):
        add("welcome", f"{names.card(c)}: opened {_date_words(c['opened_on'])}, and no welcome bonus is on record. It may be missing, or counted as spending.", c["id"], find="welcome")
    for y in years:
        for c in here["cards"]:
            unsure = sorted({r["name"] for r in records if r["card"] == c["id"] and r["year"] == y and r["unsure"]})
            if unsure:
                few = ", ".join(unsure[:5]) + (f" and {len(unsure) - 5} more" if len(unsure) > 5 else "")
                add("credit", f"{y}, {names.card(c)}: it is not known how much of these credits was used: {few}.", f"{c['id']}:{y}",
                    find="credit")
    for c in led["cards"]:
        due = _fee_not_seen(led, c, today, txns, fl.by_file(led))
        if due:
            whose = f"{names.player[c['person']]}'s card" if c["person"] in fl.by_file(led) else "card"
            add("closed", f"{names.card(c)}: the yearly fee expected about {_date_words(due.isoformat())} is not on record. The card may be closed.", f"{c['id']}:{due.year}",
                f"{names.card(c)}: no yearly fee came about {_date_words(due.isoformat())}. Is this {whose} closed?", options=["Yes, it is closed", "No, it is still open"],
                worth=100, why="A closed card has no credits left to use and no next fee.", find=None if c["person"] in fl.by_file(led) else "closed")
    for c in here["cards"]:
        if not c.get("catalog_ref") and c.get("rewards") != "cashback":
            add("card", f"{names.card(c)}: this card's credits are not in the catalog.", c["id"])
        if (c.get("finance_link") or {}).get("account_id") not in accounts and c.get("rewards") != "cashback":
            add("spend", f"{names.card(c)}: no transactions, so its spending is not counted.", c["id"])
    for n in notes:
        add("spend", n, "note")
    for person in sorted(fl.by_file(led)):
        who, o = names.player[person], fl.current(led, f"file:{person}", "taken")
        said = (o or {}).get("value") or {}
        add("file", f"{who}'s part comes from their own file{' of ' + _date_words(o['as_of']) if o else ''}. It holds no card transactions, so {who}'s own cash back is not added."
            + ("" if said.get("spending") else f" {who} chose not to share a total of their spending, so their opportunity cost is not included." if said.get("spending_shared") is False
               else f" It has no total of {who}'s spending, so their opportunity cost is not included.") + (f" Not read there: {'; '.join(names.clean(x) for x in said['not_read'])}." if said.get("not_read") else "")
            + (f" Price not known: {'; '.join(said['price_unknown'])}." if said.get("price_unknown") else "")
            + (f" Your own data shows more than the file has: {'; '.join(names.clean(x) for x in said['absent'])}. The file is probably incomplete; ask {who} for a newer one." if said.get("absent") else ""), person)
    for r, x in lk.twice(led):
        what = f"{names.clean(r.get('description') or 'A trip')}, {_date_words(r.get('starts_on') or r['booked_on'])}"
        who, other = names.player[r["person"]], names.player[x["person"]]
        add("twice", f"{what}: {r['points']:,} {names.program(r['program'])} points are on record both for {other} and in {who}'s file.", r["id"],
            f"{what}: {r['points']:,} {names.program(r['program'])} points were spent by {other} and also by {who}. Was it one booking or two?",
            options=["One booking", "Two bookings"], worth=max(r["points"] / 100, 1), why="The report counts both now. One booking must count once.")

    obs = fl.active_observations(led)

    def settled(m):  # answered in words, not «I don't know»: nothing is missing any more
        answer = fl.current(led, f"question:{m['id']}", "answer", obs)
        return m["kind"] != "connect" and answer and str(answer["value"]).strip().lower() != "unknown"
    return [m for m in out if not settled(m)]


def not_on_the_cards_page(led, catalog, names, txns, today, years):
    """What the card's own page does not say and has to be found elsewhere: lounge visits, phone cover, how long a card
    is held, whose spending it is, and a card that no sign-in has shown."""
    everybody, led = led, fl.read_here(led)
    out, cards = [], {c["id"]: c for c in led["cards"]}
    seen = {}
    for o in fl.active_observations(led):
        parts = o["subject"].split("/")
        if o["subject"].startswith("benefit:") and len(parts) == 3 and parts[0][8:] in cards:
            if o["field"].endswith("_visits"):
                seen.setdefault((parts[2], "lounge"), set()).add(parts[0][8:])
            elif parts[1].startswith("phone") and o["field"] == "used":
                same = {parts[0][8:]} if o["value"] is not True else {c["id"] for c in led["cards"] if c["person"] == cards[parts[0][8:]]["person"]}
                seen.setdefault((parts[2], "phone"), set()).update(same)  # one phone needs one cover

    saved = {(c.get("finance_link") or {}).get("account_id") for c in led["cards"]} & {t["account_id"] for t in txns}
    for c in led["cards"]:  # its transactions show whether a phone bill was paid with it
        if (c.get("finance_link") or {}).get("account_id") in saved:
            for y in years:
                seen.setdefault((str(y), "phone"), set()).add(c["id"])

    def add(kind, ids, text, year="", find=None, **k):
        out.append({"kind": kind, "id": f"{kind}:{year}{':' if year else ''}{'+'.join(sorted(ids))}", "text": text, "ask": None, "find": find or kind, **k})

    def called(ids):
        return ", ".join(names.card(cards[i]) for i in ids)
    for y in years:
        for what, text in (("lounge", "{y}: lounge visits with {c} are not on record."),
                           ("phone", "{y}: it is not known whether a phone bill was paid with {c}.")):
            ids = [c["id"] for c in led["cards"] if c["id"] not in seen.get((str(y), what), ()) and _gives(led, catalog, c, y, today, what)]
            if ids:
                add(what, ids, text.format(y=y, c=called(ids)), y)
    for c in led["cards"]:  # a card that pays money: its yearly summary, else its transactions
        if c.get("rewards") == "cashback" or not c.get("catalog_ref"):
            for y in years:
                if (c.get("finance_link") or {}).get("account_id") not in saved and not fl.current(led, f"card:{c['id']}", f"redeemed_value_{y}"):
                    add("cash_back", [c["id"]], f"{y}: the cash back taken from {names.card(c)} is not on record.", y)
    ids = [c["id"] for c in led["cards"] if c.get("catalog_ref") and not c.get("opened_on") and not c.get("held_from")]
    if ids:
        add("held", ids, f"Since when these cards are held is not on record, so a full year of credits is assumed: {called(ids)}.")
    ids = lk.payer_unknown(led, txns)
    if ids:
        ask = f"Does anybody else pay with one of these cards: an authorized user, an employee, or somebody in the family you gave the card to? {called(ids)}"
        add("who_pays", ids, f"It is not known whether somebody else pays with these cards too: {called(ids)}. Their trips are counted as the person's own.",
            ask=ask, worth=20, options=["No, only me", "Yes"], why="Trips somebody else paid for would change what the report takes for your usual hotels and cabins.")
    ids = [c["id"] for c in led["cards"] if not c.get("catalog_ref") and not c.get("segment")]
    if ids:
        add("segment", ids, f"Personal or business is not on record, so personal is assumed: {called(ids)}.")
    for op in pf.missing_fees(led, txns, today):
        add("fee", [op["card"], op["date"]], f"{names.card(cards[op['card']])}: a fee of {op['amount']:,.2f} {op['currency']} on {op['date']} is not recorded yet.", find="propose")
    for h in lk.short_histories(led):
        name = names.of(names.program(h["program"]), h["person"])
        out.append({"kind": "older", "id": f"older:{h['account']}:{h['from']}", "find": "older",
                    "text": f"{name}: the site shows nothing before {h['shown_from']}. Points and trips from {h['from']} until then are on record only where another source shows them.",
                    "ask": None})  # «did you use them, and for what?» asks to remember a year; what the search did not find stays named
    for g in lk.gifts(led):
        add("gift", [g["account"], g["date"]], f"{names.of(names.program(g['program']), g['person'])}: {g['nights']} free night{'s' * (g['nights'] != 1)} given to somebody else on "
            f"{g['date']}. The stay is not on record.")
    for r in lk.one_date(led):
        add("one_date", [r["id"]], f"{names.clean(r.get('description') or 'A trip')}: its price comes from one single later date, which may be unusual.", find="one_date")
    for b in lk.without_room_price(led):
        add("bill", [b["id"]], f"{names.clean(b['name'])}, {b['starts_on']}: only what the card paid at the hotel is known, not the price of the room. The stay is not used to compare prices.")
    for b in lk.unexplained(everybody):
        stay = f"{names.clean(b['name'])}, {b['starts_on']} to {b['ends_on']}"
        add("stay", [b["id"]], f"{stay}: the stay is proven, but no payment and no points for it are on record.", find="stay")
        if not lk.not_connected(led):  # else connecting that person answers it
            out[-1].update(ask=f"{stay}: no card and no program of yours paid for this stay. Who paid for it?", worth=200 * (b.get("nights") or 1),
                           options=["My partner's points", "My points, in an account you have not seen", "Friends or work"],
                           why="The stay is proven, but the report counts it only when it is known whose points it took.")
    for x in lk.companies(led, catalog, txns):
        add("joined", [x["program"], x["person"]], f"{names.of(names.program(x['program']), x['person'])}: paid or seen in {x['seen'][:7]}, and it is not known whether there is an account with a status.")
    for h in lk.hidden_cards(led, today):
        add("hidden_card", [h["account"], h["from"]], f"{names.of(names.program(h['program']), h['person'])} got {h['points']:,} points about the {h['day']}th of the month, "
            f"from {h['from']} to {h['to']}, from a card that is not in this report.", program=h["program"])
    return out


def build(led, catalog, today, accounts=None, txns=None):
    led = fl.without_unused(led)
    accounts, txns = accounts or {}, [t for t in txns or [] if t["date"] <= today.isoformat()]
    led = fl.with_closed({**led, "cards": [_with_start(led, c, txns) for c in led["cards"]]}, txns)
    names = Names(led, catalog)
    views, rates = valuations(names)
    trip_rows = trips(led, names, today)
    segments = {c["id"]: sp.card_segment(c, catalog) for c in led["cards"]}
    earns = {c["id"]: (catalog["cards"].get(c.get("catalog_ref") or "") or {}).get("rewards_program") for c in led["cards"]}
    flow = pf.flow(led, today, None, tuple(p for p in names.accounts if names.key(p) in names.cash), segments, txns, earns)
    first = str(led["_meta"]["setup"].get("history_from") or "")[:4]  # a statement may reach a few days into the year before
    covered = {int(t["date"][:4]) for t in txns if t["kind"] == "purchase" and t["date"][:4] >= first}
    result_years = sorted(y for y in covered | {t["year"] for t in trip_rows} if y <= today.year) or [today.year]
    fees = {}
    for c in led["costs"]:
        amount = _amt(c, "amount", led["_meta"]["setup"]["report_currency"])
        if c["kind"] == "annual_fee" and c.get("card") and amount is not None and c["date"] <= today.isoformat():
            year = fees.setdefault(c["date"][:4], {})
            year[c["card"]] = round(year.get(c["card"], 0) + amount, 2)
    years = sorted(set(result_years) | {r[0] for r in flow["rows"]} | {int(y) for y in fees} | {today.year})
    records = card_records(led, catalog, names, accounts, txns, today, result_years, trip_rows)
    _by_card(trip_rows, records, names, led)
    prog_of = {a["id"]: names.key(a["program"]) for a in led["accounts"]}
    rows = {}
    for y, source, aid, points in flow["rows"]:
        key = (y, source, prog_of[aid])
        rows[key] = rows.get(key, 0) + points

    theirs = {a["id"] for a in led["accounts"] if a["person"] in fl.by_file(led)}  # their history is not here to look into
    asked = {**flow, **{k: [x for x in flow[k] if x["account"] not in theirs] for k in ("unsorted", "without")}}
    unseen = not_in_flow(led, names, years, flow["rows"], catalog)

    def spend_in(card, start, end):
        link = (card.get("finance_link") or {}).get("account_id")
        if link not in accounts:
            return None
        lo, hi = start.isoformat(), min(end, today).isoformat()
        return round(sum((t["amount"] if t["direction"] == "debit" and t["kind"] == "purchase" else -t["amount"]
                          if t["direction"] == "credit" and t["kind"] == "refund" else 0)
                         for t in txns if t["account_id"] == link and lo <= t["date"] <= hi and not t.get("pending")), 2)
    dates, schedule = deadlines(led, names, today)
    held = balances(led, names, today, rates, catalog)
    bought = pf.purchases(led, txns, today)
    not_recorded = pf.missing_trips(led, today)
    status = sg.compute(led, catalog, today, spend_in, names.of, renewals(led, today), names.cards)
    used = {names.key(g["program"]) for group in status.values() for g in group} | {r["program"] for r in held["rows"] + held["unread"]} | {k[2] for k in rows} | {x[1] for x in unseen} | {t["program"] for t in trip_rows} | \
        {r["award"] for r in records if r.get("award")} | {d["key"] for d in dates}
    book = {}
    for i, p in enumerate(sorted(used)):
        fact = names.programs.get(p) or names.fixed.get(p) or {}
        name = names.program(p)
        book[p] = {"name": name, "label": names.label(p), "color": fact.get("color") or PALETTE[i % len(PALETTE)],
                   "ground": (catalog["pictures"].get("grounds") or {}).get(p), "named": p in (catalog["pictures"].get("named") or ()), "rates": rates(p),
                   "initials": (re.findall(r"[A-Za-z]{2}", name.replace("World of ", "")) or ["?"])[0]}  # «Ac», «Ae», «Al»: first letters alone would all read AA
        if p in names.fixed:
            book[p]["money"] = True
    rate = led["_meta"]["settings"].get("foregone_cashback_rate")
    for group in status.values():
        for g in group:
            g["program"] = names.key(g["program"])
            g["name"], g["sub"] = names.clean(g["name"]), names.clean(g.get("sub") or "")
            g["notes"] = [names.clean(n) for n in g["notes"]]
            g["basis"] = re.sub(r"\d{6,}", "…", names.clean(g.get("basis") or ""))
    by_year = {str(y): money(led, catalog, names, accounts, txns, today, y) for y in result_years}
    notes = [n for m in by_year.values() for n in m.pop("notes")]
    for y, m in by_year.items():
        m["fees"] = fees.get(y, {})
    return {
        "as_of": today.isoformat(), "version": led.get("version"),
        "currency": led["_meta"]["setup"]["report_currency"], "players": len(names.player), "years": years,
        "resultYears": result_years, "valuations": views, "valuationsChecked": names.v.get("checked_on"), "programs": book,
        "rate": RATE if rate is None else rate, "money": by_year, "fees": fees,
        "cards": [{"id": c["id"], "name": names.card(c), "person": names.player.get(c.get("person")) if c.get("person") != names.owner else None,
                   "closed": _shut(c, today), "segment": segments[c["id"]], "picture": c.get("catalog_ref") or c["id"]} for c in led["cards"]],
        "renewals": renewals(led, today), "records": records, "trips": trip_rows, "balances": held,
        "sources": {k: {"name": n, "color": c} for k, (n, c) in pf.SOURCES.items()},
        "flow": [[y, s, p, n] for (y, s, p), n in sorted(rows.items())], "flowMissing": unseen, "status": status, "deadlines": dates, "schedule": schedule,
        "incomplete": [p for p in names.player.values() if p in {names.player[x["id"]] for x in lk.not_connected(led)}],
        "missing": missing(led, names, trip_rows, asked, bought, not_recorded, records, result_years, accounts, notes,
                           not_on_the_cards_page(led, catalog, names, txns, today, result_years) + _tiers_without_a_day(status, led, names), today, txns, earns)}


def results(d, year, rate=None, business=True):
    """The lines of «Financial results» for one year; the page computes the same from the same data."""
    m = d["money"][str(year)]
    ts = [t for t in d["trips"] if t["year"] == year and not t["off"]]
    recs = [r for r in d["records"] if r["year"] == year]
    line = {"trips": round(sum(own_cash(t) for t in ts), 2), "unknown": sum(t["cash"] is None for t in ts),
            "credits": round(sum(r.get("counted", r["used"]) for r in recs if not r["inTrips"]), 2), "cashback": round(sum(x["amount"] for x in m["cashback"]), 2)}
    line["income"] = round(line["trips"] + line["credits"] + line["cashback"], 2)
    line["purchases"] = round(sum(x["amount"] for x in m["bought"]), 2)
    line["fees"] = round(sum(m["fees"].values()), 2)
    line["other"] = round(sum(x["amount"] for x in m["other"]), 2)
    base = sum(x["amount"] for x in m["spend"] if business or x["segment"] != "business")
    line["opportunity"] = round(base * (d["rate"] if rate is None else rate), 2)
    line["expenses"] = round(line["purchases"] + line["fees"] + line["other"] + line["opportunity"], 2)
    line["profit"] = round(line["income"] - line["expenses"], 2)
    line["card_used"] = round(sum(r["used"] for r in recs), 2)
    return line


def load(ledger_path, today, facts=None, transactions=None, missed=False):
    """The ledger with its card archives, ready for build()."""
    import cardstore
    led = fl.load(ledger_path)
    paths = cardstore.local_inputs(led, ledger_path, transactions or [])
    accounts, txns = crd.load_txns(paths) if paths else ({}, [])
    catalog = ff.load_catalog(facts)
    if missed:
        return missed_candidates(led, catalog, accounts, txns, today, today.year)
    return build(led, catalog, today, accounts, txns)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--transactions", nargs="*", default=[])
    ap.add_argument("--today")
    ap.add_argument("--facts")
    ap.add_argument("--missed", action="store_true", help="only: charges that may have fitted an unused credit")
    ap.add_argument("--prices", metavar="FILE", help="only: the ledger operations for trip prices changed on the page; - reads them from the input")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    try:
        if a.prices:
            text = sys.stdin.read() if a.prices == "-" else Path(a.prices).read_text(encoding="utf-8")
            found = changed_prices(fl.load(a.ledger), text)
            if found["not_found"]:
                print(f"Not in this ledger, or without a currency rate: {', '.join(found['not_found'])}. Ask the person which trips these are.", file=sys.stderr)
            print(json.dumps(found["operations"], indent=1, ensure_ascii=False))
            return
        d = load(a.ledger, today, a.facts, a.transactions, a.missed)
    except fl.LedgerError as e:
        print(json.dumps({"refused": str(e)}))
        sys.exit(2)
    if a.missed:
        print(json.dumps(d, indent=1, ensure_ascii=False))
        return
    d["results"] = {str(y): results(d, y) for y in d["resultYears"]}
    print(json.dumps(d, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
