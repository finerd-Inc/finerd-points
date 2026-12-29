"""The report page: one self-contained HTML file from report_data's JSON (Python 3.9+).

Every number is written here, once, into finished HTML. The latest year with the first set of point values is in the
page itself, so it reads the same where scripts are blocked: a mail preview, a file preview, a locked-down browser.
The other periods and values are finished pieces of HTML in the file, and assets/report.js only swaps them, filters
the deadlines, opens the details and recalculates the cash-back rate. The look is in assets/report.css.
Nothing is loaded or sent: no fonts, pictures or outside scripts, and the security policy in the page forbids them."""
import base64
import datetime as dt
import hashlib
import json
import math
import re
from html import escape
from pathlib import Path

import status_goals as sg
from report_data import own_cash

ASSETS = Path(__file__).resolve().parent.parent / "assets"
METALS = ("bronze", "silver", "gold", "platinum", "titanium", "diamond")
APART = math.radians(10.2)  # between logos outside the ring
OTHER = {"name": "Other", "color": "#69757c", "initials": "+", "label": "Other", "rates": None}
CARD_HUES = ("#5b7fa6", "#8a7a4e", "#6d6f86", "#4f8a7a", "#94666a", "#7a6a9c", "#5f8a55", "#a07650")
# What a cell's colour means for the reader: its name in the legend, and the sentence its pop-up starts with.
STATES = {
    "redeemed": ("Used in full", "Green: used in full, nothing left to do."),
    "open": ("You can still use it", "Blue: you can still use this, or a part of it. The last day is below."),
    "partial": ("Used in part", "No color: you used a part, and the rest cannot be used any more or could not be checked."),
    "expired": ("Expired unused", "Red: the time to use it passed, and you did not use it."),
    "check": ("Maybe missed: you had a matching purchase", "Yellow: a purchase of yours looks like it would have fitted this credit, but the credit was not used for it. If a part can still be used, its last day is below."),
    "unknown": ("Could not be checked", "“?”: it could not be checked if you used this."),
    "": ("", "No color: nothing is on record as used, expired or still open.")}
SUA = "SUA is a suite upgrade award: a certificate that turns a standard room into a suite, on top of the points for the night."
PRICES = {"person": "You gave the prices.", "estimate": "The prices are estimates."}


def whole(n):
    return int(math.floor((n or 0) + .5))


def cash(n, symbol="$"):
    if n is None:
        return "—"
    n = whole(n)
    return f"{'-' if n < 0 else ''}{symbol}{abs(n):,}"


def num(n):
    return f"{whole(n):,}"


def short(n):
    return f"{n / 1e6:.2f}".rstrip("0").rstrip(".") + "M" if n >= 1e6 else f"{whole(n / 1000)}K" if n >= 1000 else num(n)


def day(iso, year=False):
    d = dt.date.fromisoformat(iso)
    return f"{d:%b} {d.day}" + (f", {d.year}" if year else "")


def plural(n, one):
    return f"{num(n)} {one}{'' if n == 1 else 's'}"


def mix(color, share, base):
    """share of color over base, both #rrggbb: written out, because older browsers cannot mix colours."""
    a, b = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (color, base))
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(a, b))


OF = r"(?: ·|,) (Player \d+)\b"


def whose(text, person=None):
    """Text for the page, with one small mark for what belongs to another player: «Hilton Honors · Player 2» → Hilton Honors P2.
    person: when the text itself does not say it. The mark reads «Player 2» aloud and on hover, and is the same in every section."""
    mark = lambda n: f' <abbr class="who" title="Player {n}">P{n}</abbr>'  # noqa: E731
    said = re.sub(OF, lambda m: mark(m[1].split()[-1]), escape(text))
    return said + (mark(person.split()[-1]) if person and "class=\"who\"" not in said else "")


