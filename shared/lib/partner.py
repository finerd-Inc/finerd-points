#!/usr/bin/env python3
"""A household of two: each collects on their own computer, and one hands the other a file about points only
(Python 3.9+, standard library only; `references/partner-file.md`).

Usage:
  partner.py export --folder <folder> [--spending yes|no] [--out <file>.html]
      the file for the other person: a page that shows everything in it and is itself the file. Without --spending it first
      gives the one question to ask the person: may the file carry the rough total they spent with points cards
  partner.py merge --folder <folder> --file <file> [--person p2] [--name <first name>] --out <batch>.json
      a batch that adds the file to this ledger, for `ledger.py preview` and `apply`; it writes nothing itself

The file is built from the lists in SECTIONS and from nothing else. A card transaction, a shop, the
spending of one card, a name, a card or member number has no place there, and `check` refuses a file that holds anything more.
"""
import argparse
import datetime as dt
import hashlib
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpledger as fl  # noqa: E402

FORMAT = "finerd-points/partner@1"
ID, TEXT, DATE, NUM, INT, BOOL, ANY = "id", "text", "date", "num", "int", "bool", "any"
MONEY = {"currency": TEXT, "fx_rate": NUM, "fx_source": TEXT}
TRIP = {"kind": ID, "description": TEXT, "booked_on": DATE, "booked_approx": BOOL, "starts_on": DATE, "ends_on": DATE, "nights": INT, "points": INT,
        "certificates": INT, "wallet_credit": NUM, "paid_with": TEXT, "fees": NUM, "normalized": NUM, "fallback": NUM, "price_source": ID, **MONEY,
        "status": ID, "cancelled_on": DATE, "cancellation_fee": NUM, "for_guest": BOOL, "purpose": ID, "cabin": ID, "priced_cabin": ID, "hours": NUM,
        "overnight": BOOL}
CARD = {"catalog_ref": ID, "segment": ID, "rewards": ID, "opened_on": DATE, "held_from": DATE, "anniversary": TEXT, "closed_on": DATE}
# section: (heading on the page, what may stand in one row, what must)
SECTIONS = {
    "programs": ("Programs", {"ref": ID, "program": ID, "name": TEXT, "unit": TEXT}, ("ref", "program", "name", "unit")),
    "balances": ("Balances, status and dates of these programs", {"account": ID, "what": ID, "value": ANY, "unit": TEXT, "as_of": DATE}, ("account", "what", "value", "as_of")),
    "histories": ("How far the points history of each program was read", {"account": ID, "state": ID, "from": DATE, "to": DATE}, ("account", "state")),
    "earned": ("Points earned in a year, by source", {"account": ID, "year": INT, "source": ID, "points": INT}, ("account", "year", "source", "points")),
    "spending": ("Rough total spent with points cards in a year", {"year": INT, "segment": ID, "amount": NUM, "currency": TEXT, "partial": BOOL}, ("year", "segment", "amount", "currency")),
    "points_out": ("Points that left an account", {"account": ID, "date": DATE, "points": INT, "kind": ID}, ("account", "date", "points", "kind")),
    "awards": ("Free nights and other awards not used yet", {"account": ID, "ref": ID, "type": TEXT, "issued_on": DATE, "expires_on": DATE, "value_cap": ANY},
               ("account", "ref", "type")),
    "trips": ("Trips paid with points or awards", {"ref": ID, "program": ID, **TRIP}, ("ref", "program", "booked_on", "points", "fees", "status")),
    "bought_points": ("Points bought", {"ref": ID, "program": ID, "date": DATE, "points": INT, "amount": NUM, **MONEY, "for_partner": BOOL}, ("ref", "date")),
    "cards": ("Cards", {"ref": ID, "name": TEXT, **CARD, "closed": BOOL}, ("ref", "name")),
    "annual_fees": ("Annual fees of these cards", {"ref": ID, "card": ID, "date": DATE, "amount": NUM, **MONEY}, ("ref", "card", "date", "amount", "currency")),
    "benefits": ("Card benefits used", {"card": ID, "benefit": ID, "name": TEXT, "period": TEXT, "what": ID, "value": ANY, "of": NUM, "until": DATE},
                 ("card", "benefit", "period", "what", "value")),
}
LATER = {"histories", "points_out", "earned", "spending", "spending_shared"}  # files made before 30 December 2026 do not have all of them
HEAD = {"format": TEXT, "made_on": DATE, "from": DATE, "currency": TEXT, "ledger": ID, "spending_shared": BOOL, "not_read": None}
LEFT_OUT = ("card transactions and shops", "how much was spent on any single card", "cash back", "trips paid with money", "how many points each purchase or stay earned",
            "names, card numbers, member numbers and booking numbers")
WORDS = {"normalized": "price of the same trip", "fallback": "what you would have paid", "of": "allowance", "wallet_credit": "paid from a wallet", "for_guest": "for somebody else",
         "for_partner": "for your partner's account", "partial": "not the whole year", "booked_approx": "booking date not exact", "hours": "hours in the air"}  # headings the field names do not explain
LIMIT, ROWS = 200, 5000
REASON = "From their own file of {day}"
QUESTION = {
    "question": "May the file also say roughly how much you spent with points cards in each year? It is one number a year for personal cards and one for business cards, rounded to hundreds, "
                "with no shops and no purchases. Your partner's report uses it for one line: what a plain cashback card would have paid you both on the same spending.",
    "options": ["Yes, add the rough total", "No, leave it out"],
    "if_no": "The file has no total, and the report says that your part of this line is missing."}


