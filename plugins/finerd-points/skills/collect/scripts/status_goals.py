"""Elite status: what the household holds, what it earned this year, and what is within reach (Python 3.9+).

Tier rules come from facts/status.json, card spending goals from the thresholds in facts/cards, and progress from
the numbers the programs' own pages showed (observations). A goal is «next» when it is nearly done or this year's
pace reaches it in time; the rest is listed as further away. Nothing is projected from numbers nobody recorded."""
import datetime as dt
import re

import fpfacts as ff
import fpledger as fl

NAME_FIELDS = ("status_tier", "status", "elite_status", "tier")
UNTIL_FIELDS = ("status_valid_until", "status_expiry", "status_through_month")
SINCE_FIELDS = ("status_since", "status_reached_on")
BASIS_FIELDS = ("status_basis",)
BY_FIELDS = ("status_reached_by",)      # reached on that day or before it: an email or a page of that day shows it
AGAIN_FIELDS = ("status_renewed_by",)   # qualified again, on that day or before it
DEADLINE_FIELDS = ("qualification_deadline", "collection_year_end")
BASE = re.compile(r"\b(member|basic|base|blue|classic|cl[aá]sica|burgundy|trueblue|none|no status)\b", re.I)
NEAR = .85      # this far along is worth showing whatever the pace
EARLY = .2      # below this the pace says too little


def money(n):
    return f"${n:,.0f}"


def amount(n, metric):
    return money(n) if metric.get("money") else f"{n:,.0f}"


def words(n, metric):
    label = metric["label"]
    if metric.get("money"):
        return f"{money(n)} {label}"
    return f"{n:,.0f} {label[:-1] if n == 1 and label.endswith('s') else label}"


def day_words(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def _period(rule, aid, led, obs, today):
    """(start, end) of the period progress counts in; end None when the program states none."""
    end = next((o["value"] for f in DEADLINE_FIELDS for o in [fl.current(led, f"account:{aid}", f, obs)] if o), None)
    if not end and rule.get("period_ends"):
        m, d = map(int, rule["period_ends"].split("-"))
        end = dt.date(today.year, m, d)
        if end < today:
            end = dt.date(today.year + 1, m, d)
        end = end.isoformat()
    if not end or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(end)):
        return None, None
    e = dt.date.fromisoformat(end)
    return (e - dt.timedelta(days=364)), e


def _values(rule, aid, led, obs, today, end):
    year = str(today.year)
    cycle = str(end.year if end else today.year)
    out = {}
    for key, m in rule["metrics"].items():
        for f in m["fields"]:
            o = fl.current(led, f"account:{aid}", f.replace("{year}", year).replace("{cycle}", cycle), obs)
            if o and isinstance(o["value"], (int, float)) and not isinstance(o["value"], bool):
                out[key] = o["value"]
                break
    return out


def _path(tier, values):
    """The way to a tier with the most done, as (share done, {metric: target})."""
    known = [p for p in tier["any_of"] if any(k in values for k in p)] or tier["any_of"][:1]
    share = [(min(min(1, values.get(k, 0) / t) for k, t in p.items()), -i, p) for i, p in enumerate(known)]
    best = max(share, key=lambda x: x[:2])
    return best[0], best[2]


def lasts(until, year):
    """Does a tier valid until this day (or month) hold through the whole of that year?"""
    return bool(until and re.fullmatch(r"\d{4}-\d\d(-\d\d)?", until) and (until if len(until) == 10 else until + "-31") >= f"{year}-12-31")


def with_cards(led, catalog, person, today):
    """{(program, tier): card id}: the tiers that come with the cards this person holds."""
    out = {}
    for c in led["cards"]:
        if c.get("person") != person or c.get("closed_on"):
            continue
        for b in (catalog["cards"].get(c.get("catalog_ref") or "") or {}).get("benefits", []):
            g = b.get("gives") or {}
            if g.get("what") == "status" and ff._active(b, today):
                out.setdefault((g["program"], fl.plain_tier(g["tier"])), c["id"])
    return out