class Page:
    def __init__(self, d, pictures=None):
        """pictures: {"programs": {id: data address}, "cards": {card id: …}, "wordmarks": {id: …}}; what is absent is a tile."""
        self.pictures = {(part, i): (f"pic{n}", src) for n, (part, i, src) in enumerate(
            (part, i, src) for part, found in sorted((pictures or {}).items()) for i, src in sorted(found.items()))}
        self.d, self.years, self.with_results = d, sorted(d["years"]), sorted(d["resultYears"])
        self.latest = self.with_results[-1]
        self.symbol = {"USD": "$", "EUR": "€", "GBP": "£"}.get(d["currency"], d["currency"] + " ")
        self.card = {c["id"]: c for c in d["cards"]}
        self.infos, self.asked = [], {}

    # ---- small pieces

    @staticmethod
    def assumed(t):
        """Said beside the price: the cabin rests on no flight the person paid for."""
        why = ("this is the cabin you take on every flight like this one, and you spend on comfort with your own money too, so the fallback price is that of"
               if t.get("assumedFrom") == "points" else "no flight like this one paid with money was found, so the fallback price is that of")
        return f'<strong>Assumption:</strong> {why} {escape(t["assumed"])}. ' if t.get("assumed") else ""

    def price_text(self, t):
        """Where the prices of a trip came from, for which dates, and what decided the fallback price, in whole sentences."""
        if t["price"] == "person":
            return PRICES["person"]
        f, why, out = t.get("priceFrom"), t.get("priceWhy") or {}, []

        def dates(a, b):
            a, b = dt.date.fromisoformat(a), dt.date.fromisoformat(b or a)
            if a == b:
                return f"{a:%b} {a.day}, {a.year}"
            return f"{a:%b} {a.day}{'' if a.year == b.year else f', {a.year}'} to {'' if a.month == b.month and a.year == b.year else f'{b:%b} '}{b.day}, {b.year}"

        def seen(x):
            """«for Jan 13 to 14, 2027», and what the site showed."""
            when = "" if not x.get("from") else " for your dates" if x["from"] == t["starts"] else f" for {dates(x['from'], x.get('to'))}"
            sign = {"USD": "$", "EUR": "€", "GBP": "£"}.get(x.get("currency"), f"{x.get('currency')} ")
            n = x.get("fx_rate") or 0
            rate = f", at {self.symbol}{f'{n:.2f}' if round(n, 2) == n else f'{n:g}'} for {sign}1" + (f" ({x['fx_source']}, {dates(x['fx_on'], None)})" if x.get("fx_on") else "") if n else ""
            return when, f" It was {sign}{x['amount']:,.0f} {'a night' if t['kind'] == 'hotel' else 'for the return'}{rate}." if x.get("amount") is not None else ""
        if t["price"] != "looked_up":
            out.append(PRICES["estimate"])
        if f:
            when, shown = seen(f)
            what = f"half of the cheapest {(t.get('cabin') or '').replace('_', ' ')} return ticket".replace("  ", " ") + (f" with {f['of']}" if f.get("of") else "") if t["kind"] == "flight" else f"that of {f['of']}" if f.get("of") else ""
            out.append(f"The normalized price is {what + ', ' if what else ''}from {f['site']}{', looked up on ' + dates(f['seen_on'], None) + (',' if when else '') if f.get('seen_on') else ''}{when}.{shown}")
            if f.get("why"):
                out.append(f["why"].rstrip(".") + ".")
            if f.get("from") and t["starts"] and f["from"] > t["starts"] and t["price"] == "estimate":
                start, seen_day = dt.date.fromisoformat(t["starts"]), dt.date.fromisoformat(f["from"])
                years = max(1, round((seen_day - start).days / 364))
                same_day, later = start + dt.timedelta(days=364 * years), "a year" if years == 1 else f"{years} years"
                if f.get("around"):
                    out.append(f"Prices for past dates are not shown, so this is the typical price of {len(f['around'])} days around the same date {later} later.")
                    peak = f["around"].get(same_day.isoformat())
                    if peak and f.get("amount") and peak > 1.5 * f["amount"]:
                        sign = {"USD": "$", "EUR": "€", "GBP": "£"}.get(f.get("currency"), f"{f.get('currency')} ")
                        out.append(f"On {dates(same_day.isoformat(), None)} it was {sign}{peak:,.0f}, far above the other days. If your own date was as busy, the real price was higher.")
                else:
                    out.append("Prices for past dates are not shown, so " + (f"it is the same weekday {later} later." if seen_day == same_day else "a later date was checked."))
        elif t["priceNote"]:
            out.append(t["priceNote"])
        if t.get("assumed"):
            return escape(" ".join(out)) + " " + self.assumed(t)
        if why.get("basis"):
            cabin = why["cabin"].replace("_", " ")
            out.append({"said": f"The fallback price is for {cabin}, which you said you would have bought.", "paid": f"The fallback price is for {cabin}, which you pay for on {why['on']}."}.get(
                why["basis"], f"The fallback price is for {cabin}."))
        elif why.get("same") and why.get("purpose") == "rest":
            out.append("The fallback price is the same, because the hotel was a part of the trip.")
        elif why and why.get("place"):
            stars = " and ".join({3: "three", 4: "four", 5: "five"}.get(x, str(x)) for x in why.get("stars") or []) + "-star " if why.get("stars") else ""
            among, trip = f"{why['hotels']} {stars}hotels in {why['place']} on those dates", {"sleep": "a night on the way", "base": "a city or a road trip", "long_stay": "a long stay"}[why["purpose"]]
            if why["hotels"] < 5:
                out.append(f"The fallback price is the same: too few hotels of that class were found in {why['place']} to compare with.")
            elif why["same"]:
                out.append(f"The fallback price is the same: for {trip} it is not above your level among {among}.")
            else:
                level = "the middle price of" if why["rank"] == .5 else f"the price that is higher than at {why['rank']:.0%} of"
                out.append(f"The fallback price is lower, {self.cur(why['lower'])} a night, because this was {trip}: {level} {among}."
                           + ("" if why["rank"] == .5 else " That is where the hotels you pay for on such trips stand."))
            if why["from"] == "usual" and why["purpose"] != "sleep" and why["hotels"] >= 5:
                out.append("Your own stays do not show yet which level you pay for, so the middle is taken.")
        elif why.get("same"):
            out.append("The fallback price is the same.")
        elif why:
            other = (f or {}).get("instead")
            if other:
                when, shown = seen(other)
                out.append(f"The fallback price is lower: {other['of']}{' in ' + other['place'] if other.get('place') else ''}, {self.cur(why['lower'])} a night{when}.{shown}")
            else:
                out.append(f"The fallback price is lower: {self.cur(why['lower'])} a night.")
        return escape(" ".join(out))

    def cur(self, n):
        return cash(n, self.symbol)

    def usd(self, n):
        """What points are worth: the published values are in US dollars, whatever the report's currency."""
        return cash(n, "$" if self.symbol == "$" else "US$")

    def program(self, key):
        return OTHER if key == "other" else self.d["programs"].get(key) or {**OTHER, "name": key, "initials": "?", "label": key}

    def worth(self, key, points, view):
        rates = self.program(key)["rates"]
        return points * rates[view] / 100 if rates else None

    def tile(self, key, cls="", style="", text=None):
        """The program's logo, or its initials in its color. text: what only this tile says, so it is read aloud too."""
        p, (pic, _) = self.program(key), self.pictures.get(("programs", key), (None, None))
        if key == "other":
            return f'<i aria-hidden=true class="tile{cls and " " + cls} others"{style and f" style={chr(34)}{style}{chr(34)}"}></i>'
        if pic:
            said = f'role="img" aria-label="{escape(text)}"' if text else "aria-hidden=true"
            return f'<i {said} class="tile{cls and " " + cls} logo {pic}"{style and f" style={chr(34)}{style}{chr(34)}"}></i>'
        return (f'<i{"" if text else " aria-hidden=true"} class="tile{cls and " " + cls}{" named" if text else ""}" style="background:{mix(p["color"], .34, "#11181a")};'
                f'color:{mix(p["color"], .3, "#ffffff")}{style and ";" + style}">{escape(text or p["initials"])}</i>')

    def ask(self, key, title, html):
        """A question mark that opens an explanation. The same one is kept once, however many periods show it."""
        if key not in self.asked:
            self.infos.append({"title": title, "html": html})
            self.asked[key] = len(self.infos) - 1
        return f'&nbsp;<button type="button" class="ask" data-info="{self.asked[key]}" aria-haspopup="dialog" aria-label="{escape(title)}"><span>?</span></button>'

    def periods(self):
        return sorted(self.years, reverse=True) + ([0] if len(self.years) > 1 else [])

    def shown_years(self, period):
        return [y for y in self.with_results if not period or y == period]

    def is_now(self, period):
        return not period or period == self.years[-1]

    # ---- financial results

    def result(self, year):
        d, m = self.d, self.d["money"][str(year)]
        trips = [t for t in d["trips"] if t["year"] == year and not t["off"]]
        spend = {seg: sum(s["amount"] for s in m["spend"] if s["segment"] == seg) for seg in ("personal", "business")}
        r = {"trips": sum(own_cash(t) for t in trips), "unknown": sum(t["cash"] is None for t in trips),
             "credits": sum(x.get("counted", x["used"]) for x in d["records"] if x["year"] == year and not x["inTrips"]),
             "cashback": sum(x["amount"] for x in m["cashback"]), "bought": sum(x["amount"] for x in m["bought"]),
             "fees": sum(m["fees"].values()), "other": sum(x["amount"] for x in m["other"]), **spend}
        r["cost"] = (r["personal"] + r["business"]) * d["rate"]
        r["income"] = r["trips"] + r["credits"] + r["cashback"]
        r["expenses"] = r["bought"] + r["fees"] + r["other"] + r["cost"]
        r["profit"] = r["income"] - r["expenses"]
        return r

    def results(self, period):
        d, years = self.d, self.shown_years(period)
        if not years:
            return ""
        R = {y: self.result(y) for y in years}

        def line(name, f, cls="", href="", key=""):
            cells = "".join(f'<span{f" data-cell={key} data-year={y}" if key else ""}>{self.cur(f(y))}</span>' for y in years)
            if href:
                return f'<a class="line resultLink" href="{href}"><span>{name}</span>{cells}</a>'
            return f'<div class="line{cls and " " + cls}"><span>{name}</span>{cells}</div>'

        def group(name, key, rows, label):
            total = line(name, lambda y: R[y][key])
            if not any(R[y][key] for y in years):
                return total
            body = "".join(line(whose(x[label]), lambda z, y=y, x=x: x["amount"] if z == y else 0, "child")
                           for y in years for x in d["money"][str(y)][rows])
            return f'<details class="fin"><summary>{line(name, lambda y: R[y][key], "parent")}</summary>{body}</details>'

        spent = {(y, (s["card"], s["segment"]) if s.get("person") else s["card"]): s for y in years for s in d["money"][str(y)]["spend"]}

        def segment(seg, name):
            cards = [c for c in d["cards"] if c["segment"] == seg and any((y, c["id"]) in spent for y in years)]
            cards += [{"id": k, "name": f"All cards, {who}"} for k, who in sorted({(s["card"], s["person"]) for s in spent.values() if s.get("person") and s["segment"] == seg})]
            if not cards:
                return ""
            out = line(name, lambda y: R[y][seg], "child subtotal", key=seg)
            for c in cards:
                cells = "".join(f'<span>{self.cur(s["amount"]) + ("*" if s["partial"] else "") if s else "—"}</span>'
                                for y in years for s in [spent.get((y, c["id"])) or spent.get((y, (c["id"], seg)))])
                out += f'<div class="line child"><span>{whose(c["name"])}</span>{cells}</div>'
            return out

        left = sorted({n for y in years for n in d["money"][str(y)]["excluded"]})
        business = any(c["segment"] == "business" for c in d["cards"]) or any(s["segment"] == "business" for s in spent.values())
        partial = any(s["partial"] for s in spent.values())
        alone = sorted({p for y in years for p in d["money"][str(y)].get("notShared") or []})
        unknown = sum(R[y]["unknown"] for y in years)
        why = self.ask("results", "What the lines mean", "".join(f"<h4>{n}</h4><p>{t}</p>" for n, t in (
            ("Income", "What points and cards brought you: cash avoided, credits and cashback together."),
            ("Cash avoided", "The money your trips would have cost you without points. For each trip it is the price you would really have paid in cash (the "
                             "“cash fallback price”) minus the taxes, fees and copay you did pay. Example: a hotel you would have paid $500 for, with $40 in fees, avoids $460. "
                             "A free night that a card gives for its annual fee counts in the next line. A trip counts in the year you booked it. Cancelled trips do not count. The fallback price is personal, so you can change it: press a trip under “Trips paid with points”."),
            ("Redeemed credits &amp; benefits", "Card credits you used, such as dining or airline credits, and an estimate for lounge visits and phone cover. The yearly free night of a card counts here at the price of the night it paid for, and not in cash avoided, because it comes with the annual fee."),
            ("Cashback", "Rewards you took as money."),
            ("Expenses", "What it cost to get all this: the next lines together."),
            ("Point purchases", "What you paid for points and miles you bought."),
            ("Annual fees", "Card fees paid in the year."),
            *([("Other costs", "Other costs on record, such as paid tools or cancellation fees.")] if any(sum(x["amount"] for x in m["other"]) for m in d["money"].values()) else []),
            ("Opportunity cost", f"What you gave up by collecting points. With a simple cashback card, the same spending would have paid you money, here {d['rate'] * 100:g}% of it. "
                                 "It is your card purchases after refunds, times that rate. Cashback cards are left out, since they already paid you. Open the line to change the rate."),
            ("Net profit", "Income minus expenses. Above zero, points paid off better than a simple cashback card."))))
        only = f" ({years[0]}–{str(years[-1])[2:]} only)" if not period and len(years) > 1 and years[0] > self.years[0] else ""
        return (
            f'<h2>Financial results{only}{why}</h2><div class="lines{" single" if len(years) == 1 else ""}">'
            f'<div class="line years"><span>{escape(d["currency"])}</span>'
            + "".join(f'<span>{y}{" YTD" if d["as_of"].startswith(str(y)) else ""}</span>' for y in years) + "</div>"
            + line("Income", lambda y: R[y]["income"], "sum", key="income")
            + line("Cash avoided", lambda y: R[y]["trips"], href="#redemptions", key="trips")
            + line("Redeemed credits &amp; benefits", lambda y: R[y]["credits"], href="#overlap", key="credits")
            + group("Cashback", "cashback", "cashback", "name")
            + line("Expenses", lambda y: R[y]["expenses"], "sum", key="expenses")
            + group("Point purchases", "bought", "bought", "label")
            + line("Annual fees", lambda y: R[y]["fees"], href="#overlap")
            + (group("Other costs", "other", "other", "label") if any(R[y]["other"] for y in years) else "")
            + f'<details class="fin" id="opportunity"><summary>{line("Opportunity cost", lambda y: R[y]["cost"], "parent", key="cost")}</summary>'
            + f'<div class="costControls"><label>Cashback rate <input id="costRate" type="number" min="0" max="100" step="any" value="{d["rate"] * 100:g}">%</label>'
            + ('<label><input id="ownBusiness" type="checkbox" checked> Include owner-operated business spend</label>' if business else "") + "</div>"
            + segment("personal", "Personal spend") + segment("business", "Business spend")
            + '<p class="costNote">What a flat cashback card would have paid on the same spending. Net purchases after refunds.'
            + (f' Cashback cards are excluded: {escape(", ".join(left))}.' if left else "")
            + (f' {" and ".join(alone)}: spending is not included, because their file has no total.' if alone else "")
            + (" * Not the whole year is on record." if partial else "") + " Changes apply to this view only.</p></details>"
            + line("Net profit", lambda y: R[y]["profit"], "net", key="profit")
            + (f'<p class="costNote" id="unpriced">{plural(unknown, "trip")} without a cash price {"is" if unknown == 1 else "are"} not in the income yet.</p>' if unknown else "")
            + "</div>")

    # ---- balances

    def wallet(self, view):
        b = self.d["balances"]
        rows = sorted(({**r, "value": self.worth(r["program"], r["amount"], view)} for r in b["rows"]), key=lambda r: -r["value"])
        unread = "".join(f'<li class="unread">{self.tile(r["program"])}<div class="pwName">{whose(self.program(r["program"])["name"], r["person"])}</div><div class="pwQty">not read</div>'
                         '<div class="pwCpp">—</div><div class="pwVal">—</div></li>' for r in b.get("unread") or [])
        if not rows:
            return ""
        total = sum(r["value"] for r in rows)
        big, small = [r for r in rows if r["value"] >= total * .02], [r for r in rows if r["value"] < total * .02]
        if len(small) < 2:
            big, small = rows, []
        rest = sum(r["value"] for r in small)
        parts = big + ([{"program": "other", "value": rest}] if small else [])
        around, at, ring, marks, places = 2 * math.pi * 137, 0, "", "", []
        for p in parts:
            share, look = p["value"] / total if total else 0, self.program(p["program"])
            gap = 2.5 if len(parts) > 1 else 0
            ring += (f'<circle cx="188" cy="188" r="137" fill="none" stroke="{look["color"]}" stroke-dasharray="{max(0, share * around - gap):.2f} {around:.2f}" '
                     f'stroke-dashoffset="{-at * around:.2f}" transform="rotate(-90 188 188)"><title>{escape(" · ".join(filter(None, (look["name"], p.get("person")))))} · {share * 100:.1f}%</title></circle>')
            angle, out = (at + share / 2) * 2 * math.pi - math.pi / 2, share < .04
            places.append([angle, out, p["program"]])
            at += share
        beside = [(x, y) for x, y in zip(places, places[1:]) if x[1] and y[1]]
        for _ in range(100):  # logos of thin parts stand outside the ring; neighbours share the room they need
            for near, following in beside:
                short = max(0, APART - (following[0] - near[0])) / 2
                near[0], following[0] = near[0] - short, following[0] + short
        for angle, out, key in places:
            far = 46.3 if out else 36.4
            marks += self.tile(key, "ringLogo" + (" out" if out else ""), f"left:{50 + math.cos(angle) * far:.2f}%;top:{50 + math.sin(angle) * far:.2f}%")

        read = max(r["as_of"] for r in rows)
        at_day = dt.date.fromisoformat(read)

        def item(r):
            look = self.program(r["program"])
            name = escape(look["name"])
            cpp = "—" if look.get("money") else f"{look['rates'][view]:.2f}"
            split = ""
            if len(r.get("parts") or []) > 1:
                lines = "".join(f'<tr><td>{p["person"] or "Player 1"}</td><td>{day(p["as_of"], True)}</td><td>{num(p["amount"])}</td><td>{self.usd(self.worth(r["program"], p["amount"], view))}</td></tr>'
                                for p in r["parts"])
                split = self.ask(f"held/{r['program']}/{view}", f"{look['name']}: whose points", f'<table class="split"><thead><tr><th>Player</th><th>Read on</th><th>Points</th><th>Value</th></tr></thead><tbody>{lines}</tbody></table>'
                                 "<p>The row adds both players. Expiry dates, statuses and free nights stay with each player.</p>")
            return (f'<li title="{name}{" · " + r["person"] if r.get("person") else ""} · read on {day(r["as_of"], True)}">{self.tile(r["program"])}<div class="pwName">{whose(look["name"], r.get("person"))}{split}</div>'
                    f'<div class="pwQty">{num(r["amount"])}</div><div class="pwCpp">{cpp}</div><div class="pwVal">{self.usd(r["value"])}</div></li>')
        notes = []
        if b["unpriced"]:
            notes.append(f"No published value for {', '.join(b['unpriced'])}.")
        if b.get("cash"):
            notes.append(f"Cashback points are not counted here: {', '.join(b['cash'])}.")
        left_out = f'<p class="note">{escape(" ".join(notes))}</p>' if notes else ""
        other = (f'<details class="pwOther"><summary>{self.tile("other")}<div class="pwName"><span class="more">Other</span></div><div class="pwQty">—</div><div class="pwCpp">—</div>'
                 f'<div class="pwVal">{self.usd(rest)}</div></summary><ul>{"".join(map(item, small))}</ul>{left_out}</details>') if small else ""
        source = escape(self.d["valuations"][view]["name"])
        dates = {}
        for r in rows:
            for p in r.get("parts") or [r]:
                dates.setdefault(p["as_of"], []).append(whose(self.program(r["program"])["name"], p.get("person")))
        when = "".join(f"<p>{day(d, True)}: {', '.join(dates[d])}.</p>" for d in sorted(dates, reverse=True))
        why = self.ask(f"wallet/{view}", "How balances are read and valued", f"<h4>When each balance was read</h4>{when}<h4>CPP</h4>"
                       f"<p>Cents per point: what one point is worth, by {source}. You can choose another source at the top of the page.</p><h4>Value</h4><p>Points times CPP. "
                       "It is an estimate of what the points are worth when you use them for travel. You cannot cash them out at this price.</p>")
        return (f'<div class="pwHead"><h2>Balances on {at_day:%B} {at_day.day}, <span class="nb">{at_day.year}{why}</span></h2></div><div class="pwView"><div class="pwTotal"><span>Total value</span><strong>{self.usd(total)}</strong>'
                f'<svg class="balanceRing" viewBox="0 0 376 376" aria-hidden="true">{ring}</svg>{marks}</div><div class="balanceLegend">'
                f'<div class="pwCols"><span>Program</span><span>Available</span><span>CPP</span><span>Value</span></div><ul>{"".join(map(item, big))}</ul>{other}{f"<ul>{unread}</ul>" if unread else ""}</div></div>'
                + ("" if small else left_out))

    # ---- where the points came from

    def flow(self, period, view):
        rows = [{"s": s, "p": p, "points": n, "value": self.worth(p, n, view) or 0} for y, s, p, n in self.d["flow"] if not period or y == period]
        rows = [r for r in rows if r["value"] > 0]
        if not rows:
            return ""

        def by(k):
            out = {}
            for r in rows:
                out[r[k]] = out.get(r[k], 0) + r["value"]
            return out
        # A minor program gets no row of its own and is left out whole, so that every number here is the sum of the lines one sees.
        total = sum(r["value"] for r in rows)
        size = by("p")
        rows = [r for r in rows if size[r["p"]] >= total * .01]
        total = sum(r["value"] for r in rows)
        minor = [k for k, v in by("s").items() if v < total * .03 and k != "unknown"]  # small ones become «Other»
        merged = {}
        for r in rows:
            s = "other" if r["s"] in minor and (len(minor) > 1 or r["value"] < total * .01) else r["s"]
            old = merged.setdefault((s, r["p"]), {"s": s, "p": r["p"], "points": 0, "value": 0})
            old["points"] += r["points"]
            old["value"] += r["value"]
        rows = list(merged.values())
        size = by("s")
        rows = [r for r in rows if size[r["s"]] >= total * .01 or r["s"] == "unknown"]  # a minor source gets no row either, also not as «Other»
        total = sum(r["value"] for r in rows)
        S, P = by("s"), by("p")  # every line between two rows is drawn, however small: on both sides the lines add up to the label
        left, right = sorted(S, key=lambda k: -S[k]), sorted(P, key=lambda k: -P[k])

        def settle(names, others, mine, theirs):  # nodes that share a band stand near each other
            def where(k):
                own = [r for r in rows if r[mine] == k]
                return sum(others.index(r[theirs]) * r["value"] for r in own) / sum(r["value"] for r in own)
            return sorted(names, key=where)
        for _ in range(2):
            left = settle(left, right, "s", "p")
            right = settle(right, left, "p", "s")
        source = lambda s: "Other" if s == "other" else self.d["sources"][s]["name"]  # noqa: E731
        scale = max(210, max(len(left), len(right)) * 32) / total

        def chart(floor, cls):
            def place(names, size):
                y, out = 0, {}
                for k in names:
                    h = max(floor, size[k] * scale + 12)
                    out[k] = [y + h / 2, y + h / 2 - size[k] * scale / 2]
                    y += h
                return out, y
            (L, lh), (Q, rh) = place(left, S), place(right, P)
            high = max(lh, rh)
            for book, h in ((L, lh), (Q, rh)):
                for v in book.values():
                    v[0], v[1] = v[0] + (high - h) / 2, v[1] + (high - h) / 2
            ends = {}
            for k, first, second, book in (("s", left, right, L), ("p", right, left, Q)):
                for a in first:
                    y = book[a][1]
                    for b in second:
                        r = next((r for r in rows if r[k] == a and r["p" if k == "s" else "s"] == b), None)
                        if r:
                            ends[(k, r["s"], r["p"])] = y + r["value"] * scale / 2
                            y += r["value"] * scale
            paths = ""
            for r in rows:
                k, a, b = max(.6, r["value"] * scale / 2), ends[("s", r["s"], r["p"])], ends[("p", r["s"], r["p"])]
                look = self.program(r["p"])
                paths += (f'<path data-s="{escape(r["s"])}" data-p="{escape(r["p"])}" fill="{look["color"]}" d="M0 {a - k:.1f} C46 {a - k:.1f} 54 {b - k:.1f} 100 {b - k:.1f} '
                          f'V{b + k:.1f} C54 {b + k:.1f} 46 {a + k:.1f} 0 {a + k:.1f} Z"><title>{escape(source(r["s"]))} to {escape(look["name"])}: {num(r["points"])}, {self.usd(r["value"])}</title></path>')
            points = {p: sum(r["points"] for r in rows if r["p"] == p) for p in P}

            def label(p):
                return self.usd(P[p]) if self.program(p).get("money") else f"{short(points[p])} pts · {self.usd(P[p])}"
            return (f'<div class="flowChart {cls}" style="height:{math.ceil(high)}px"><div class="flowSide from">'
                    + "".join(f'<button type="button" data-k="s" data-v="{escape(s)}" style="top:{L[s][0]:.1f}px"><span>{escape(source(s))}<strong>{self.usd(S[s])}</strong></span></button>' for s in left)
                    + f'</div><svg viewBox="0 0 100 {high:.1f}" preserveAspectRatio="none" role="img" aria-label="Points by source and program">{paths}</svg><div class="flowSide">'
                    + "".join(f'<button type="button" data-k="p" data-v="{escape(p)}" style="top:{Q[p][0]:.1f}px">{self.tile(p)}<span>{escape(self.program(p)["name"])}<strong>{label(p)}</strong></span></button>' for p in right)
                    + "</div></div>")
        when = f"in {period}" if period else f"since {self.years[0]}"
        gone = {}
        for y, p, who in self.d.get("flowMissing") or []:
            if not period or y == period:
                gone.setdefault((p, who), []).append(str(y))
        every = [str(y) for y in self.years]
        unseen = ", ".join(whose(self.program(p)["name"], who) + ("" if period or ys == every else f" ({', '.join(ys)})") for (p, who), ys in gone.items())
        why = self.ask(f"flow/{period}", "What this chart counts", f"<p>{'Points that both players earned, added together for each program.' if self.d.get('players', 1) > 1 else 'Points you earned.'} "
                       "Points moved from one program to another are not new points; only a transfer bonus is.</p><p>A program or a source below 1% of the total has no row.</p>"
                       + (f"<h4>Not in this chart</h4><p>{unseen}. The points history was not read, so it is not known what came in.</p>" if unseen else ""))
        return (f'<h2>Where your {self.usd(total)} worth of points came from <span class="nb">{when}{why}</span></h2><div id="ifFlow">'
                + chart(50, "flowWide") + chart(86, "flowNarrow") + "</div>")

    # ---- cards

    def face(self, r, view):
        return (self.worth(r["award"], r["worth"], view) or 0) if r.get("award") and r.get("worth") else r["face"]

    @staticmethod
    def state(rows):
        still = any(r["open"] > 0 or (r.get("award") and r["until"]) for r in rows)
        rows = [r for r in rows if not r.get("also")]
        if not rows:
            return ""
        if any(r.get("seen") and r["used"] < r["face"] for r in rows):
            return "check"
        if any(r["unsure"] > 0 for r in rows) and not any(r["used"] > 0 or r["open"] > 0 for r in rows):
            return "unknown"
        if all(r["taken"] if r.get("award") else r["used"] >= r["face"] - .005 for r in rows):
            return "redeemed"
        if still:
            return "open"
        if any(r["used"] > 0 for r in rows):
            return "partial"
        return "expired" if any(r["lost"] > 0 for r in rows) else ""

    def offer(self, r):
        """What a card also gives, as it fits in a cell: $120 / 4 yrs, $108, Included."""
        o = r["offer"]
        return o if isinstance(o, str) else f"{self.cur(o[0])} / {o[1]} yrs" if isinstance(o, tuple) else self.cur(o)

    def card_color(self, cid):
        award = next((r["award"] for r in self.d["records"] if r["card"] == cid and r.get("award")), None)
        return self.program(award)["color"] if award else CARD_HUES[list(self.card).index(cid) % len(CARD_HUES)]

    def cards(self, period, view):
        d, years = self.d, [y for y in self.years if not period or y == period]  # fees may be older than any trip or spending
        if not d["cards"] or not self.shown_years(period) and not any(d["fees"].get(str(y)) for y in years):
            return ""
        records = [r for r in d["records"] if r["year"] in years]
        used = lambda rows: sum(r["used"] for r in rows)  # noqa: E731
        face = lambda rows: sum(self.face(r, view) for r in rows)  # noqa: E731
        cards = [{**c, "fee": sum(d["fees"].get(str(y), {}).get(c["id"], 0) for y in years), "rows": [r for r in records if r["card"] == c["id"]]}
                 for c in d["cards"]]
        on = sorted((c for c in cards if c["fee"] or used(c["rows"]) or face(c["rows"])), key=lambda c: (c["person"] or "", -c["fee"], c["name"]))  # each player's cards stand together
        first = {c["id"] for c, before in zip(on, [{"person": None}, *on]) if c["person"] != before["person"]}
        cls = lambda c: " ".join(filter(None, ["theirs" if c["person"] else "", "first" if c["id"] in first else ""]))  # noqa: E731
        idle = [c["name"] for c in cards if c["id"] not in {x["id"] for x in on}]
        records = [r for r in records if not r.get("also") or r["card"] in {c["id"] for c in on}]
        groups = {}
        for r in records:
            groups.setdefault(r["category"], []).append(r)
        order = sorted(groups.items(), key=lambda g: (all(r.get("estimate") or r.get("also") for r in g[1]), -used(g[1]), -face(g[1]), g[0]))
        total, won, states = sum(c["fee"] for c in on), used(records), set()

        def used_cell(n, card="", group="", minus=None):
            """A number that follows the trip a free night paid for: report.js adds what a changed trip price changes."""
            show = n if minus is None else minus - n
            kind = "" if whole(show) or minus is not None else " class=zero"
            return f'<b{kind} data-used="{escape(card)}|{escape(group)}|{round(show, 2)}|{1 if minus is None else -1}">{self.cur(show)}</b>'

        def pair(n, sub, card="", group=""):
            return f"{used_cell(n, card, group)}<small>{sub}</small>"

        def button(body, card, group, label, cls=""):
            return (f'<button type="button"{cls and f" class={cls}"} data-card="{escape(card)}" data-group="{escape(group)}" aria-haspopup="dialog" '
                    f'aria-label="{escape(label)}" title="{escape(label)}">{body}</button>')
        body = ""
        for name, rows in order:
            body += (f'<tr><th scope="row">{button(escape(name), "", name, name, "mxExpand")}</th>'
                     f'<td class="mxTotal">{button(pair(used(rows), self.cur(face(rows)) if face(rows) else "", "", name), "", name, name + " · Total")}</td>')
            for c in on:
                own = [r for r in rows if r["card"] == c["id"]]
                if not own:
                    body += f'<td class="{cls(c)}"></td>' if c["person"] else "<td></td>"
                    continue
                s = self.state(own)
                states.add(s)
                if all(r.get("also") for r in own):
                    text = pair(0, " + ".join(dict.fromkeys(self.offer(r) for r in own if r["year"] == max(x["year"] for x in own))), c["id"], name)
                elif s == "unknown":
                    text = f"<b>?</b><small>{self.cur(face(own))}</small>"
                elif all(r.get("award") and r["taken"] for r in own):
                    text = pair(used(own), f"{len(own)} awards" if len(own) > 1 else "Free night" if "night" in own[0]["name"].lower() else "Award", c["id"], name)
                else:
                    text = pair(used(own), self.cur(face(own)), c["id"], name)
                body += f'<td class="matrixCell {s}{c["person"] and " " + cls(c) or ""}">{button(text, c["id"], name, " · ".join(filter(None, [c["name"], name, STATES[s][0]])))}</td>'
            body += "</tr>"
        legend = "".join(f'<span class="{s}">{STATES[s][0]}</span>' for s in ("redeemed", "open", "partial", "expired", "check") if s in states)
        legend += f"<span>? {STATES['unknown'][0]}</span>" if "unknown" in states else ""
        why = self.ask("book", "How to read the coupon book", "<p>Net fee: the annual fee minus the credits and benefits you used.</p><p>Annual fee: the date under it is the next renewal.</p>"
                       "<p>Each other cell is one kind of credit on one card. The upper number is what you used, the lower one is the full face value.</p>"
                       + "".join(f'<p><span class="swatch {s}"></span>{STATES[s][1]}</p>' for s in ("redeemed", "open", "partial", "expired", "check"))
                       + f"<p>{STATES['unknown'][1]}</p><p>An empty cell: the card has no credit of this kind. Some cells show what a card also gives: phone cover, lounge entry, or a credit that comes once in some years. These are not added to the face value.</p><p>Press a cell to see each credit and until when it can be used.</p>")
        now = self.is_now(period)
        renew = {k: v for k, v in d["renewals"].items() if now}

        def row(name, tot, f):
            cells = "".join((f'<td class="{cls(c)}">' if c["person"] else "<td>") + f(c) + "</td>" for c in on)
            return f'<tr><th scope="row">{name}</th><td class="mxTotal">{tot}</td>{cells}</tr>'
        heads = ""
        for c in on:
            color = self.card_color(c["id"])
            look = f'background:linear-gradient(135deg,{mix(color, .62, "#0b0e0e")},{mix(color, .26, "#0b0e0e")})'
            pic, _ = self.pictures.get(("cards", c["id"]), (None, None))
            face_of = (f'<span class="cardFace logo {pic}"></span>' if pic
                       else f'<span class="cardFace" style="{look}">{escape(re.sub(OF, "", c["name"]))}</span>')
            side = f' class="{cls(c)}"' if c["person"] else ""
            heads += f'<th scope="col"{side}>{button(face_of + whose("", c["person"]), c["id"], "", c["name"] + " · all credits", "cardCoverage")}</th>'
        table = (f'<table style="--cards:{len(on)}"><thead><tr><th scope="col">Per card</th><th class="mxTotal" scope="col">Total</th>{heads}</tr></thead><tbody class="financial">'
                 + row("Net fee", f'{used_cell(won, minus=total)}<small>{f"<span data-covered={total}>{won / total * 100:.1f}</span>% covered" if total and won else ""}</small>',
                       lambda c: used_cell(used(c["rows"]), c["id"], minus=c["fee"]))
                 + row("Annual fee", f"<b>{self.cur(total)}</b>",
                       lambda c: f'<b>{self.cur(c["fee"])}</b><small>{"Closed" if c["closed"] and now else day(renew[c["id"]]) if c["id"] in renew else ""}</small>')
                 + row("Credits &amp; benefits used", pair(won, self.cur(face(records))), lambda c: pair(used(c["rows"]), self.cur(face(c["rows"])), c["id"])) * bool(records)  # a year with fees only says nothing about credits
                 + f'</tbody><tbody id="creditRows">{body}</tbody></table>') if on else '<p class="note">No annual fees or card credits on record.</p>'
        note = f'<p class="note" id="cardNote">No fees or credits{f" in {period}" if period else ""}: {", ".join(map(whose, idle))}.</p>' if idle else ""
        return (f'<h2>Coupon book: card fees and <span class="nb">credits{why}</span></h2><div class="mxLegend">{legend}</div>'
                f'<div class="mxScroll" role="region" aria-label="Fees and credits by card" tabindex="0">{table}</div>{note}')

    def credit_notes(self):
        """What a press on a cell of the card table opens, one piece per record."""
        out = []
        for r in self.d["records"]:
            facts = []
            if r.get("also"):
                o = r["offer"]
                facts.append(escape(r["note"].format(amount=self.cur(o[0] if isinstance(o, tuple) else o)) if not isinstance(o, str) else r["note"]))
                facts.append("Not part of the face value.")
            elif r.get("award"):
                value = f'Its estimated value is <span data-worth="{escape(r["award"])}|{r["worth"]}">{self.usd(self.worth(r["award"], r["worth"], 0))}</span>.' if r.get("worth") else ""
                covered = f'<span data-award="{r["trip"]}|{r["nights"]}">{self.cur(r["used"])}</span>'
                facts.append(f"The award covered a cost of {covered}. {value}" if r["taken"] else f"Not used yet. You can use it until {day(r['until'], True)}. {value}")
            elif r.get("estimate"):
                facts.append("Estimate: " + escape(r["note"]))
            else:
                facts.append(f"{self.cur(r['used'])} used of {self.cur(r['face'])} face value.")
                facts += [f"{self.cur(r['lost'])} expired unused."] if r["lost"] else []
                facts += [f"You can still use {self.cur(r['open'])} until {day(r['until'], True)}."] if r["open"] else []
                facts += [f"{self.cur(r['unsure'])} could not be checked."] if r["unsure"] else []
            if r.get("note") and not r.get("estimate") and not r.get("also"):
                facts.append(escape(r["note"]))
            if r.get("seen"):
                facts.append(escape(r["seen"]))
            if r["inTrips"] and r["used"]:
                facts.append("Counted in “Cash avoided”, not in “Redeemed credits &amp; benefits”.")
            if r.get("award") and r["used"]:
                facts.append("Counted in “Redeemed credits &amp; benefits”, not in “Cash avoided”.")
            title = f'<span class="ofCard">{escape(self.card[r["card"]]["name"])} · </span>{escape(r["name"])}<span class="ofYear"> · {r["year"]}</span>'
            out.append({"year": r["year"], "card": r["card"], "group": r["category"],
                        "html": f'<div class="benefitNote"><h4>{title}</h4><p class="fact">{facts[0]}</p>{"".join(f"<p>{x}</p>" for x in facts[1:])}</div>'})
        return out

    # ---- trips

    def trips(self, period):
        d = self.d
        live = [t for t in d["trips"] if not period or t["year"] == period]
        earlier = [t for t in d["trips"] if period and t["year"] < period and t["travel"] == period and not t["off"]]
        if not live and not earlier:
            return ""
        counted = [t for t in live if not t["off"]]

        def metric(name, value):
            return f"<div><small>{name}</small><b>{value}</b></div>"

        def field(t, key, name):
            v = t[key]
            text = "" if v is None else f"{v:.2f}".replace(".00", "")
            was = "No price yet" if v is None else f"It was {self.cur(v)}"
            return (f'<label>{name}<span class="price">{escape(self.symbol)}<input type="number" min="0" step="any" inputmode="decimal" autocomplete="off" data-price="{key}" value="{text}"></span>'
                    f"<small hidden>{was}</small></label>")

        def row(t, dim):
            net = None if t["normalized"] is None else t["normalized"] - (t["fees"] or 0)
            title, *rest = t["name"].split(" · ")
            look = self.program(t["program"])
            label = "".join(f" · {x}" for x in rest) + (f" · {plural(t['nights'], 'night')}" if t["nights"] and not any(re.fullmatch(r"\d+ nights?", x) for x in rest) else "")
            head = " · ".join(filter(None, [f"Booking date not on record, counted in {t['month']}" if t.get("bookedApprox") else f"Booked {t['month']}", t["when"], t["person"], "For a guest" if t["guest"] else "", look["name"], f"Paid with {t['paidWith']}" if t["paidWith"] != "—" else ""]))
            if t["off"]:
                inside = '<p class="note">Cancelled, so it does not count.</p>'
            else:
                points = f'<span data-worth="{escape(t["program"])}|{t["points"]}">{self.usd(self.worth(t["program"], t["points"], 0))}</span>' if t["points"] and look["rates"] else "—"
                cpp = '<span data-out="cpp">' + (f"{100 * net / t['points']:.2f}" if net is not None and t["points"] and not t["certificates"] else "—") + "</span>"
                worth = f'<span data-out="value">{self.cur(None if net is None else net - (t["cost"] or 0))}</span>'
                inside = ('<div class="rhFields">' + field(t, "fallback", "Cash fallback price") + field(t, "normalized", "Normalized cash price") + field(t, "fees", "Fees &amp; copay")
                          + f'</div><p class="note">The fallback price is what you would really have paid in cash. Cash avoided is that price minus fees. The normalized price is the fair price of the same room or seat, for the value of your points. '
                          f'<span class="tryIt">Your own number is better than an estimate, so you can change any of these.</span></p><p class="note">{self.price_text(t)}</p>'
                          + (f'<p class="note">{SUA}</p>' if "SUA" in t["paid"] else "")
                          + (f'<p class="note">Card benefit: {whose(" and ".join(t["cardNames"]))} gives {"this award" if t["byCard"] == 1 else "a part of this stay"} for its annual fee. So <span data-out="card">{self.cur((t["cash"] or 0) - own_cash(t))}</span> '
                             'counts in “Redeemed credits &amp; benefits”, against that fee, and not in “Cash avoided”.</p>' if t["byCard"] else "")
                          + f'<div class="rhResults">{metric("Points value", points)}{metric("Cents per point", cpp)}{metric("Value redeemed", worth)}</div>'
                          '<button type="button" class="back" data-back hidden>Undo my changes to this trip</button>')
            drawn = " drawn" if ("programs", t["program"]) in self.pictures else ""  # a square logo leaves more room than a name
            avoided = "" if t["off"] else f'<span data-out="cash">{self.cur(t["cash"] if t["byCard"] in (0, 1) else own_cash(t))}</span><small class="mine" hidden>your price</small>'
            return (f'<tbody class="rhItem{" earlier" if dim else ""}{" byCard" if t["byCard"] == 1 else ""}"{" data-excluded" if t["off"] else " data-trip=" + t["key"]}><tr class="bookLine{drawn}"><td><button type="button" class="bookToggle" aria-expanded="false">'
                    f'{self.tile(t["program"], text=look["label"])}<span class="rhName">{whose(title, t["person"])}<span class="tripLabel">{escape(label)}</span></span></button></td><td class="rhPaid">{escape(t["paid"])}{" · card benefit" if t["byCard"] else ""}</td>'
                    f'<td class="rhVal">{avoided}</td></tr><tr class="bookDetail" hidden><td colspan="3"><div class="rhBody"><small>{escape(head)}</small>{inside}</div></td></tr></tbody>')

        def block(name, rows, total=True, dim=False):
            if not rows:
                return ""
            label = f"{name} <small>{len(rows)}</small>"
            if total:
                return (f'<tbody class="rhGroup"><tr><th colspan="2" scope="rowgroup">{label}</th><td data-sum>{self.cur(sum(own_cash(t) for t in rows))}</td></tr></tbody>'
                        + "".join(row(t, dim) for t in rows))
            inner = "".join(row(t, dim) for t in rows).replace('<tbody class="rhItem', '<tbody hidden class="rhItem')
            return f'<tbody class="rhGroup"><tr><th colspan="2" scope="rowgroup"><button type="button" aria-expanded="false">{label}</button></th><td></td></tr></tbody>{inner}'
        when = f"in {period}" if period else f"since {self.with_results[0]}"
        by_date = lambda t: t["sort"]  # noqa: E731
        return (f'<h2>Trips paid with points avoided <span id="avoided">{self.cur(sum(own_cash(t) for t in counted))}</span> in cash {when}</h2><p class="note" id="changed" hidden><span></span> <button type="button" class="back" data-save>Save to my records</button></p><table id="redeemTable">'
                "<thead><tr><th>Trip</th><th>Paid with</th><th>Cash avoided</th></tr></thead>"
                + block("Still ahead", sorted((t for t in counted if t["ahead"]), key=by_date))
                + block("Trips to date", sorted((t for t in counted if not t["ahead"]), key=by_date, reverse=True))
                + block("Cancelled, not counted", [t for t in live if t["off"]], total=False)
                + block("Booked last year and counted there", sorted(earlier, key=by_date), total=False, dim=True) + "</table>")

    # ---- status

    def status(self):
        s = self.d["status"]
        if not any(s.values()):
            return ""
        bar = lambda share: f'<i style="width:{min(1, share) * 100:.2f}%"></i>'  # noqa: E731

        def when(x):
            """2027-03-31 → Mar 31, 2027; 2027-03 → Mar 2027; other words stay."""
            return day(x, True) if re.fullmatch(r"\d{4}-\d\d-\d\d", x) else f"{dt.date.fromisoformat(x + '-01'):%b %Y}" if re.fullmatch(r"\d{4}-\d\d", x) else x

        def info(g, won=False):
            tier, notes = g.get("tier"), [g.get("action"), *g["notes"]]
            body = ""
            if tier:
                gives = "".join(f"<li>{escape(b)}</li>" for b in g.get("benefits") or [])
                body += f"<h4>What it gives you</h4><ul>{gives}</ul>" if gives else "<h4>What it gives you</h4><p>The plugin has no list for this program yet.</p>"
                done = [x["text"] for x in g["lines"] if x["value"] >= x["target"]]
                how = f"You met this year’s requirement: {', '.join(done)}." if won and done else ""
                if g.get("basis"):
                    how += (" " if how else "") + f"{g['basis'].rstrip('.')}."
                since = f"You have had it since {when(g['since'])}." if g.get("since") else f"You had reached it by {when(g['reached_by'])}." if g.get("reached_by") else "The day you reached it is not on record." + (f" Your account already showed it on {day(g['seen'], True)}, the first day on record." if g.get("seen") else "")
                since += f" You qualified again by {when(g['renewed_by'])}." if g.get("renewed_by") else ""
                body += f"<h4>How and when you reached it</h4><p>{escape(how or 'How you got it is not on record.')}</p><p>{escape(since)}</p>"
                body += f"<h4>How long it lasts</h4><p>{'Valid through ' + escape(when(g['until'])) + '.' if g.get('until') else 'No end date on record.'}</p>"
            if g["lines"] and not (won and all(x["value"] >= x["target"] for x in g["lines"]) or won and g.get("until")):
                body += f"<h4>To keep {escape(tier)}</h4>" if tier else ""
                for x in g["lines"]:
                    state = "Done" if x["value"] >= x["target"] else escape(x["left"]) + " left"
                    body += (f'<div class="stBar">{bar(x["value"] / x["target"])}</div><div class="stLine"><b>{escape(x["text"])}</b>'
                             f'<span>{state}{" · " + day(g["by"]) if g.get("by") else ""}</span></div>')
                body += f'<div class="stNote">Or {escape(", or ".join(g["or"]))}</div>' if g["or"] else ""
            body += "".join(f'<div class="stNote">{escape(n)}</div>' for n in notes if n)
            if g.get("page"):
                body += f'<p><a href="{escape(g["page"])}" target="_blank" rel="noopener noreferrer">Full rules on the program’s page</a></p>'
            if g.get("benefits"):
                body += f'<p>Checked on {day(g["checked"], True)}{", also with " + escape(" and ".join(g["from"])) if g["from"] else ""}. Hotels, airlines and countries can differ.</p>'
            self.infos.append({"title": f"{g['name']} · {g.get('title') or tier}", "html": body})
            return len(self.infos) - 1

        def goal(g):
            return (f'<button type="button" class="goalBtn" data-info="{info(g)}" aria-haspopup="dialog"><span class="goalTitle">{self.tile(g["program"])}<span>{whose(g["title"])}<small>{whose(g["sub"])}</small></span></span>'
                    f'<strong>{escape(g["togo"])}</strong><span class="goalMeta">{escape(g["meta"])}</span><span class="goalRail">{bar(g["share"])}</span>'
                    f'<span class="goalAction">{escape(" ".join(filter(None, [g["action"], *(n for n in g["notes"] if n.endswith("nights."))])))}</span></button>')

        def win(g):
            """A tier named after a metal looks like it; any other tier has the program's own color."""
            look, metal = self.program(g["program"]), next((m for m in METALS if m in g["tier"].lower()), "")
            a, b = mix(look["color"], .22, "#0b0e0e"), mix(look["color"], .46, "#0b0e0e")
            style = "" if metal else f' style="background:{look.get("ground") or f"linear-gradient(120deg,{a},{b} 55%,{a})"}"'
            word, _ = self.pictures.get(("wordmarks", g["program"]), (None, None))
            if word:
                mark = ('<i class="medal"></i>' if metal in ("gold", "bronze") else "") + f'<i class="wordmark {word}"></i>'
            else:
                logo = ("programs", g["program"]) in self.pictures  # without one the name alone is enough
                mark = (self.tile(g["program"]) if logo else "") + ("" if logo and look.get("named") else f"<span>{escape(re.sub(OF, '', g['name']))}</span>")
            return (f'<button type="button" class="win{metal and " " + metal}" data-info="{info(g, True)}" aria-haspopup="dialog" aria-label="{escape(g["name"])} {escape(g["tier"])}"{style}>'
                    f'{mark}<b>{whose(g["tier"], next(iter(re.findall(OF, g["name"])), None))}</b></button>')

        def held(g):
            return f'<button type="button" class="tierBtn" data-info="{info(g)}" aria-haspopup="dialog">{self.tile(g["program"])}<span>{whose(g["name"])}<b>{escape(g["tier"])}</b></span></button>'

        def further(g):
            return (f'<div class="stItem"><div class="stLine"><strong>{self.tile(g["program"])}{whose(g["name"])}</strong><span>{whose(g["title"])}</span></div><div class="stBar">{bar(g["share"])}</div>'
                    + "".join(f'<div class="stNote">{escape(x["text"])}</div>' for x in g["lines"]) + (f'<div class="stNote">Or {escape(", or ".join(g["or"]))}</div>' if g["or"] else "")
                    + (f'<div class="stNote">By {day(g["by"], True)}</div>' if g["by"] else "") + "</div>")

        def block(title, cls, rows, f):
            return f'<h3>{title}</h3><div class="{cls}">{"".join(map(f, rows))}</div>' if rows else ""
        why = self.ask("goals", "How next goals are chosen", "<p>These are the goals that are nearly done, or that you will reach in time at the speed you are going.</p>"
                       f"<p>A goal is here when at least {sg.NEAR * 100:.0f}% of it is done. It is also here when at least {sg.EARLY * 100:.0f}% is done and your speed so far this period, if it stays the same, gets you there before the deadline.</p>"
                       "<p>All other status goals are under “Goals further away”.</p>")
        out = (block("Next goals" + why, "stActive", s["next"], goal) + block(f"Secured for {int(self.d['as_of'][:4]) + 1}", "stWins", s["wins"], win)
               + block("Other tiers you have", "stLinked", s["held"], held))
        out += f'<details><summary>Goals further away</summary><div class="stGrid">{"".join(map(further, s["further"]))}</div></details>' if s["further"] else ""
        for m in s["milestones"]:
            def reward(r):
                if r["got"]:
                    return escape(re.sub(r"\d{4}-\d\d-\d\d", lambda x: day(x[0], True), r["got"]).replace(" | ", " · "))
                lead = "Not on record what you got. It gives: " if r["reached"] else "Next: "
                return escape(lead + "; ".join(filter(None, [r["gives"], r["choose"]])) + ".")
            rows = "".join(f'<tr><td>{r["at"]}</td><td>{reward(r)}</td></tr>' for r in m["rows"])
            paths = f'<p class="note">{escape(" ".join(m["notes"]))} Spending on two cards does not add up.</p>' if m["notes"] else ""
            out += (f'<details class="steps"><summary>{whose(m["title"])} · {m["year"]}</summary>{paths}'
                    f'<table><thead><tr><th>{escape(m["unit"].capitalize())}</th><th>Received or chosen</th></tr></thead><tbody>{rows}</tbody></table></details>')
        return f'<h2>Status chase</h2><div id="statusProgress">{out}</div>'

    # ---- deadlines

    def deadlines(self):
        d = self.d
        if not d["deadlines"]:
            return ""

        def words(x):
            return f"{x['action']} {x['what']}"
        rows = "".join(f'<tr data-date="{x["date"]}"><td><b>{day(x["date"])}</b> <span>{x["date"][:4]}</span></td><td>{whose(x["program"])}</td>'
                       f'<td>{escape(words(x))}</td><td><span class="chip"></span></td></tr>' for x in d["deadlines"])
        plan = d["schedule"]
        table = "".join(f'<tr><td>{day(x["date"], True)}</td><td>{self.cur(x["amount"])}</td></tr>' for x in plan)
        extra = (f'<details><summary>{whose(plan[0]["account"])} · expiration schedule for {self.cur(sum(x["amount"] for x in plan))}</summary>'
                 f"<table><thead><tr><th>Date</th><th>Amount</th></tr></thead><tbody>{table}</tbody></table></details>") if plan else ""
        return ('<h2>Deadlines</h2><div class="filter"><div class="segments"><button type="button" data-soon="0">All</button><button type="button" data-soon="1">Next 90 days</button></div>'
                '<span id="shown" aria-live="polite"></span></div><table id="dates"><thead><tr><th>Date</th><th>Program</th><th>What to do</th><th>Time left</th></tr></thead>'
                f"<tbody>{rows}</tbody></table>{extra}")