def _ref(led, ident):
    """The same record has the same name in every file of one ledger, and the name says nothing."""
    return "r" + hashlib.sha256(f"{led['ledger_id']}|{ident}".encode()).hexdigest()[:12]


def _day(text):
    return dt.date.fromisoformat(str(text)[:10])


def _apart(a, b):
    return abs((_day(a) - _day(b)).days) if a and b else 10 ** 6


# ---------------------------------------------------------------- what may be in the file

def check(doc):
    """Refuse everything that SECTIONS does not name: the same check stands before a file is written and before one is read."""
    def refuse(why):
        raise fl.LedgerError(f"This is not a file finerd points can use: {why}.")

    def fits(kind, v):
        if kind == ANY:
            return isinstance(v, (bool, int, float)) or fits(TEXT, v)
        if kind == BOOL:
            return isinstance(v, bool)
        if kind in (NUM, INT):
            return isinstance(v, int if kind == INT else (int, float)) and not isinstance(v, bool) and 0 <= v < 1e12
        if not isinstance(v, str) or not v or len(v) > LIMIT:
            return False
        return fl.is_date(v) if kind == DATE else bool(fl.ID_RE.match(v)) if kind == ID else "\n" not in v
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        refuse(f"its format is not {FORMAT}")
    if set(doc) | LATER != set(HEAD) | set(SECTIONS):
        refuse("its parts are " + ", ".join(sorted(map(str, set(doc) ^ (set(HEAD) | set(SECTIONS))))[:5]) + " more or less than they should be; a file from a newer version needs the plugin updated here first")
    for k, kind in HEAD.items():
        if kind and (k in doc or k not in LATER) and not fits(kind, doc[k]):
            refuse(f"{k} is not readable")
    if not isinstance(doc["not_read"], list) or not all(fits(TEXT, x) for x in doc["not_read"]):
        refuse("not_read is a list of short texts")
    for name, (_, may, must) in SECTIONS.items():
        rows = doc.get(name, [])
        if not isinstance(rows, list) or len(rows) > ROWS:
            refuse(f"{name} is not a list")
        for r in rows:
            if not isinstance(r, dict) or set(r) - set(may) or set(must) - set(r):
                refuse(f"a row of {name} has {', '.join(sorted(map(str, set(r) - set(may)))) or 'too little'}" if isinstance(r, dict) else f"a row of {name} is not a row")
            for k, v in r.items():
                if not fits(may[k], v):
                    refuse(f"{k} in {name} is not readable")
    accounts, cards = {r["ref"] for r in doc["programs"]}, {r["ref"] for r in doc["cards"]}
    if any(r["account"] not in accounts for r in doc["balances"] + doc["awards"] + doc.get("histories", []) + doc.get("points_out", []) + doc.get("earned", [])) or any(r["card"] not in cards for r in doc["annual_fees"] + doc["benefits"]):
        refuse("a row names a program or card that is not in the file")
    import points_flow as pf
    if any(r["source"] not in pf.SOURCES or not 2000 <= r["year"] <= 2100 for r in doc.get("earned", [])):
        refuse("a yearly total has a source or a year that does not exist")
    if doc.get("spending") and not doc.get("spending_shared") or any(r["segment"] not in ("personal", "business") or not 2000 <= r["year"] <= 2100 for r in doc.get("spending", [])):
        refuse("it holds a total of spending that was not agreed to or is not readable")
    return doc


def _program_facts(led, a, rule):
    """What the program's own page says about points, status and dates. Money spent toward a status is left out."""
    import report_data as rd
    import status_goals as sg
    subj, obs = f"account:{a['id']}", fl.active_observations(led)
    now = {f: fl.current(led, subj, f, obs) for f in dict.fromkeys(o["field"] for o in obs if o["subject"] == subj)}
    DAYS = sg.SINCE_FIELDS + sg.BY_FIELDS + sg.AGAIN_FIELDS
    counted = [re.compile("^" + re.escape(f).replace(r"\{year\}", r"\d{4}").replace(r"\{cycle\}", r"[\d_-]+") + "$")
               for m in (rule or {}).get("metrics", {}).values() if not m["money"] for f in m["fields"]]
    wanted = {"balance"}
    for f, o in now.items():
        dated = rd.DATED.match(f)
        if f in DAYS or f in sg.NAME_FIELDS + sg.UNTIL_FIELDS or rd.WHOLE.search(f) or any(rx.match(f) for rx in counted) or re.match(r"Choose by \d{4}-\d\d-\d\d", str(o["value"])):
            wanted.add(f)
        elif dated:
            stem = dated[1]
            wanted |= {f, f"{stem}_count", f"{stem}s", f"{stem}_coupons", f"{stem}_balance", f"{stem}_available"}
        elif re.fullmatch(r"cash_(expiration|remaining)_20\d\d_\d\d", f):
            wanted.add(f)
    out = []
    for f in sorted(wanted & set(now)):
        v = now[f]["value"]
        choose = re.match(r"Choose by \d{4}-\d\d-\d\d", str(v))
        v = choose[0] if choose else v
        if isinstance(v, (int, float)) and v >= 0 or fl.is_date(v) or choose or isinstance(v, str) and f in sg.NAME_FIELDS + sg.UNTIL_FIELDS and len(v) <= 40:
            out.append({"what": f, "value": v, "as_of": now[f]["as_of"]})
    return out