def _reached(led, subj, obs, card=None):
    """When and how a tier was reached, as far as the ledger says: a recorded date or way, what was noted with the
    status, the card it comes with, and the first day it was seen. What was recorded for an earlier tier does not count."""
    now = next((o for f in NAME_FIELDS for o in [fl.current(led, subj, f, obs)] if o), None)
    other = max((o["as_of"] for o in obs if now and o["subject"] == subj and o["field"] in NAME_FIELDS and
                 fl.plain_tier(o["value"]) != fl.plain_tier(now["value"]) and o["as_of"] < now["as_of"]), default="")
    get = lambda fields: next((o for f in fields for o in [fl.current(led, subj, f, obs)] if o and o["as_of"] > other), None)  # noqa: E731
    since, by, again, basis = get(SINCE_FIELDS), get(BY_FIELDS), get(AGAIN_FIELDS), get(BASIS_FIELDS)
    seen = sorted(o["as_of"] for o in obs if now and o["subject"] == subj and o["field"] in NAME_FIELDS and
                  fl.plain_tier(o["value"]) == fl.plain_tier(now["value"]))
    return {"since": str(since["value"]) if since else None, "seen": seen[0] if seen else None, "account": subj[8:],
            "reached_by": str(by["value"]) if by else None, "renewed_by": str(again["value"]) if again else None,
            "basis": str(basis["value"]) if basis else f"It comes with {card}" if card else (now or {}).get("note")}


def _gives(rule, tier):
    src = [s for k, s in rule["sources"].items() if k not in (rule.get("milestones") or {}).get("sources", ())]
    return {"benefits": tier.get("benefits") or [], "page": rule.get("page"),
            "from": sorted({s["publisher"] for s in src if s["kind"] != "program"}), "checked": max(s["checked_on"] for s in src)}


def in_reach(value, target, start, end, today):
    if not target or value >= target:
        return False
    if value / target >= NEAR:
        return True
    if not start or not end or value / target < EARLY:
        return False
    gone = max((today - start).days, 30)
    return value + value / gone * max((end - today).days, 0) >= target


def _lines(path, values, rule):
    return [{"label": rule["metrics"][k]["label"], "value": values.get(k, 0), "target": t, "money": rule["metrics"][k]["money"],
             "text": f"{amount(values.get(k, 0), rule['metrics'][k])} of {words(t, rule['metrics'][k])}",
             "left": words(max(t - values.get(k, 0), 0), rule["metrics"][k])} for k, t in path.items()]