def _hash(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


NAV = (("overview", "Overview"), ("inflow", "Sources"), ("overlap", "Coupon book"), ("redemptions", "Trips"), ("status", "Status"), ("awards", "Deadlines"))
CLOSE = '<button type="button" class="mxClose" aria-label="Close" autofocus>×</button>'


def render(data, notes=(), pictures=None):
    """notes: sentences about what could not be read, shown with what is still missing. pictures: see Page."""
    page = Page(data, pictures)
    pieces, index = [], {}

    def keep(key, text):
        if text not in index:
            index[text] = len(pieces)
            pieces.append(text)
        return key, index[text]
    views = range(len(data["valuations"]))
    book = dict(keep(f"year/{p}", page.results(p)) for p in page.periods())
    for v in views:
        wallet = page.wallet(v)
        for p in page.periods():
            book.update([keep(f"wallet/{p}/{v}", wallet if page.is_now(p) else ""), keep(f"inflow/{p}/{v}", page.flow(p, v)),
                         keep(f"overlap/{p}/{v}", page.cards(p, v))])
    book.update(keep(f"redemptions/{p}", page.trips(p)) for p in page.periods())
    start = page.latest
    first = {k: pieces[book[key]] for k, key in (("year", f"year/{start}"), ("wallet", f"wallet/{start}/0"), ("inflow", f"inflow/{start}/0"),
                                                  ("overlap", f"overlap/{start}/0"), ("redemptions", f"redemptions/{start}"))}
    now = page.is_now(start)
    first["status"], first["awards"] = page.status(), page.deadlines()
    show = {k: bool(v) and (now or k not in ("status", "awards")) for k, v in first.items()}
    show["overview"] = show["year"] or show["wallet"]

    def section(key, label="", extra=""):
        return f'<section id="{key}"{label and f" aria-label={label}"}{"" if show[key] else " hidden"}><div class="piece">{first[key]}</div>{extra}</section>'
    options = "".join(f'<option value="{p}"{" selected" if p == start else ""}>{p or f"{page.years[0]}–{page.years[-1]}"}</option>' for p in page.periods())
    values = "".join(f'<option value="{i}"{" selected" if not i else ""}>{escape(v["name"])}</option>' for i, v in enumerate(data["valuations"]))
    lines = [n for n in notes if n] + [m["text"] for m in data["missing"]]
    missing = (f'<details id="coverage"><summary>What is still missing · {len(lines)}</summary>{"".join(f"<p>{escape(x)}</p>" for x in lines)}</details>' if lines else "")
    who = " and ".join(data.get("incomplete") or [])
    partial = (f'<p class="lead" id="incomplete"><strong>Incomplete:</strong> {escape(who)} is not connected. The report has only what Player 1’s own data shows about {escape(who)}.</p>' if who else "")
    script_data = {"pieces": pieces, "book": book, "start": start, "years": page.years, "resultYears": page.with_results, "symbol": page.symbol, "rate": data["rate"],
                   "rates": {k: p["rates"] for k, p in data["programs"].items() if p["rates"]}, "credits": page.credit_notes(), "infos": page.infos,
                   "results": {str(y): page.result(y) for y in page.with_results}, "cards": {k: c["name"] for k, c in page.card.items()}, "why": {k: f'<p><span class="swatch {k or "partial"}"></span>{t}</p>' for k, (_, t) in STATES.items()},
                   "trips": {t["key"]: {"year": t["year"], "name": t["name"], "month": t["month"], "cash": t["cash"], "byCard": t["byCard"], "cost": t["cost"] or 0, "mine": t["price"] == "person",
                                        "points": 0 if t["certificates"] else t["points"], "was": [t["fallback"], t["normalized"], t["fees"]]} for t in data["trips"] if not t["off"]},
                   "awards": [{"year": r["year"], "card": r["card"], "group": r["category"], "trip": r["trip"], "nights": r["nights"], "used": r["used"]} for r in data["records"] if r.get("trip")]}
    css = (ASSETS / "fw-tokens.css").read_text(encoding="utf-8") + (ASSETS / "report.css").read_text(encoding="utf-8")
    css += "".join(f".{name}{{-webkit-mask-image:url({src});mask-image:url({src})}}" if part == "wordmarks" else f".{name}{{background-image:url({src})}}"
                   for (part, _), (name, src) in page.pictures.items())
    js = (ASSETS / "report.js").read_text(encoding="utf-8")
    payload = json.dumps(script_data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    policy = f"default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src {_hash(js)}; base-uri 'none'; form-action 'none'"
    checked = f" · Point values checked {day(data['valuationsChecked'], True)}" if data.get("valuationsChecked") else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Points and miles</title>
<style>{css}</style></head>
<body><main>
<div class="bar"><h1>Points and miles <label for="reportPeriod">Period</label><select id="reportPeriod" autocomplete="off">{options}</select> <span class="by">(valued by <label for="pwChoice">Source of point values</label><select id="pwChoice" autocomplete="off">{values}</select>)</span></h1>
<nav aria-label="Sections"><div class="links">{"".join(f'<a href="#{k}"{"" if show[k] else " hidden"}>{n}</a>' for k, n in NAV)}</div></nav></div>
<p class="lead previewNote">The menus and pop-ups can’t run here, so this shows {start} valued by {escape(data["valuations"][0]["name"])}. For the rest, allow scripts or open the saved file in another browser.</p>
{partial}<p class="lead" id="noResult" hidden></p>
<div id="overview"{"" if show["wallet"] else ' class="alone"'}>{section("year")}{section("wallet", "Balances")}</div>
{section("inflow")}
{section("overlap")}
{section("redemptions")}
{section("status")}
{section("awards")}
{missing}
<footer>Version {data["version"]} · Data as of {day(data["as_of"], True)}{checked}<br>Trip prices and the cashback rate are assumptions, and you can change them. A changed rate affects this view only. Points sources under 1% are left out of the diagram.</footer>
<dialog id="details" aria-labelledby="detailsTitle"><div class="mxHead"><h3 id="detailsTitle"></h3>{CLOSE}</div><div id="detailsBody"></div></dialog>
</main>
<script type="application/json" id="data">{payload}</script>
<script>{js}</script>
</body></html>
"""