def spent(led, catalog, accounts, txns, today):
    """The person's own rough totals: one number for a year and a kind of card, rounded to hundreds. The same spending as in their own report."""
    import report_data as rd
    names, sums = rd.Names(led, catalog), {}
    mine = {c["id"] for c in led["cards"] if c.get("person") in (None, names.owner)}
    start = str(led["_meta"]["setup"].get("history_from") or f"{today.year - 1}-01-01")
    for year in range(int(start[:4]), today.year + 1):
        for x in rd.money(led, catalog, names, accounts, txns, today, year)["spend"]:
            if x["card"] in mine:
                r = sums.setdefault((year, x["segment"]), {"amount": 0, "partial": False})
                r["amount"], r["partial"] = r["amount"] + x["amount"], r["partial"] or x["partial"]
    money = led["_meta"]["setup"]["report_currency"]
    return [{"year": y, "segment": s, "amount": round(r["amount"] / 100) * 100, "currency": money, **({"partial": True} if r["partial"] else {})}
            for (y, s), r in sorted(sums.items()) if r["amount"] >= 50]


def export(led, catalog, accounts, txns, today, unread=(), spending=None):
    """The file as data. led, accounts and txns are what the report is built from (`report.inputs`). spending: the person's answer to
    QUESTION; only True puts the totals in."""
    import credits as crd
    import lookups as lk
    import points_flow as pf
    import progress as pg
    import report_data as rd
    names = rd.Names(led, catalog)
    me, start = names.owner, str(led["_meta"]["setup"].get("history_from") or f"{today.year - 1}-01-01")
    shops = {" ".join(str(t.get(k) or "").lower().split()) for t in txns for k in ("description", "merchant")} - {""}
    persons = [w for w, _ in names.words]

    def plain(text, instead):
        """Free text without names and numbers; a text taken over from a card transaction names a shop and is replaced."""
        text = fl.clean_text(text, LIMIT)
        if " ".join(text.lower().split()) in shops:
            return instead
        for w in persons:
            text = re.sub(rf"\b{re.escape(w)}('s)?\b", "…", text, flags=re.I)
        return re.sub(r"(?<![\d,.])(?!20\d\d\b)\d{4}(?![\d,.]| (points|miles|avios))\b|\d{5,}(?!,)(?! (points|miles|avios))", "…", text).strip() or instead

    def row(section, r):
        may = SECTIONS[section][1]
        return {k: r[k] for k in may if r.get(k) not in (None, "")}

    def foreign(r):
        return {k: v for k, v in r.items() if k not in MONEY or k == "currency" or r.get("currency") != report}
    report = led["_meta"]["setup"]["report_currency"]
    doc = {"format": FORMAT, "made_on": today.isoformat(), "from": start, "currency": report, "ledger": _ref(led, "ledger"),
           "spending_shared": spending is True, "not_read": [plain(x, "a program") for x in unread], **{s: [] for s in SECTIONS}}
    rules = (catalog.get("status") or {}).get("programs", {})
    if spending is True:
        doc["spending"] = [row("spending", x) for x in spent(led, catalog, accounts, txns, today)]
    segments = {c["id"]: rd.sp.card_segment(c, catalog) for c in led["cards"]}
    earns = {c["id"]: (catalog["cards"].get(c.get("catalog_ref") or "") or {}).get("rewards_program") for c in led["cards"]}
    earned = {}
    for y, source, aid, n in pf.flow(led, today, {me}, (), segments, txns, earns)["rows"]:
        if y >= int(start[:4]):
            key = (aid, y, "unknown" if source == "unsorted" else source)
            earned[key] = earned.get(key, 0) + n
    gone, links = pf.histories(led), pg._links(led)[0]
    mine = [a for a in led["accounts"] if a["person"] == me and names.key(a["program"]) not in names.cash]
    for a in mine:
        ref = _ref(led, a["id"])
        doc["programs"].append(row("programs", {"ref": ref, "program": a["program"], "name": names.program(a["program"]), "unit": a["unit"]}))
        doc["balances"] += [row("balances", {"account": ref, "unit": a["unit"] if x["what"] == "balance" else None, **x}) for x in _program_facts(led, a, rules.get(a["program"]))]
        h = pg._history(links.get(a["id"], []), start)
        doc["histories"].append(row("histories", {"account": ref, "state": h["state"], "from": h.get("from"), "to": h.get("to")}))
        doc["earned"] += [row("earned", {"account": ref, "year": y, "source": s, "points": round(n)}) for (aid, y, s), n in sorted(earned.items()) if aid == a["id"] and round(n) > 0]
        for x in pf.account_rows(gone.get(a["id"], [])):
            if x["points"] < 0 and fl.is_date(x["date"]) and start <= x["date"] <= today.isoformat():  # no text: at a bank it can name a shop
                kind = ("transfer" if x["type"] == "transfer_out" or pf.MOVED.search(x["text"]) else "booking" if x["type"] in pf.AWARD_TYPES or pf.PORTAL.search(x["text"]) else "other")
                doc["points_out"].append(row("points_out", {"account": ref, "date": x["date"], "points": round(-x["points"]), "kind": kind}))
        for c in led["certificates"]:
            state, until = (fl.current(led, f"certificate:{c['id']}", f) for f in ("state", "expires_on"))
            until = until["value"] if until else c.get("expires_on")
            if c["account"] == a["id"] and not (state and state["value"] in ("used", "expired")) and not (until and until < today.isoformat()):
                doc["awards"].append(row("awards", {**c, "account": ref, "ref": _ref(led, c["id"]), "type": plain(c["type"], "Award"), "expires_on": until}))
    for r in led["redemptions"]:
        if r["person"] == me and r["booked_on"] >= start:
            what = f"{(r.get('kind') or 'trip').capitalize()} with {names.program(r['program'])}"
            doc["trips"].append(row("trips", foreign({**r, "ref": _ref(led, r["id"]), "description": plain(r.get("description"), what), "fx_source": plain(r.get("fx_source"), ""),
                                                      "paid_with": plain(r.get("paid_with"), "")})))
    acc, bought = {a["id"]: a for a in led["accounts"]}, pf.purchases(led, txns, today)
    for m in bought["matched"]:
        c, e = m["cost"], m["entry"]
        if c["date"] >= start:
            doc["bought_points"].append(row("bought_points", foreign({**c, "ref": _ref(led, c["id"]), "program": c.get("program") or (e and acc[e["account"]]["program"]),
                                                                      "fx_source": plain(c.get("fx_source"), ""), "points": e and int(e["points"]),
                                                                      "for_partner": True if c.get("person") not in (None, me) else None})))
    for p in bought["problems"]:
        e, t = p["entry"], p["charge"]
        if e and acc[e["account"]]["person"] == me and e["date"] >= start:  # bought, and nobody here knows the price: the partner may have paid
            paid = {"amount": t["amount"], "currency": t["currency"]} if t and t["currency"] == report else {}
            doc["bought_points"].append(row("bought_points", {"ref": _ref(led, f"{e['account']}|{e['date']}|{e['points']}"), "program": acc[e["account"]]["program"],
                                                              "date": e["date"], "points": int(e["points"]), **paid}))
    _cards(doc, led, catalog, accounts, txns, today, start, names, me, plain, row, foreign, crd, lk)
    return check(doc)


