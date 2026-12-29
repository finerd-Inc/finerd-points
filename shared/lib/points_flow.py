#!/usr/bin/env python3
"""Where points came from, and whether every bought point is a cost (Python 3.9+, standard library only).

Usage:
  points_flow.py --ledger <folder>/ledger.json            what each program's points came from, as JSON
  points_flow.py --ledger <folder>/ledger.json propose    ledger steps for bought points, annual fees and
                                                          trips on record that the ledger does not hold yet

Every row of a program's history that adds points gets one source, from its own wording. Points moved in from
another account are not new points: only what arrived on top of the transfer is (a transfer bonus). A row whose
wording says nothing is listed as «Not sorted yet», never guessed. Where a program shows only yearly totals by
source, record them as observations on the account, field earned_<year>_<source> (for example
earned_2026_business_spend), with the page's own words for that number as `note`; they replace the rows of that
account and year. A total whose sources are not shown is earned_<year>_total: what no source explains stands in
the report as «Source not read», never as spending.
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpledger as fl  # noqa: E402

SOURCES = {  # id: (name on the page, colour)
    "personal_spend": ("Personal spend", "#fa8076"), "signup_bonus": ("Sign-up bonus", "#639dfa"),
    "transfer_bonus": ("Transfer bonus", "#52c5e1"), "stays": ("Stays / flights", "#bb9af5"),
    "partners": ("Partners & promotions", "#45cdbc"), "adjustments": ("Adjustments", "#8d9ba4"),
    "purchased": ("Purchased points", "#ff9764"), "business_spend": ("Business spend", "#61cc80"),
    "business_signup_bonus": ("Business sign-up bonus", "#ffca54"), "brand_spend": ("Brand spend", "#e68ed8"),
    "annual_grant": ("Annual grant", "#fa8076"), "milestones": ("Milestones", "#639dfa"),
    "unsorted": ("Not sorted yet", "#8d9ba4"), "unknown": ("Source not read", "#8d9ba4"),
}
I = re.I  # noqa: E741
NOT_EARNED = re.compile(r"\b(redemption|redeem(ed)?|reward (night|travel)|award (travel|ticket|flight|booking|night)|"
                        r"refund|reinstat|re-?deposit|reversal|reversed|rollback|cancel|expir|pool(ed|ing)|gift(ed)? (to|from)|balance)", I)
MOVED = re.compile(r"\b(transfer(red)?|exchange rewards|converted from|conversion|(moved|received) (avios|points|miles)\b.{0,30} from|"
                   r"(avios|qatar|british airways|iberia|finnair|aer lingus) exchange)\b", I)
FROM_BANK = re.compile(r"\b(membership rewards?|ultimate rewards|thank ?you (points|rewards)|bilt\b.{0,20}\b(accrual|exchange))\b", I)
BANKS = ("amex-membership-rewards", "chase-ultimate-rewards", "bilt-rewards", "capital-one", "citi-thankyou", "wells-fargo-rewards")
RATE = re.compile(r"\b\d(\.\d+)?x\b", I)  # «2X Points on All Transactions»: a card purchase, whoever the shop is
WALLET = re.compile(r"\b(earn|annual|welcome|redemption|reversal|refund)\b.{0,40}\bcash\b|\bcash (redemption|reversal|welcome)\b", I)
PORTAL = re.compile(r"\b(travel|portal|itinerary|booking|trip)\b", I)
BOUGHT = re.compile(r"points\.com|by ?poin|\b(buy|bought|purchas\w+)\b.{0,20}\b(points|miles|avios)\b|"
                    r"\b(points|miles|avios) (purchase|bought)\b", I)
WELCOME = re.compile(r"welcome|sign-?up|new (card|account)|intro\w* (bonus|offer)|card ?member (bonus|offer)", I)
BUSINESS = re.compile(r"\b(business|biz|ink)\b", I)
HOTEL = re.compile(r"\b(hotels?|inn|resort|suites|stay|nights?)\b", I)
CARD = re.compile(r"\b(card|visa|mastercard|spend|purchases?|everyday)\b", I)
RULES = [  # first match wins; purchase, welcome and card spend are decided before these
    ("annual_grant", re.compile(r"anniversary|annual (grant|bonus|points)", I)),
    ("milestones", re.compile(r"milestone", I)),
    ("adjustments", re.compile(r"adjust|correction|goodwill|courtesy|apolog", I)),
    ("stays", re.compile(r"(?i:\b(stay|nights?|flight|flown|segment|rental)\b)|\b[A-Z]{3} ?[-–] ?[A-Z]{3}\b|"
                         r"\b[A-Z]{2} ?\d{2,4}\b")),
    ("partners", re.compile(r"rakuten|point interest|bonus|promo|offer|partner|shopping|dining|lyft|uber|rideshare|survey|rental car|"
                            r"advertis|bilt|quest|challenge|more rewards|duty free|car hire|europcar|hertz|avis|sixt", I)),
]
SELLER = re.compile(r"by ?poin|points\.com|buy ?(points|miles|avios)", I)  # how a points seller appears on a card
TYPED = {"flight": "stays", "rental": "stays", "purchase": "purchased"}  # history rows that say what they are
# How banks write the airline or hotel on the other side, where that is not the program's own name: Amex says «AIR FRANCE» for Flying Blue.
COMPANY = {"flying-blue": r"air france|klm", "aeroplan": "air canada", "atmos-rewards": "alaska|hawaiian air", "aadvantage": "american airlines|aadvantage", "united-mileageplus": "united",
           "qatar-privilege-club": "qatar", "british-airways-club": "british airways", "iberia-club": "iberia", "trueblue": "jetblue|trueblue", "krisflyer": "singapore air|krisflyer",
           "skymiles": "delta", "miles-and-smiles": "turkish", "tap-miles-go": r"tap (air )?portugal|miles ?& ?go", "hilton-honors": "hilton", "world-of-hyatt": "hyatt", "marriott-bonvoy": "marriott",
           "ihg-one-rewards": "ihg|intercontinental hotels", "accor": "accor", "wyndham-rewards": "wyndham", "flying-club": "virgin atlantic|flying club", "skywards": "emirates",
           "asia-miles": "cathay|asia miles", "lifemiles": "avianca|lifemiles", "etihad-guest": "etihad", "finnair-plus": "finnair", "aerclub": "aer lingus"}
BANK_NAME = {"amex-membership-rewards": r"amex|american express|membership rewards?", "chase-ultimate-rewards": "chase|ultimate rewards", "bilt-rewards": "bilt", "capital-one": "capital one",
             "citi-thankyou": r"citi|thank ?you", "wells-fargo-rewards": "wells fargo"}
EXCHANGE = {("bilt-rewards", "accor"): 2 / 3, ("amex-membership-rewards", "hilton-honors"): 2, ("amex-membership-rewards", "trueblue"): .8,
            ("capital-one", "accor"): .5, ("citi-thankyou", "accor"): .5}  # what one point becomes, where it is not one point
ENDING = re.compile(r"\bcard ending (?:in )?(\w{3,6})\b", I)
AWARD_TYPES = ("award", "booking", "redemption")


# Words that say how many points there are and for when, not where they came from: «Total points earned in 2026».
AMOUNT_WORDS = re.compile(r"\b(total|sum|overall|all|points?|miles|avios|earned|earnings?|rewards?|membership|ultimate|balance|current|available|new|to|date|so|far|year|ytd|yearly|annual|"
                          r"month|monthly|statement|summary|period|activity|history|account|opening|closing|the|your|you|of|for|in|on|as|at|from|since|until|through|during|this|last|and|with|"
                          r"jan\w*|feb\w*|mar\w*|apr\w*|may|june?|july?|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*|amex|american|express|chase|bilt|program)\b", I)
LUMP = re.compile(r"\b(total|overall|sum of|all) (points|miles|avios|earned|rewards)|\b(year|month)[- ]to[- ]date\b|\bytd\b|\b(points|miles|avios) (earned )?(so far|to date)\b|"
                  r"\bearned (in|during|since|for) (20\d\d|this year|last year)\b", I)


def only_an_amount(text):
    """Does this wording name a number of points and a time, and no source?"""
    text = str(text or "")
    return not re.search(r"[^\W\d_]{3,}", AMOUNT_WORDS.sub(" ", text))


def check_total(field, value, note):
    """What is wrong with a yearly total by source, or None. A total is not a source: whoever records one has to have
    seen the program name it."""
    m = re.fullmatch(r"earned_(20\d\d)_([a-z_]+)", field)
    if not m or m[2] not in {*SOURCES, "total"} - {"unknown", "unsorted"}:
        return f"{field} is not earned_<year>_<source>; the sources are {', '.join(s for s in SOURCES if s not in ('unknown', 'unsorted'))}, and total where the page names no source"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{field} is a number of points"
    if m[2] == "total" or note == SOURCES[m[2]][0]:  # the source by its own name, as a partner's file gives it
        return None
    what = f"read the sources on the program's own page (rows, or a filter by type), or record the number as earned_{m[1]}_total"
    if only_an_amount(note) or LUMP.search(note) and not CARD.search(note):
        return f"{field} needs as note the page's own words that name this source; «{note or 'no note'}» names only an amount. If you did not see the source, {what}"
    said = classify(note)
    if said not in (None, "moved", "unsorted", m[2]) and {said, m[2]} != {"personal_spend", "business_spend"} and {said, m[2]} != {"signup_bonus", "business_signup_bonus"}:
        return f"{field} says {SOURCES[m[2]][0]}, but the page's words «{note}» say {SOURCES[said][0]}"
    return None


def called(program):
    """How another account's history may name this program."""
    own = re.escape(program.split("-")[0]) if program.split("-")[0] not in ("world", "flying", "tap", "miles", "asia") else None
    return re.compile("|".join(rf"\b(?:{x})\b" if x != COMPANY.get(program) else rf"\b(?:{x})" for x in (own, COMPANY.get(program), BANK_NAME.get(program)) if x), I)