def compute(led, catalog, today, spend_in=None, label=None, renewals=None, cards=None):
    """spend_in(card, start, end) → net purchases or None; label(program name, person) → the name to show;
    renewals: {card id: next annual fee date}, the card year when the ledger has no anniversary;
    cards: {card id: the name to show}."""
    rules = (catalog.get("status") or {}).get("programs", {})
    obs = [o for o in fl.active_observations(led) if o["as_of"] <= today.isoformat()]
    label = label or (lambda name, person: name)
    cards = cards or {c["id"]: c["nickname"] for c in led["cards"]}
    spend_in = spend_in or (lambda card, start, end: None)
    nxt, wins, held, further, milestones = [], [], [], [], []
    boosts = _card_boosts(led, catalog, today, spend_in, cards)
    for a in led["accounts"]:
        rule = rules.get(a["program"])
        subj = f"account:{a['id']}"
        now = next((o["value"] for f in NAME_FIELDS for o in [fl.current(led, subj, f, obs)] if o), None)
        until = next((str(o["value"]) for f in UNTIL_FIELDS for o in [fl.current(led, subj, f, obs)] if o), None)
        came = with_cards(led, catalog, a["person"], today).get((a["program"], fl.plain_tier(now)))
        card = cards.get(came) if came else None
        if not rule:
            if now and isinstance(now, str) and not BASE.search(now):
                held.append({"program": a["program"], "name": label(a["program"].replace("-", " ").title(), a["person"]), "tier": now,
                             "until": until, "lines": [], "or": [], "notes": [], **_reached(led, subj, obs, card)})
            continue
        name = label(rule["name"], a["person"])
        start, end = _period(rule, a["id"], led, obs, today)
        values = _values(rule, a["id"], led, obs, today, end)
        rank = next((i for i, t in enumerate(rule["tiers"]) if now and fl.plain_tier(t["name"]) == fl.plain_tier(now)), None)
        if rank is None and now is None and values:  # no tier recorded, but the numbers say it
            rank = max((i for i, t in enumerate(rule["tiers"]) if _path(t, values)[0] >= 1), default=None)
        by = f" · by {day_words(end.isoformat())}" if end else ""
        milestones += _milestones(led, rule, subj, name, a["program"], values, obs, today.year, boosts, a["person"])
        base = {"program": a["program"], "name": name, "by": end.isoformat() if end else None}
        if rank is not None:
            tier = rule["tiers"][rank]
            share, path = _path(tier, values)
            entry = {**base, "tier": tier["name"], "until": until, "lines": _lines(path, values, rule),
                     "or": [" and ".join(f"{amount(values.get(k, 0), rule['metrics'][k])} of {words(t, rule['metrics'][k])}"
                                         for k, t in p.items()) for p in tier["any_of"] if p is not path],
                     "share": round(share, 4), "notes": [], **_reached(led, subj, obs, card), **_gives(rule, tier)}
            # numbers secure next year only where the program counts by a fixed year; elsewhere only its own end date does
            (wins if values and share >= 1 and rule.get("period_ends") or lasts(until, today.year + 1) else held).append(entry)
        elif now and isinstance(now, str) and not BASE.search(now):
            held.append({**base, "tier": now, "until": until, "lines": [], "or": [], "notes": [], "page": rule.get("page"), **_reached(led, subj, obs, card)})
        goals = []
        ahead = rule["tiers"][(-1 if rank is None else rank) + 1:]
        if ahead and values:
            goals.append((ahead[0]["name"], ahead[0], None))
        ev = rule.get("every")
        if ev and values.get(ev["metric"], 0) >= ev["from"] - ev["step"]:
            n = int(values[ev["metric"]] // ev["step"] + 1) * ev["step"]
            if n <= ev["to"] and not any(n == t for tier in ahead[:1] for p in tier["any_of"] for t in p.values()):
                goals.append((ev["name"].format(n=n), {"any_of": [{ev["metric"]: n}]}, rule.get("note")))
        for title, tier, note in goals:
            share, path = _path(tier, values)
            lines = _lines(path, values, rule)
            worst = min(lines, key=lambda x: min(1, x["value"] / x["target"]))
            key = next(k for k, t in path.items() if rule["metrics"][k]["label"] == worst["label"])
            goal = {**base, "title": title, "sub": name + by, "share": round(share, 4), "togo": worst["left"] + " to go",
                    "meta": worst["text"], "lines": lines, "tier_now": rule["tiers"][rank]["name"] if rank is not None else None,
                    "or": [" and ".join(f"{amount(values.get(k, 0), rule['metrics'][k])} of {words(t, rule['metrics'][k])}"
                                        for k, t in p.items()) for p in tier["any_of"] if p is not path],
                    "action": note or "", "notes": boosts.get((a["program"], a["person"], key), [])}
            reach = all(x["value"] >= x["target"] or in_reach(x["value"], x["target"], start, end, today) for x in lines)
            (nxt if reach else further).append(goal)
    nxt += _card_goals(led, catalog, obs, today, spend_in, label, renewals or {}, cards)
    nxt.sort(key=lambda g: (-g["share"], g["title"]))
    wins.sort(key=lambda g: g["name"])
    held.sort(key=lambda g: (-(rules.get(g["program"], {}).get("tiers") or [{}]).__len__(), g["name"]))
    further.sort(key=lambda g: (-g["share"], g["name"]))
    return {"next": nxt, "wins": wins, "held": held, "further": further, "milestones": milestones}


def _milestones(led, rule, subj, name, program, values, obs, year, boosts, person):
    """The program's rewards on the way: what was received or chosen for each step reached, and what the next one gives."""
    m = rule.get("milestones")
    done = values.get(m["metric"]) if m else None
    if done is None:
        return []
    listed = {r["at"]: r for r in m["years"].get(str(year), [])}
    said = {int(o["field"].rsplit("_", 1)[1]): fl.current(led, subj, o["field"], obs)["value"] for o in obs
            if o["subject"] == subj and re.fullmatch(rf"milestone_{year}_\d+", o["field"])}
    ahead = min((n for n in listed if n > done), default=None)
    rows = [{"at": n, "reached": n <= done, "got": str(said[n]) if n in said else None,
             "gives": listed.get(n, {}).get("gives"), "choose": listed.get(n, {}).get("choose")}
            for n in sorted({*said, *listed}) if n <= done or n in said or n == ahead]
    if not any(r["reached"] or r["got"] for r in rows):
        return []
    return [{"program": program, "name": name, "title": m["title"], "unit": rule["metrics"][m["metric"]]["label"], "year": year, "rows": rows,
             "notes": boosts.get((program, person, m["metric"]), [])}]


def _windows(card, t, today, renewal=None):
    if t["period"] == "calendar_year":
        return dt.date(today.year, 1, 1), dt.date(today.year, 12, 31)
    anniv = ff.card_anniversary(card) or (renewal or "")[5:] or None
    if t["period"] == "card_year" and anniv:
        _, start, end = ff.period_of("card_year", today, anniv)
        return start, end
    return None, None


def _card_goals(led, catalog, obs, today, spend_in, label, renewals, cards):
    """A card's spending target that brings something, while it is not reached yet and still in reach."""
    out = []
    for c in led["cards"]:
        cf = catalog["cards"].get(c.get("catalog_ref") or "")
        if not cf or c.get("closed_on"):
            continue
        for t in cf.get("thresholds", []):
            start, end = _windows(c, t, today, renewals.get(c["id"]))
            if not t.get("goal") or not start:
                continue
            seen = fl.current(led, f"card:{c['id']}", f"eligible_spend_{today.year}", obs) if t["period"] == "calendar_year" else None
            value = seen["value"] if seen else spend_in(c, start, end)
            if not isinstance(value, (int, float)) or not in_reach(value, t["spend"], start, end, today):
                continue
            gone, left = max((today - start).days, 1), max((end - today).days, 0)
            pace = value + value / gone * left
            says = t.get("benefit") or t["unlocks"]
            if value / t["spend"] < NEAR:
                says += f" On track: this year's pace reaches {money(pace)}."
            by = f"{end:%b} {end.day}" if end.year == today.year else f"{end:%b %Y}"
            out.append({"program": cf.get("rewards_program") or "", "name": label(cf["name"], c.get("person")), "by": end.isoformat(),
                        "title": t["goal"], "sub": f"{cards[c['id']]} · by {by}",
                        "share": round(value / t["spend"], 4), "togo": f"{money(t['spend'] - value)} to go",
                        "meta": f"{money(value)} of {money(t['spend'])} spent", "action": says, "tier_now": None, "or": [],
                        "lines": [{"label": "spent", "value": value, "target": t["spend"], "money": True,
                                   "text": f"{money(value)} of {money(t['spend'])}", "left": money(t["spend"] - value)}],
                        "notes": [t["unlocks"]] + ([f"From the issuer's own tracker, {day_words(seen['as_of'])}."] if seen else [])})
    return out


def _card_boosts(led, catalog, today, spend_in, cards):
    """How much more spending on a card brings the next elite nights of its program."""
    out = {}
    for c in led["cards"]:
        cf = catalog["cards"].get(c.get("catalog_ref") or "")
        if not cf or c.get("closed_on"):
            continue
        for t in cf.get("thresholds", []):
            if not t.get("adds"):
                continue
            value = spend_in(c, dt.date(today.year, 1, 1), dt.date(today.year, 12, 31))
            if value is None:
                continue
            left = t["spend"] - value % t["spend"]
            n = t["adds"]["amount"]
            out.setdefault((cf["rewards_program"], c.get("person"), t["adds"]["metric"]), []).append(
                f"{money(left)} more on {cards[c['id']]} adds {n} nights.")
    return out