def _cards(doc, led, catalog, accounts, txns, today, start, names, me, plain, row, foreign, crd, lk):
    years, periods = range(int(start[:4]), today.year + 1), {}
    phone = {y: lk.phone_bills(led, txns, y) for y in years}
    for y in years:
        for c in crd.analyze(led, catalog, accounts, txns, today, y)["cards"]:
            for b in c["benefits"]:
                if b["kind"] == "redemption_option" or b.get("counted_on_card"):
                    continue
                for p in b["periods"]:
                    if p["in_year"] and p["used"] is not None and (p["used"] or not (b.get("cap_only") or b.get("event_like") or b.get("gated"))):
                        out = {"card": c["card"], "benefit": b["benefit"], "name": plain(b["name"], b["benefit"]), "period": p["key"], "what": "used_amount", "value": round(p["used"], 2)}
                        if b["fact_state"] == "not in catalog":  # the other computer cannot look its terms up either
                            out.update({k: v for k, v in (("of", p["allowance"] or None), ("until", p["end"] if fl.is_date(p["end"]) else None)) if v})
                        periods[(c["card"], b["benefit"], p["key"])] = out
    seen = {}
    for o in fl.active_observations(led):
        part = o["subject"].split("/")
        if o["subject"].startswith("benefit:") and len(part) == 3 and (re.fullmatch(r"[a-z_]*_visits", o["field"]) and isinstance(o["value"], (int, float))
                                                                      or part[1].startswith("phone") and o["field"] == "used" and isinstance(o["value"], bool)):
            seen[(part[0][8:], part[1], part[2], o["field"])] = fl.current(led, o["subject"], o["field"])["value"]
    for c in led["cards"]:
        if c.get("person") != me:
            continue
        cf = catalog["cards"].get(c.get("catalog_ref") or "") or {}
        ref = _ref(led, c["id"])
        fees = [x for x in led["costs"] if x["kind"] == "annual_fee" and x.get("card") == c["id"] and x["date"] >= start]
        used = [r for k, r in periods.items() if k[0] == c["id"]]
        used += [{"card": c["id"], "benefit": b, "period": per, "what": f, "value": v} for (cid, b, per, f), v in seen.items() if cid == c["id"]]
        cover = next((b["id"] for b in cf.get("benefits", []) if (b.get("gives") or {}).get("what") == "phone"), None)
        used += [{"card": c["id"], "benefit": "phone-protection", "period": str(y), "what": "used", "value": True} for y in years
                 if cover and c["id"] in phone[y] and not any(r["what"] == "used" and r["period"] == str(y) for r in used)]
        if (c.get("rewards") == "cashback" or not cf) and not fees and not any(r["value"] for r in used):
            continue  # a card that has nothing to do with points
        since = None if c.get("opened_on") or c.get("held_from") else lk.held_since(led, c, txns)
        doc["cards"].append(row("cards", {**c, "ref": ref, "name": cf.get("name") or plain(names._short(c["nickname"]), "A card"),
                                          "held_from": c.get("held_from") or (since[0].isoformat() if since else None),
                                          "closed": True if (fl.current(led, f"card:{c['id']}", "closed") or {}).get("value") is True else None}))
        doc["annual_fees"] += [row("annual_fees", foreign({**x, "ref": _ref(led, x["id"]), "card": ref, "fx_source": plain(x.get("fx_source"), "")})) for x in fees]
        doc["benefits"] += [row("benefits", {**r, "card": ref}) for r in used]


# ---------------------------------------------------------------- the page, which is the file