def is_bank(program):
    """A currency that cards earn and that moves to airlines and hotels."""
    return str(program or "").startswith(BANKS)


def classify(text, bonus_source=None, segment=None, bank=False):
    """One source for a row that added points, None when it added no new points. bank: the row is of a bank's currency,
    where a shop's name is what was paid for, never where the points came from."""
    whole = " ".join(x for x in (bonus_source, text) if x)
    if LUMP.search(whole) and not (bank and RATE.search(whole)) and not NOT_EARNED.search(LUMP.sub(" ", whole)):
        return "unknown"  # a total stands in the history as if it were a row
    if WALLET.search(whole):  # money a card earns beside its points: «Earn Bilt Cash», «Earn $50 Bilt Cash», «Annual Bilt Cash»
        return (None if NOT_EARNED.search(whole) else "signup_bonus" if WELCOME.search(whole) else "annual_grant" if re.search(r"\bannual\b", whole, I) else
                "milestones" if re.search(r"\bearn \$?\d", whole, I) else "business_spend" if segment == "business" else "personal_spend")
    if bank and RATE.search(whole):
        return "business_spend" if segment == "business" else "personal_spend"
    if not bank and FROM_BANK.search(whole) and "bonus" not in whole.lower():
        return "moved"
    if BOUGHT.search(whole):
        return "purchased"
    if NOT_EARNED.search(whole) and not bonus_source:
        return None
    if MOVED.search(whole) and "bonus" not in whole.lower():
        return "moved"
    business = segment == "business" or not (bank and segment) and bool(BUSINESS.search(whole))  # a shop may have «business» in its name
    if WELCOME.search(whole):
        return "business_signup_bonus" if business else "signup_bonus"
    if CARD.search(whole):
        return "business_spend" if business else "personal_spend"
    for source, rx in RULES:
        if rx.search(whole):
            return source
    return "unsorted"


def _iso(day):
    try:
        return dt.date.fromisoformat(str(day))
    except ValueError:
        return None


def histories(led, part="transactions"):
    """{account id: its rows}, however they were collected."""
    import loyalty
    return {aid: d[part] for aid, d in loyalty.split(led)[1].items()}


def from_statements(led, rows, classed, segments):
    """What a card's own statements say went to the program. A history row that names no source takes it from the
    statement of its month; a statement with no row of its own within a month is counted itself."""
    cards = {c["id"]: c for c in led["cards"]}
    extra = []

    def month(day, by=0):
        n = int(day[:4]) * 12 + int(day[5:7]) - 1 + by
        return f"{n // 12}-{n % 12 + 1:02d}"

    for aid, summaries in histories(led, "summaries").items():
        for x in summaries:
            m, card = x.get("metrics") or {}, cards.get(x.get("card"), {})
            when = str(x.get("date") or "")
            if not re.fullmatch(r"20\d\d-\d\d", when):
                continue
            business = segments.get(card.get("id")) == "business"
            spend, welcome = ("business_spend", "business_signup_bonus") if business else ("personal_spend", "signup_bonus")
            own = next((v for k, v in m.items() if k.endswith("_earned")), None)
            total = m.get("total_transferred", own)
            if not isinstance(total, (int, float)) or total <= 0:
                continue
            bonus = m.get("new_cardmember_bonus") or 0
            near = [i for i, r in enumerate(rows[aid]) if r["points"] > 0 and str(r["date"])[:7] in
                    (month(when, -1), when, month(when, 1))]
            for i in near:
                if bonus and rows[aid][i]["points"] == bonus:
                    classed[aid][i] = welcome
            vague = [i for i in near if str(rows[aid][i]["date"])[:7] == when and classed[aid][i] in ("partners", "unsorted")
                     and re.search("reward bonus|card", rows[aid][i]["text"], I)]
            if vague and sum(rows[aid][i]["points"] for i in vague) in (total, total - bonus):
                for i in vague:
                    classed[aid][i] = spend
            found = {classed[aid][i] for i in near}
            if spend not in found:
                extra.append((aid, when, spend, total - bonus))
            if bonus and welcome not in found:
                extra.append((aid, when, welcome, bonus))
    return extra