def page(doc):
    """Every row and every field of the file in plain tables, then the same as the text the other computer reads."""
    import points_flow as pf
    e, name = lambda v: html.escape(str(v)), {r["ref"]: r["name"] for r in doc["programs"] + doc["cards"]}

    def cell(k, v):
        if k in ("year", "source"):
            return e(pf.SOURCES[v][0] if k == "source" else v)
        return e(name.get(v, v)) if k in ("account", "card") else "yes" if v is True else "no" if v is False else f"{v:,}" if isinstance(v, (int, float)) else e(v.replace("_", " ") if k == "what" else v)
    out = []
    for s, (title, may, _) in SECTIONS.items():
        keys = [k for k in may if k != "ref" and any(k in r for r in doc[s])]
        body = "".join("<tr>" + "".join(f"<td>{cell(k, r[k]) if k in r else ''}</td>" for k in keys) + "</tr>" for r in doc[s])
        head = "".join(f"<th>{e(WORDS.get(k) or k.replace('_', ' '))}</th>" for k in keys)
        table = f'<div class="wide"><table><tr>{head}</tr>{body}</table></div>' if doc[s] else "<p>Left out, as you chose.</p>" if s == "spending" and not doc["spending_shared"] else "<p>Nothing.</p>"
        out.append(f"<h2>{e(title)} · {len(doc[s])}</h2>{table}")
    raw = json.dumps(doc, ensure_ascii=False, indent=1)
    unread = f"<p><b>Not read yet, so not in the file:</b> {e('; '.join(doc['not_read']))}</p>" if doc["not_read"] else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Points file for your partner</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#222;background:#fff}}h2{{font-size:1.05rem;margin:1.8rem 0 .5rem}}