def account_rows(rows):
    """Rows of one account as {date, points, text, bonus, type}; points are signed."""
    out = []
    for r in rows:
        notes = [str(p.get("note") or "") for p in (r.get("provenance") or {}).values()]
        m = r.get("metrics") or {}
        base = {"id": r.get("id"), "date": r.get("date"), "bonus": m.get("bonus_source"), "type": r.get("type")}
        if "amount" in r:
            if r.get("state", "active") == "active":
                out.append({**base, "points": r["amount"], "text": r.get("description") or ""})
            continue
        nums = {k: v for k, v in m.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        kind, text = r.get("type"), " ".join(notes)
        stated = re.search(r"\+ ?([\d,]+) (points|miles|avios)\b", str(m.get("detail") or ""), I)  # a row kept as one sentence
        if stated and not nums:
            nums, text = {"points": int(stated[1].replace(",", ""))}, m["detail"]
        if re.search(r"q-?points|(tier|status|qualifying)_(points|credits|miles)", kind or "", I):  # these count toward a status and cannot be spent
            continue
        if kind == "purchase":
            pts = sum(v for k, v in nums.items() if k.startswith("purchase"))
        else:
            keys = {"flight": ("flight", "miles"), "earning": ("points", "miles"), "activity": ("miles", "points"),
                    "rental": ("rental_points",)}.get(kind, (kind, "points_redeemed"))
            pts = next((nums[k] for k in keys if k in nums), None)
            if pts is not None and kind in ("transfer_out", "redemption", "award", "booking", "expiration"):
                pts = -abs(pts)
        if pts:
            out.append({**base, "points": pts, "text": text})
    return out


def mark_transfers(led, rows):
    """A row that adds points and names the program they came from, within five days of that program sending
    points, is a transfer even when it does not use the word."""
    acc = {a["id"]: a for a in led["accounts"]}
    name = {aid: called(a["program"]) for aid, a in acc.items()}
    sent = [(aid, _iso(r["date"]), -r["points"], r["text"]) for aid, rs in rows.items() for r in rs
            if r["points"] < 0 and _iso(r["date"]) and (r["type"] == "transfer_out" or r["type"] in (None, "activity") and is_bank(acc[aid]["program"]) and MOVED.search(r["text"]))]
    for aid, rs in rows.items():
        for r in rs:
            day = _iso(r["date"])
            if r["points"] <= 0 or not day or r["type"] in ("transfer_in", "purchase"):
                continue
            for one in sent:
                other, when, points, says = one
                # a bank's own name also stands beside its bonus: then the row that equals the transfer is there too
                named = name[other].search(r["text"]) and not (is_bank(acc[other]["program"]) and any(x["points"] == points and x["date"] == r["date"] for x in rs))
                to = {a for a in rows if a != other and name[a].search(says)}
                if other != aid and abs((when - day).days) <= 5 and acc[other]["person"] == acc[aid]["person"] and (not to or aid in to) and (
                        points == r["points"] or named and not r["bonus"]):
                    r["type"] = "transfer_in"
                    if points == r["points"]:
                        sent.remove(one)  # one transfer arrives once
                    break
    # A bank's history names only the airline or hotel («BRITISH AIRWAYS -250,000»), the program only «Collection».
    for bank, out in rows.items():
        for s in out if is_bank(acc[bank]["program"]) else ():
            when = _iso(s["date"])
            if s["points"] >= 0 or s["type"] not in (None, "activity") or not when or PORTAL.search(s["text"]):
                continue
            for aid, rs in rows.items():
                if aid == bank or acc[aid]["person"] != acc[bank]["person"] or not name[aid].search(s["text"]):
                    continue
                got = next((r for r in rs if r["points"] >= -s["points"] and r["points"] <= -3 * s["points"] and _iso(r["date"]) and r["type"] in
                            (None, "activity") and 0 <= (_iso(r["date"]) - when).days <= 5 and classify(r["text"], r["bonus"]) in ("unsorted", "moved")), None)
                if got:
                    s["type"], got["type"] = "transfer_out", "transfer_in"
                    break
    # What a program adds for the transfer may stand in a row of its own that names the bank: «Collection · Bilt Rewards».
    for aid, rs in rows.items():
        days = {r["date"]: r["points"] for r in rs if r["type"] == "transfer_in"}
        for r in rs:
            if r["points"] > 0 and r["type"] in (None, "activity") and r["date"] in days and not is_bank(acc[aid]["program"]) and any(
                    is_bank(acc[b]["program"]) and name[b].search(r["text"]) for b in rows):
                r["type"], r["extra"] = "transfer_in", True


def transfer_bonuses(led, rows):
    """What arrived on top of a transfer. The points sent are found in the sending account within five days;
    more than 60% on top is another exchange rate, not a bonus, unless the row says so."""
    owner, bank = {a["id"]: a["person"] for a in led["accounts"]}, {a["id"]: is_bank(a["program"]) for a in led["accounts"]}
    program, name = {a["id"]: a["program"] for a in led["accounts"]}, {a["id"]: called(a["program"]) for a in led["accounts"]}
    sent = [(aid, _iso(r["date"]), -r["points"], {a for a in rows if a != aid and name[a].search(r["text"])}) for aid, rs in rows.items() for r in rs
            if r["points"] < 0 and (r["type"] == "transfer_out" or MOVED.search(r["text"]))]
    out = []
    for aid, rs in rows.items():
        by_day = {}
        for r in rs:
            if r["points"] > 0 and _iso(r["date"]) and (r["type"] == "transfer_in" or classify(r["text"], r["bonus"], bank=bank[aid]) == "moved"):
                by_day.setdefault(r["date"], []).append(r)
        for day, got in sorted(by_day.items()):
            total, d = sum(r["points"] for r in got), _iso(day)
            days = {}
            for a, when, n, to in sent:
                n *= EXCHANGE.get((program[a], program[aid]), 1)
                if a != aid and (not to or aid in to) and owner[a] == owner[aid] and when and abs((when - d).days) <= 5:
                    days.setdefault((a, when), []).append(n)
            near = [sum(v) for v in days.values()]
            told = any("bonus" in r["text"].lower() or r.get("extra") for r in got)
            best = max((n for n in near if n < total), default=None)
            if best is None or any(abs(total - n) <= 2 for n in near):
                continue
            extra = round(total - best)
            known = any((program[a], program[aid]) in EXCHANGE for a, _ in days)
            if extra > 2 and (extra <= best * .6 or told and extra <= best * 1.5 or known and extra <= best * 2.1):
                out.append((aid, day, extra))
    return out


def name_cards(led, rows, txns, earns):
    """Which card a row of points came from, where the program does not say it.
    - A bank's history names only «card ending 9999»: the card is the one whose own transactions show the same shops on the same days.
    - A hotel or an airline writes «Reward Bonus»: a card gives a point for each dollar, so a row that equals what one card spent in the month
      before proves the card, and the points of that card come on the same day of every month."""
    account = {(c.get("finance_link") or {}).get("account_id"): c for c in led["cards"]}
    account.pop(None, None)
    spent, person = {}, {a["id"]: a for a in led["accounts"]}
    for t in txns:
        day = _iso(t["date"])
        if t["account_id"] in account and day and not t.get("pending") and t["kind"] in ("purchase", "refund"):
            spent.setdefault(account[t["account_id"]]["id"], []).append((day, t["amount"] * (1 if t["direction"] == "debit" else -1), str(t.get("merchant") or t.get("description") or "")))
    word = lambda text: next(iter(re.findall(r"[a-z]{4,}", text.lower())), None)  # noqa: E731
    first = {i: min(x[0] for x in xs) for i, xs in spent.items()}
    for aid, rs in rows.items():
        mine = [c for c in led["cards"] if c["id"] in spent and earns.get(c["id"]) == person[aid]["program"] and c.get("person") == person[aid]["person"]]
        if not mine:
            continue
        if is_bank(person[aid]["program"]):
            shops = {c["id"]: {(d, word(n)) for d, _, n in spent[c["id"]]} for c in mine}
            votes = {}
            for r in rs:
                end, day = ENDING.search(r["text"]), _iso(r["date"])
                if end and day and word(r["text"]):
                    for i, seen in shops.items():
                        if any((day + dt.timedelta(days=k), word(r["text"])) in seen for k in (0, -1, 1, -2, 2)):
                            votes.setdefault(end[1], {}).setdefault(i, []).append(1)
            sure = {}
            for end, by in votes.items():
                n = sorted(((len(v), i) for i, v in by.items()), reverse=True)
                if n[0][0] >= 3 and (len(n) == 1 or n[0][0] >= 2 * n[1][0]):
                    sure[end] = n[0][1]
            for r in rs:
                end = ENDING.search(r["text"])
                if end and end[1] in sure:
                    r["card"] = sure[end[1]]
            continue
        vague = [r for r in rs if r["type"] in (None, "activity") and not r["bonus"] and _iso(r["date"]) and re.search(r"reward bonus|\bcard\b|^bonus( points)?$", r["text"], I)]
        proof = {}
        for r in vague:
            day, n = _iso(r["date"]), r["points"]
            if n < 40:
                continue
            for c in mine:
                sums = {round(sum(a for d, a, _ in spent[c["id"]] if day - dt.timedelta(days=back) <= d <= day - dt.timedelta(days=lag)), 2) for back in range(28, 36) for lag in range(0, 5)}
                if any(x > 0 and abs(n - x) <= max(2, n * .001) for x in sums):
                    proof.setdefault(c["id"], {})[day] = n
        near = lambda a, b: min(abs(a - b), 30 - abs(a - b)) <= 2  # noqa: E731
        days = {}
        for i, by in proof.items():
            for d in by:
                same = [x for x in by if near(x.day, d.day)]
                if len(same) > 1 or by[d] >= 1000:
                    days.setdefault(i, set()).add(d.day)
        for r in vague:
            day = _iso(r["date"])
            last = {i: max(x[0] for x in spent[i]) for i in days}
            fit = [i for i, on in days.items() if first[i] <= day <= last[i] + dt.timedelta(days=100) and any(near(day.day, x) for x in on)]
            fit = [i for i in fit if day in proof[i]] or fit
            if len(fit) == 1:
                r["card"] = fit[0]
                r["bonus"] = "new card member bonus" if r["points"] >= 10000 and r["points"] % 5000 == 0 and (day - first[fit[0]]).days <= 200 else "card purchases"


def yearly_totals(led):
    """{(account, year): {source: points}} from observations earned_<year>_<source>. What a yearly total has more than its
    named sources is «unknown», and so is a year recorded as one single source without the page's words for it."""
    out, words = {}, {}
    for o in fl.active_observations(led):
        m = re.fullmatch(r"earned_(20\d\d)_([a-z_]+)", o["field"])
        if m and o["subject"].startswith("account:") and (m[2] in SOURCES or m[2] == "total"):
            key, now = (o["subject"][8:], int(m[1])), fl.current(led, o["subject"], o["field"])
            out.setdefault(key, {})[m[2]] = now["value"]
            words.setdefault(key, {})[m[2]] = next((x.get("note") for x in fl.active_observations(led) if x["id"] == now["observation"]), None)
    for key, parts in out.items():
        total = parts.pop("total", None)
        named = [s for s, n in parts.items() if n]
        if len(named) == 1 and named[0] != "unknown" and not words[key][named[0]]:
            parts["unknown"] = parts.pop(named[0])
        if total is not None and total > sum(parts.values()):
            parts["unknown"] = parts.get("unknown", 0) + total - sum(parts.values())
    return out


def flow(led, today, people=None, skip=(), segments=None, txns=(), earns=None):
    """{"rows": [year, source, account, points], "unsorted": [...], "without": [...]} up to today, for the given
    people (everyone when None). skip: programs whose rewards are money, not points. segments: {card id: personal
    or business}, the ledger's own answer when not given. txns and earns ({card id: program}): the cards' transactions
    and what each card earns, which tell whose points a row without a name holds."""
    acc = {a["id"]: a for a in led["accounts"]}
    rows = {aid: account_rows(rs) for aid, rs in histories(led).items()}
    mark_transfers(led, rows)
    name_cards(led, rows, txns, earns or {})
    totals, sums, unsorted = yearly_totals(led), {}, []
    segments = segments or {c["id"]: c.get("segment") for c in led["cards"]}
    names = {a["program"]: re.compile(r"\b" + a["program"].replace("-", r"[ -]") + r"\b", I) for a in led["accounts"]}
    names.update({p: re.compile(r"\baccor\b", I) for p in names if p.startswith("accor")})

    classed = {}
    for aid, rs in rows.items():
        classed[aid] = []
        for r in rs:
            source = None
            if r["points"] > 0 and r["type"] not in ("transfer_in", "refund", "status", "travelbank", *AWARD_TYPES):
                other = any(p != acc[aid]["program"] and rx.search(r["text"]) for p, rx in names.items())
                source = TYPED.get(r["type"]) or classify(r["text"], r["bonus"],
                                                          segments.get(r.get("card")), is_bank(acc[aid]["program"]))
                if source in ("signup_bonus", "business_signup_bonus") and r["points"] <= 1000 and not r.get("card") and HOTEL.search(r["text"]):
                    source = "stays"  # hotels greet members with 250 to 1,000 points at check-in; card offers are far larger
                if other and source in ("stays", "unsorted"):
                    source = "partners"
            elif r["points"] < 0 and r["type"] is None and re.search(r"\breversal\b", r["text"], I) and not any(
                    p != acc[aid]["program"] and rx.search(r["text"]) for p, rx in names.items()):  # a purchase returned takes its points along
                source = "business_spend" if segments.get(r.get("card")) == "business" else "personal_spend"
            elif r["points"] < 0 and r["type"] is None and r["bonus"]:  # spending returned: the bonus is taken back
                source = classify(r["text"], r["bonus"], segments.get(r.get("card")), is_bank(acc[aid]["program"]))
                source = source if source in ("personal_spend", "business_spend") else None
            classed[aid].append(None if source == "moved" else source)
    more = [(aid, day, "transfer_bonus", n) for aid, day, n in transfer_bonuses(led, rows)]
    more += from_statements(led, rows, classed, segments)
    more += [(aid, r["date"], c, r["points"]) for aid, rs in rows.items() for r, c in zip(rs, classed[aid]) if c]

    def wanted(aid):
        return acc[aid]["program"] not in skip and (people is None or acc[aid]["person"] in people)

    for aid, day, source, points in more:
        if not day or str(day) > today.isoformat() or not wanted(aid) or (aid, int(str(day)[:4])) in totals:
            continue
        key = (int(str(day)[:4]), source, aid)
        sums[key] = sums.get(key, 0) + points
    for (aid, year), parts in totals.items():
        if wanted(aid):
            sums.update({(year, source, aid): points for source, points in parts.items() if points})
    for aid, rs in rows.items():
        unsorted += [{"account": aid, "date": r["date"], "points": r["points"], "text": r["text"][:80]}
                     for r, c in zip(rs, classed[aid]) if c == "unsorted" and wanted(aid)
                     and (aid, int(str(r["date"])[:4])) not in totals]
    # Accounts whose history is only a running total: their sources have to be read on the program's own page.
    have = {(y, a) for y, _, a in sums}
    without = set()
    for aid, xs in histories(led, "summaries").items():
        for x in xs:
            y = str(x.get("date") or "")[:4]
            if y.isdigit() and wanted(aid) and (int(y), aid) not in have:
                without.add((int(y), aid))
    without |= {(y, a) for (y, s, a), n in sums.items() if s == "unknown" and n > 0}
    return {"rows": [[y, s, a, round(p, 2)] for (y, s, a), p in sorted(sums.items())], "unsorted": unsorted,
            "without": [{"account": a, "year": y} for y, a in sorted(without)]}


def no_welcome(led, flow, earns, today):
    """Cards opened in the time the points are known for, more than 100 days ago, whose program shows no welcome bonus that
    year or the next: it was missed, came in small parts that nobody named, or there was none."""
    acc = {a["id"]: a for a in led["accounts"]}
    known, got = {}, set()
    for y, source, aid, n in flow["rows"]:
        if aid in acc:
            known.setdefault((acc[aid]["program"], acc[aid]["person"]), set()).add(y)
            if source in ("signup_bonus", "business_signup_bonus") and n > 0:
                got.add((acc[aid]["program"], acc[aid]["person"], y))
    out = []
    for c in led["cards"]:
        day = _iso(c.get("opened_on"))
        program = earns.get(c["id"]) or card_program(c, acc.values())
        if not day or not program or c.get("rewards") == "cashback" or (today - day).days <= 100 or day.isoformat() < str(led["_meta"]["setup"].get("history_from") or ""):
            continue
        if day.year in known.get((program, c["person"]), ()) and not any((program, c["person"], y) in got for y in (day.year, day.year + 1)):
            out.append(c)
    return out


def card_program(card, accounts):
    """The bank currency of a card that the catalog does not know, when its name says the bank and the person has one such account."""
    fit = [a["program"] for a in accounts if a["person"] == card.get("person") and BANK_NAME.get(a["program"]) and
           re.search(rf"\b(?:{BANK_NAME[a['program']]})\b", " ".join(str(card.get(k) or "") for k in ("nickname", "issuer", "id")).replace("-", " "), I)]
    return fit[0] if len(fit) == 1 else None


# ---------------------------------------------------------------- bought points

def purchases(led, txns, today):
    """Every household member's bought points against the costs: a history entry and a card charge of one
    purchase may be two days apart, and each belongs to one points_purchase cost. What is left over on any side
    is an open question; the report must not be called complete while there is one."""
    link = {(c.get("finance_link") or {}).get("account_id"): c for c in led["cards"]}
    program = {a["id"]: a for a in led["accounts"]}
    costs = [c for c in led["costs"] if c["kind"] == "points_purchase" and c["date"] <= today.isoformat()]
    entries = []
    for aid, rs in histories(led).items():
        one = {}  # the points bought and their bonus, two rows of one day, are one purchase
        for r in account_rows(rs):
            if r["points"] > 0 and _iso(r["date"]) and r["date"] <= today.isoformat() and (
                    r["type"] == "purchase" or classify(r["text"], r["bonus"], bank=is_bank(program[aid]["program"])) == "purchased"):
                extra = "bonus" in r["text"].lower()
                same = next((x for x in one.get(r["date"], ()) if x["extra"] != extra), None)
                if same:
                    same["points"] += r["points"]
                    same["extra"] = None
                else:
                    one.setdefault(r["date"], []).append({"account": aid, "date": r["date"], "points": r["points"], "extra": extra})
        entries += [{k: x[k] for k in ("account", "date", "points")} for xs in one.values() for x in xs]
    charges = [t for t in txns if t["direction"] == "debit" and not t.get("pending") and SELLER.search(f"{t['description']} {t.get('merchant') or ''}")
               and t["date"] <= today.isoformat()]
    report = led["_meta"]["setup"]["report_currency"]

    def near(a, b, days=3):
        return abs((_iso(a) - _iso(b)).days) <= days

    left_entries, left_charges, matched = list(entries), list(charges), []
    for c in sorted(costs, key=lambda c: c["date"]):
        e = [x for x in left_entries if near(x["date"], c["date"]) and (
            not c.get("program") or program[x["account"]]["program"] == c["program"] or x["account"] == c["program"])
            and (not c.get("person") or program[x["account"]]["person"] == c["person"])]
        t = [x for x in left_charges if near(x["date"], c["date"]) and abs(x["amount"] - c["amount"]) < .01]
        if e:
            left_entries.remove(e[0])
        if t:
            left_charges.remove(t[0])
        matched.append({"cost": c, "entry": e[0] if e else None, "charge": t[0] if t else None})
    pairs = []
    for e in list(left_entries):
        t = [x for x in left_charges if near(x["date"], e["date"])]
        if len(t) == 1:
            pairs.append((e, t[0]))
            left_entries.remove(e)
            left_charges.remove(t[0])
    problems = []
    for e, t in pairs:
        problems.append({"why": "not a cost yet", "entry": e, "charge": t})
    problems += [{"why": "price unknown", "entry": e, "charge": None} for e in left_entries]
    problems += [{"why": "points not found", "entry": None, "charge": t} for t in left_charges]
    proposals = []
    for e, t in pairs:
        acc = program[e["account"]]
        op = {"op": "add_cost", "id": f"points-{e['account']}-{t['date']}", "date": t["date"], "kind": "points_purchase",
              "amount": t["amount"], "currency": t["currency"], "program": acc["program"], "person": acc["person"],
              "description": f"{e['points']:,} {acc['unit']} bought",
              "source": {"kind": "finance_app", "name": "card transactions", "ref": t["id"]}}
        card = link.get(t["account_id"])
        if card:
            op["card"] = card["id"]
        if t["currency"] != report:
            op["note"] = f"in {t['currency']}: add fx_rate and fx_source before recording"
        proposals.append(op)
    return {"matched": matched, "problems": problems, "proposals": proposals}


def missing_fees(led, txns, today):
    """Annual fees the cards' own transactions show and the costs do not, as ledger operations."""
    link = {(c.get("finance_link") or {}).get("account_id"): c for c in led["cards"]}
    known = [(c.get("card"), _iso(c["date"])) for c in led["costs"] if c["kind"] == "annual_fee"]
    out = []
    for t in txns:
        card, day = link.get(t["account_id"]), _iso(t["date"])
        if not card or t["kind"] != "fee" or t.get("pending") or not day or day > today or t["date"] < str(
                led["_meta"]["setup"].get("history_from") or ""):
            continue
        if any(c == card["id"] and abs((d - day).days) <= 31 for c, d in known):
            continue
        known.append((card["id"], day))
        op = {"op": "add_cost", "id": f"fee-{card['id']}-{t['date']}", "date": t["date"], "kind": "annual_fee", "amount": t["amount"],
              "currency": t["currency"], "card": card["id"], "person": card.get("person"), "description": fl.clean_text(t["description"], 120),
              "source": {"kind": "finance_app", "name": "card transactions", "ref": t["id"]}}
        if t["currency"] != led["_meta"]["setup"]["report_currency"]:
            op["note"] = f"in {t['currency']}: add fx_rate and fx_source before recording"
        out.append(op)
    return out


# ---------------------------------------------------------------- trips the histories show

def missing_trips(led, today):
    """Points spent on a booking that the ledger has no redemption for. Rows of one day are one booking; a
    booking whose points came back is left out, and one that was changed the same day counts at what stayed spent.
    In a bank's currency an unnamed row is a transfer to an airline or hotel, or points used to pay a card charge:
    only a row that says it is a booking is a trip."""
    acc = {a["id"]: a for a in led["accounts"]}
    known = [[r["program"], r["person"], _iso(r["booked_on"]), r["points"]] for r in led["redemptions"]]
    out = []
    for aid, rs in histories(led).items():
        a, rows, days = acc[aid], account_rows(rs), {}
        back = {}
        for r in rows:
            if r["points"] > 0 and (r["type"] == "refund" or NOT_EARNED.search(r["text"])):
                back.setdefault(str(r["date"]), []).append(r["points"])
        for r in rows:
            spent = r["type"] in AWARD_TYPES or r["type"] == "movement" or (
                # most sites do not say what a row is: points that left and were not moved, lost or corrected paid for something
                r["type"] in (None, "activity") and (not is_bank(a["program"]) or PORTAL.search(r["text"]))
                and not re.search(r"adjust|correct|revers|cancel|bonus", r["text"], I))
            if spent and WALLET.search(r["text"]) and (not re.search(r"hotel|flight|travel|\bair", r["text"], I) or any(
                    t.get("wallet_credit") == -r["points"] and t["person"] == a["person"] and _iso(r["date"]) and abs((_iso(t["booked_on"]) - _iso(r["date"])).days) <= 60 for t in led["redemptions"])):
                continue  # wallet money that bought something else, or a stay that is on record with its wallet credit
            if r["points"] < 0 and spent and not MOVED.search(r["text"]) and not re.search("expir", r["text"], I):
                days.setdefault((str(r["date"]), r["text"][:24]), []).append(r)
        for (day, _), group in sorted(days.items()):
            points, when, text = -sum(r["points"] for r in group), _iso(day), group[0]["text"]
            if len(group) > 1 and 0 < sum(back.get(day, ())) < points:  # booked, given back and booked again
                points -= sum(back.pop(day))
            if day[:10] > today.isoformat() or any(points * .5 <= n <= points for v in back.values() for n in (sum(v), *v)):  # points came back
                continue
            hit = next((k for k in known if k[0] == a["program"] and k[1] == a["person"] and k[3] == points
                        and (when is None or abs((k[2] - when).days) <= 60)), None)
            if hit:
                known.remove(hit)
                continue
            out.append({"account": aid, "program": a["program"], "person": a["person"], "date": day, "points": points,
                        "text": text[:100]})
    return out


def certificate_dates(led):
    """Stays paid only with free nights that carry the date of the program's own award row. That row has no points, and
    some programs date it by the day the award was given, months before the booking: the trip then lands in the wrong year."""
    acc = {a["id"]: a for a in led["accounts"]}
    rows = {(acc[aid]["program"], acc[aid]["person"], str(r["date"])[:10]) for aid, rs in histories(led).items() for r in account_rows(rs)
            if not r["points"] and re.search(r"award|free night|night redeemed|certificate", r["text"], I) and not re.search(r"gift", r["text"], I)}
    return [r for r in led["redemptions"] if r["status"] == "booked" and r.get("certificates") and not r["points"] and not r.get("booked_approx")
            and (r["program"], r["person"], str(r["booked_on"])[:10]) in rows and not fl.current(led, f"question:booked:{r['id']}", "looked")]


def trip_proposals(trips):
    """The part of each trip that is known. Prices are never invented: the person gives them, or they are looked
    up and marked price_source looked_up or estimate."""
    return [{"op": "add_redemption", "id": f"trip-{t['account']}-{t['date']}-{n}", "person": t["person"],
             "program": t["program"], "booked_on": t["date"], "points": t["points"], "fees": 0, "fallback": None,
             "normalized": None, "status": "booked", "description": t["text"] or "Booking",
             "note": "Found in the program history. Fees, cash price and travel dates are still to be filled in."}
            for n, t in enumerate(trips, 1) if _iso(t["date"])]


def main():
    import cardstore
    import credits as crd
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--today")
    ap.add_argument("action", nargs="?", choices=("show", "propose"), default="show")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    try:
        led = fl.load(a.ledger)
        paths = cardstore.local_inputs(led, a.ledger, [])
        txns = crd.load_txns(paths)[1] if paths else []
    except fl.LedgerError as e:
        print(json.dumps({"refused": str(e)}))
        sys.exit(2)
    bought, trips = purchases(led, txns, today), missing_trips(led, today)
    if a.action == "propose":
        import lookups
        res = {"proposals": bought["proposals"] + missing_fees(led, txns, today) + trip_proposals(trips) + lookups.by_others(led, txns, today) + lookups.low_cost(led, txns, today) + lookups.prices(led, today)["operations"],
               "questions": [p for p in bought["problems"] if p["why"] != "not a cost yet"]
               + [{"why": "booking date unknown", **t} for t in trips if not _iso(t["date"])]}
    else:
        res = {**flow(led, today), "purchases": bought["problems"], "trips_not_recorded": trips}
    print(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