.wide{{overflow-x:auto}}table{{border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:.3rem .6rem;border-bottom:1px solid #ddd;white-space:nowrap}}
th{{color:#666;font-weight:500}}pre{{font-size:11px;white-space:pre-wrap;overflow-wrap:anywhere}}</style></head><body>
<h1>Points file for your partner</h1>
<p>Made on {e(doc['made_on'])}, from {e(doc['from'])} on. This page is the file itself: what you see here is all that your partner gets. Nothing has been sent; you send it yourself.</p>
<p><b>Not in the file:</b> {e(', '.join(LEFT_OUT))}.</p>
{unread}{''.join(out)}
<details><summary>The same, as the other computer reads it</summary><pre id="finerd-points-file">{e(raw)}</pre></details>
</body></html>
"""


def read(path):
    """The data of a file, checked. The page is never run or shown; only its one block of data is taken."""
    p = Path(path).expanduser()
    if p.stat().st_size > 20_000_000:
        raise fl.LedgerError("This file is too large to be a points file.")
    text = p.read_text(encoding="utf-8", errors="replace")
    block = re.search(r'<pre id="finerd-points-file">(.*?)</pre>', text, re.S)
    try:
        doc = json.loads(html.unescape(block[1]) if block else text)
    except ValueError:
        raise fl.LedgerError("This is not a points file: it holds no data finerd points can read. Ask for the file itself, not a picture or a printed copy.")
    return check(doc)


# ---------------------------------------------------------------- adding it to the other ledger

def taken(led, person):
    """What the last file of this person said about itself, or None."""
    return fl.current(led, f"file:{person}", "taken")


def merge(led, doc, person="p2", name=None, today=None, txns=()):
    """(batch, summary). What this ledger already knows about the person stays and is completed, never added a second time; nothing is
    deleted. Merging the same file again gives an empty batch."""
    import points_flow as pf
    today, day, ops = today or dt.date.today(), doc["made_on"], []
    who = next((p for p in led["people"] if p["id"] == person), None)
    last, report = taken(led, person), led["_meta"]["setup"]["report_currency"]
    if doc["ledger"] == _ref(led, "ledger"):
        raise fl.LedgerError("This file was made from this same ledger. It is for the other person's computer.")
    if who and who.get("role") == "owner" or who and (who.get("consent") or {}).get("given") and who["consent"].get("by") != "file":
        raise fl.LedgerError(f"{person} is already collected on this computer, so a file about them would count everything twice.")
    if doc["currency"] != report:
        raise fl.LedgerError(f"The file is in {doc['currency']} and this ledger in {report}. Ask for a file made with {report} as the report currency.")
    if last and day < last["as_of"]:
        raise fl.LedgerError(f"This file is of {day}, older than the one of {last['as_of']} that is already here.")
    if not who:
        if not name:
            raise fl.LedgerError("Say whose file it is: --name <first name>. It stays in this ledger; the report says Player 2.")
        ops.append({"op": "add_person", "id": person, "name": name, "consent": {"given": True, "on": day, "by": "file"}})
    elif not (who.get("consent") or {}).get("given"):
        ops.append({"op": "connect_person", "person": person, "on": day, "by": "file"})
    summary = {"added": {}, "completed": [], "already_here": [], "no_longer_in_the_file": [], "price_unknown": [], "not_read_there": doc["not_read"], "history_not_stated": "histories" not in doc}
    obs, source = fl.active_observations(led), {"kind": "import", "name": "The person's own points file"}

    def new(kind, op, fields):
        ops.append({"op": kind, "id": op, **{k: v for k, v in fields.items() if v is not None}})
        summary["added"][kind[4:]] = summary["added"].get(kind[4:], 0) + 1

    def tidy(r, *fields):
        return {k: fl.clean_text(r[k], LIMIT) if isinstance(r[k], str) else r[k] for k in fields if k in r}

    def say(subject, field, value, as_of=day, **more):
        now = fl.current(led, subject, field, obs)
        if now and now["value"] == value and (now["as_of"] >= as_of or field not in ("balance", "taken")):
            return
        if now and now["as_of"] == as_of and now["source"]["kind"] in ("import", "issuer_page"):  # a corrected file of the same day
            ops.append({"op": "void", "target": now["observation"], "reason": "Another value in a newer file of the same day"})
        ops.append({"op": "observe", "subject": subject, "field": field, "value": value, "source": source, "as_of": as_of, "confidence": "confirmed", "person": person, **more})

    def complete(coll, old, fields):
        said = old.get("price_source") == "person"
        change = {k: v for k, v in fields.items() if v is not None and old.get(k) != v and not (said and k in ("fallback", "normalized", "priced_cabin", "price_source"))}
        ops.extend({"op": "amend", "target": coll, "id": old["id"], "field": k, "value": v, "reason": REASON.format(day=day)} for k, v in change.items())
        if change and coll == "redemptions":
            summary["completed"].append(f"{old.get('description') or 'Trip'} ({old['booked_on']}): {', '.join(change)}")

    def match(pool, ref, *tests):
        """The record of an earlier file, else the first one that is plainly the same thing; each is taken once."""
        hit = next((x for x in pool if x["id"] == f"{person}-{ref}"), None)
        for test in tests:
            hit = hit or next((x for x in pool if test(x)), None)
        if hit:
            pool.remove(hit)
        return hit
    ids = {}
    pool = [a for a in led["accounts"] if a["person"] == person]
    for r in doc["programs"]:
        old = match(pool, r["ref"], lambda x: x["program"] == r["program"])
        ids[r["ref"]] = old["id"] if old else f"{person}-{r['ref']}"
        if not old:
            new("add_account", ids[r["ref"]], {"person": person, "program": r["program"], "nickname": fl.clean_text(r["name"], 60), "unit": fl.clean_text(r["unit"], 20)})
    gone = [a["nickname"] for a in pool]
    for r in doc["balances"]:
        if r["what"].startswith(("earned_", "redeemed_value")):
            continue
        say(f"account:{ids[r['account']]}", r["what"], r["value"], min(r["as_of"], day), **({"unit": r["unit"]} if r.get("unit") else {}))
    years = {}
    for r in doc.get("earned", []):
        years.setdefault((ids[r["account"]], r["year"]), {})[r["source"]] = r["points"]
    state = {ids[r["account"]]: r["state"] for r in doc.get("histories", [])}
    for (aid, year), parts in years.items():
        now = {s: fl.current(led, f"account:{aid}", f"earned_{year}_{s}", obs) for s in pf.SOURCES}
        ours = {s: o["value"] for s, o in now.items() if o and o["source"] != source}
        if ours and state.get(aid) != "read":
            # Without the history the file knows only what the cards' statements say. What was read on the program's own page stays; the file adds the
            # sources missing here, and points it cannot name count only as far as they exceed what is known here.
            new_ones = {s: n for s, n in parts.items() if s not in ours and s != "unknown"}
            for s, n in sorted(new_ones.items()):
                say(f"account:{aid}", f"earned_{year}_{s}", n, note=pf.SOURCES[s][0])
            if sum(parts.values()) > sum(ours.values()) + sum(new_ones.values()):
                say(f"account:{aid}", f"earned_{year}_total", sum(parts.values()), note="Everything earned in the year")
            continue
        there = {m[1] for o in obs if o["subject"] == f"account:{aid}" for m in [re.fullmatch(rf"earned_{year}_([a-z_]+)", o["field"])] if m}
        for s in sorted((set(parts) | there) - {"unknown", "total"}):  # a source that a newer file no longer has is 0 now
            if s in parts or s in pf.SOURCES:
                say(f"account:{aid}", f"earned_{year}_{s}", parts.get(s, 0), note=pf.SOURCES[s][0])
        say(f"account:{aid}", f"earned_{year}_total", sum(parts.values()), note="Everything earned in the year")
    theirs = {a["id"] for a in led["accounts"] if a["person"] == person}
    closed = {c["id"] for c in led["certificates"] if (fl.current(led, f"certificate:{c['id']}", "state", obs) or {}).get("value") in ("used", "expired")}
    pool = [c for c in led["certificates"] if c["account"] in theirs and c["id"] not in closed]
    for r in doc["awards"]:
        aid, until = ids[r["account"]], r.get("expires_on")
        fields = tidy(r, "type", "issued_on", "expires_on", "value_cap")
        old = match(pool, r["ref"], lambda x: (x["account"], x["type"], x.get("expires_on")) == (aid, fields["type"], until))
        if old:
            complete("certificates", old, fields)
        elif not any(c["id"] == f"{person}-{r['ref']}" for c in led["certificates"]):
            new("add_certificate", f"{person}-{r['ref']}", {"account": aid, **fields})
    if last:  # the file lists every award that is still open
        for c in pool:
            say(f"certificate:{c['id']}", "state", "used" if (c.get("expires_on") or "9") >= day else "expired")

    pool = [r for r in led["redemptions"] if r["person"] == person]
    for r in doc["trips"]:
        fields = tidy(r, *TRIP)
        old = match(pool, r["ref"],
                    lambda x: x["program"] == r["program"] and x["points"] == r["points"] > 0 and (_apart(x["booked_on"], r["booked_on"]) <= 60 or x.get("starts_on") and x.get("starts_on") == r.get("starts_on")),
                    lambda x: x["program"] == r["program"] and x.get("starts_on") and (x["starts_on"], x.get("ends_on")) == (r.get("starts_on"), r.get("ends_on")))
        if not old:
            new("add_redemption", f"{person}-{r['ref']}", {"person": person, "program": r["program"], **fields})
            continue
        if old["id"] != f"{person}-{r['ref']}":
            summary["already_here"].append(f"{old.get('description') or 'Trip'} ({old['booked_on']})")
            fields.pop("description", None)
        complete("redemptions", old, fields)
    gone += [f"{r.get('description') or 'Trip'} ({r['booked_on']})" for r in pool if r["id"].startswith(f"{person}-r")]
    absent = [f"{r.get('description') or 'Trip'} ({r.get('starts_on') or r['booked_on']})" for r in pool if not r["id"].startswith(f"{person}-r") and r["booked_on"] >= doc["from"]]
    spent, trips = {r["ref"]: r["program"] for r in doc["programs"]}, [(r["program"], r["points"], r["booked_on"]) for r in doc["trips"]]
    trips += [(r["program"], r["points"], r["booked_on"]) for r in led["redemptions"] if r["person"] == person]
    for x in doc.get("points_out", []):
        if x["kind"] == "booking" and not any(p == spent[x["account"]] and n >= x["points"] and _apart(d, x["date"]) <= 60 for p, n, d in trips):
            absent.append(f"{x['points']:,} {spent[x['account']]} points spent on {x['date']}")
    for o in obs:  # what this person's own data showed about the other one, before the file came
        v = o["value"] if o["subject"].startswith(f"found:{person}/") and o["field"] == "trace" and isinstance(o["value"], dict) else {}
        if v.get("what") == "account" and v.get("program") and v["program"] not in {r["program"] for r in doc["programs"]}:  # a trip may be one paid with money, which the file leaves out
            absent.append(fl.clean_text(v["text"], LIMIT))

    pool = [c for c in led["cards"] if c.get("person") == person]
    given = {c.get("catalog_ref"): c for c in led["cards"] if c.get("person") != person and (fl.current(led, f"card:{c['id']}", "other_users", obs) or {}).get("value") is True}
    fees = [c for c in led["costs"] if c["kind"] == "annual_fee"]
    for r in doc["cards"]:
        old = match(pool, r["ref"], lambda x: x.get("catalog_ref") == r.get("catalog_ref") and (r.get("catalog_ref") or x["nickname"] == r["name"]))
        own = given.get(r.get("catalog_ref"))
        if not old and own and any(_apart(f["date"], x["date"]) <= 3 and f.get("card") == own["id"] and f["amount"] == x["amount"] for f in fees for x in doc["annual_fees"] if x["card"] == r["ref"]):
            summary["already_here"].append(f"{own['nickname']}: the same card, which its owner here gave to them")
            continue
        ids[r["ref"]] = old["id"] if old else f"{person}-{r['ref']}"
        fields = {"nickname": fl.clean_text(r["name"], 80), **tidy(r, *CARD)}
        if old:
            complete("cards", old, {k: v for k, v in fields.items() if k != "nickname"})
        else:
            new("add_card", ids[r["ref"]], {"person": person, **fields})
        if r.get("closed"):
            say(f"card:{ids[r['ref']]}", "closed", True)
    gone += [c["nickname"] for c in pool]
    listed = {ids[r["ref"]]: r.get("catalog_ref") for r in doc["cards"] if r["ref"] in ids}
    for r in doc["annual_fees"]:
        cid = ids.get(r["card"])
        if not cid:
            continue
        old = match(fees, r["ref"], lambda x: x.get("card") == cid and _apart(x["date"], r["date"]) <= 31,
                    lambda x: not x.get("card") and x.get("person") in (None, person) and x["amount"] == r["amount"] and _apart(x["date"], r["date"]) <= 3)
        fields = tidy(r, "date", "amount", *MONEY)
        if old:
            complete("costs", old, {**fields, "card": cid})
        else:
            new("add_cost", f"{person}-{r['ref']}", {"kind": "annual_fee", "card": cid, "person": person, **fields, "description": "Annual fee"})
    for r in doc["benefits"]:
        if r["card"] in ids:
            subject = f"benefit:{ids[r['card']]}/{r['benefit']}/{r['period']}"
            page_only = not listed.get(ids[r["card"]])
            if page_only and r["what"] == "used_amount":
                source, keep = {"kind": "issuer_page", "name": "The person's own points file"}, source
                for f, v in (("allowance", r.get("of")), ("period_end", r.get("until"))):
                    if v is not None:
                        say(subject, f, v)
                say(subject, "used_amount", r["value"], unit=report, note=fl.clean_text(r.get("name") or r["benefit"], 60))
                source = keep
            else:
                say(subject, r["what"], r["value"], **({"unit": report} if r["what"] == "used_amount" else {}))

    owner = led["people"][0]["id"]
    pool = [c for c in led["costs"] if c["kind"] == "points_purchase"]
    charges = [p["charge"] for p in pf.purchases(led, list(txns), today)["problems"] if p["why"] == "points not found"]
    card_of = {(c.get("finance_link") or {}).get("account_id"): c["id"] for c in led["cards"]}
    for r in doc["bought_points"]:
        whose = owner if r.get("for_partner") else person
        old = match(pool, r["ref"], lambda x: x.get("program") in (None, r.get("program")) and _apart(x["date"], r["date"]) <= 3 and r.get("amount") in (None, x["amount"]))
        words = f"{r['points']:,} points bought" if r.get("points") else "Points bought"
        if old:
            if old["id"] != f"{person}-{r['ref']}":
                summary["already_here"].append(f"{words} on {old['date']}")
            else:
                complete("costs", old, tidy(r, "date", "amount", *MONEY))
            continue
        near = [t for t in charges if _apart(t["date"], r["date"]) <= 3 and r.get("amount") in (None, t["amount"])]
        if r.get("amount") is None and len(near) != 1:
            summary["price_unknown"].append(f"{words} on {r['date']}")
            continue
        fields = {"kind": "points_purchase", "person": whose, "program": r.get("program"), "description": words, "date": r["date"], **tidy(r, "amount", *MONEY)}
        if len(near) == 1:  # paid here, with a card of this ledger, for points that arrived there
            t = near[0]
            charges.remove(t)
            if r.get("amount") is None:
                fields.update(amount=t["amount"], currency=t["currency"])
            fields.update(card=card_of.get(t["account_id"]), source={"kind": "finance_app", "name": "card transactions", "ref": t["id"]})
        if fields.get("currency", report) != report and not fields.get("fx_rate"):
            summary["price_unknown"].append(f"{words} on {r['date']}: the exchange rate is missing")
            continue
        new("add_cost", f"{person}-{r['ref']}", {"currency": report, **fields})
    absent += [f"{c.get('description') or 'Points bought'} ({c['date']})" for c in pool if c.get("person") == person and not c["id"].startswith(f"{person}-r") and c["date"] >= doc["from"]]
    summary["no_longer_in_the_file"], summary["known_here_not_in_the_file"] = gone, absent
    note = {"from": doc["from"], "not_read": [fl.clean_text(x, 80) for x in doc["not_read"]], "price_unknown": summary["price_unknown"], **({"absent": absent} if absent else {}),
            **({"histories": {ids[r["account"]]: {k: r[k] for k in ("state", "from", "to") if k in r} for r in doc["histories"]}} if doc.get("histories") else {}),
            **({"spending_shared": doc["spending_shared"], "spending": [{k: v for k, v in r.items() if k != "currency"} for r in doc.get("spending", [])]} if "spending_shared" in doc else {})}
    say(f"file:{person}", "taken", note)
    return ops, {k: v for k, v in summary.items() if v}


# ---------------------------------------------------------------- commands

def main(argv=None):
    import cardstore
    import progress as pg
    import report
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    x, m = sub.add_parser("export"), sub.add_parser("merge")
    for s in (x, m):
        s.add_argument("--folder", required=True)
        s.add_argument("--today")
    x.add_argument("--out")
    x.add_argument("--spending", choices=("yes", "no"), help="the person's own answer to the question about their rough total")
    m.add_argument("--file", required=True)
    m.add_argument("--person", default="p2")
    m.add_argument("--name")
    m.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    today, folder = dt.date.fromisoformat(a.today) if a.today else dt.date.today(), Path(a.folder).expanduser()
    try:
        led = fl.load(folder / "ledger.json")
        view, accounts, txns = report.inputs(led, cardstore.local_inputs(led, folder / "ledger.json", []))
        if a.cmd == "merge":
            batch, summary = merge(led, read(a.file), a.person, a.name, today, txns)
            Path(a.out).write_text(json.dumps(batch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(json.dumps({"batch": a.out, "operations": len(batch), **summary}, ensure_ascii=False, indent=1))
            return
        built = report.build(led, today, cardstore.local_inputs(led, folder / "ledger.json", []))["progress"]
        labels = {"history": "history", "awards": "awards", "transactions": "credits and fees"}
        unread = [f"{i['label']}: {', '.join(labels.get(p, p) for p in i['parts'])}" for i in built["left"]]
        aside = [f"{i['label']}: {', '.join(pg.PART_WORDS[k] for k, v in i['parts'].items() if v['state'] == 'skipped')} (skipped)"
                 for i in built["items"] if any(v["state"] == "skipped" for v in i["parts"].values())]
        catalog = report.ff.load_catalog()
        if not a.spending and spent(view, catalog, accounts, txns, today):
            print(json.dumps({"ask": QUESTION, "then": "Ask the person this one question in their language, then export again with --spending yes or --spending no. No file was made."}, ensure_ascii=False, indent=1))
            return
        doc = export(view, catalog, accounts, txns, today, unread + aside, a.spending == "yes")
        out = Path(a.out).expanduser() if a.out else folder / "reports" / f"points-file-for-partner-{today}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page(doc), encoding="utf-8")
        res = {"file": str(out), "in_the_file": {s: len(doc[s]) for s in SECTIONS}, "not_in_the_file": list(LEFT_OUT)}
        if aside:  # a skip made to get to the end is not the person's wish: the other report would miss it silently
            res["skipped"] = aside
        if built["next"]["step"] in ("inventory", "read", "decide", "look_up"):
            res["finish_first"] = {"step": built["next"]["step"], "left": unread}
        print(json.dumps(res, ensure_ascii=False, indent=1))
    except (fl.LedgerError, OSError) as e:
        print(json.dumps({"refused": str(e)}, ensure_ascii=False))
        sys.exit(2)


if __name__ == "__main__":
    main()
