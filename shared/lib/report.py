#!/usr/bin/env python3
"""The finerd points report, built from the ledger alone (spec v2, «The report»).

Usage:
  report.py --ledger <folder>/ledger.json [--transactions *.txns.json] [--today YYYY-MM-DD]
            [--days 45] [--year YYYY] [--format md|json] [--html <folder>/reports/report.html]

Shows, in this order: balances per program with date, source and a link to check it; card credits
(allowance, used, left, deadline; the issuer tracker's caveat); deadlines in the coming weeks and
those whose date is unknown; the yearly result, the same as on the page; what could not be read and why;
and that a refresh re-checks the last 60 days. A finance app is optional: without `--transactions`
credits come from what the issuer's own benefits page showed and from the person's answers.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import balances as bal  # noqa: E402
import credits as crd  # noqa: E402
import expirations as exp  # noqa: E402
import fpcollect as fc  # noqa: E402
import fpfacts as ff  # noqa: E402
import fpledger as fl  # noqa: E402
import pictures  # noqa: E402
import progress as pg  # noqa: E402
import report_data as rd  # noqa: E402
import report_page  # noqa: E402
import yir  # noqa: E402

REFRESH_NOTE = ("A refresh re-reads the last 60 days of each history; a correction a site makes to older rows is "
                "found only by a full re-read, which compares the whole history.")


def _source_link(led, source):
    ref = (source or {}).get("ref")
    s = next((x for x in led.get("sources", []) if x["id"] == ref), None)
    if s and s.get("hosts"):
        return f"https://{s['hosts'][0]}"
    return None


def collection_state(led):
    """Per source account: rows counted, the interval covered, and what could not be read."""
    counted, excluded, prelim = fc.counted_records(led)
    out, problems = [], []
    for s in led.get("sources", []):
        for a in s["accounts"]:
            covs = [c for c in s.get("coverage", []) if c["account"] == a["id"]]
            last = {}
            for c in covs:
                last[c["section"]] = c
            rows = [r for r in counted if r["source"] == s["id"] and r["account"] == a["id"]]
            out.append({"source": s["name"], "kind": s["kind"], "account": a.get("label") or a["id"],
                        "rows_counted": len(rows),
                        "first": min((r["date"] for r in rows), default=None),
                        "last": max((r["date"] for r in rows), default=None),
                        "sections": {k: {"state": v["state"], "covered": v.get("covered"),
                                         "as_of_text": v.get("as_of_text"), "read_at": v["read_at"]}
                                     for k, v in last.items()},
                        "preliminary": (s["id"], a["id"]) in prelim})
            for sec, c in last.items():
                if c["state"] != "complete":
                    why = c.get("stop_reason") or {"partial": "the history was not read to its end",
                                                   "ends_unreconciled": "both ends were reached but continuity "
                                                                        "could not be shown",
                                                   "unavailable": "the site did not show it"}[c["state"]]
                    problems.append({"what": f"{s['name']} — {a.get('label') or a['id']} ({sec})",
                                     "state": c["state"], "why": why})
    open_links = [e for e in led.get("events", []) if e.get("kind") == "link" and e.get("state") == "unresolved"]
    not_shown = [r for r in led.get("records", []) if r.get("not_shown") and not r["not_shown"].get("decision")]
    return {"accounts": out, "problems": problems, "open_links": len(open_links), "rows_not_shown": len(not_shown),
            "preliminary": bool(prelim)}


def unknown_deadlines(led, catalog, table):
    out = []
    progs = catalog.get("programs", {})
    away = fl.by_file(led)
    for r in (r for r in table["accounts"] if r["person"] not in away):
        pf = progs.get(r["program"]) or {}
        rule = pf.get("expiry")
        rule = rule if isinstance(rule, dict) else {}
        if r["expires_on"] is None and rule.get("rule") != "never":  # the rule is said, a date is never derived from it
            says = {"activity": "after {m} months without activity", "fixed": "{m} months after they were earned"}.get(rule.get("rule"), "")
            out.append(f"{r['nickname']}: points expiry date not known" + (f" (they expire {says.format(m=rule['months'])}. {rule.get('note') or ''}".rstrip(" .") + ")" if says else ""))
    return out


CURRENCY = __import__("re").compile(r"^[A-Z]{3}$")


def _kind(desc, direction):
    import normalize as nz
    up = desc.upper()
    if nz.MARKER_RE.search(desc):
        return "noncash"
    if direction == "debit":
        return "fee" if nz.FEE_RE.search(desc) else "purchase"
    if nz.PAYMENT_RE.search(desc):
        return "payment"
    if "CREDIT" in up and not __import__("re").search(r"\b(REFUND|RETURN)", up):
        return "credit"
    return "refund"


def _merge(intervals):
    """Merge [from, to] date intervals that touch or overlap (a gap of one day or more stays a gap)."""
    import datetime as _dt
    out = []
    for f, t in sorted(intervals):
        if out and _dt.date.fromisoformat(f) <= _dt.date.fromisoformat(out[-1][1]) + _dt.timedelta(days=1):
            out[-1][1] = max(out[-1][1], t)
        else:
            out.append([f, t])
    return out


def _latest_contiguous(intervals):
    """The merged complete interval that reaches latest: coverage is only claimed where it has no gap."""
    m = _merge(intervals)
    return m[-1] if m else None


def ledger_transactions(led):
    """Appendix D bridge: counted rows a card's own site showed (money, not points) become transactions in the
    normalized contract, so credits are computed with no finance app. A source account belongs to a card when
    its inventory id is the card's id. Returns (ledger view with links, accounts, transactions)."""
    import json as _json
    import normalize as nz
    view = _json.loads(_json.dumps(led))
    cards = {c["id"]: c for c in view["cards"]}
    counted, _, _ = fc.counted_records(led)
    accounts, txns = {}, []
    rows_of = {}
    for r in counted:
        if r["section"] == "activity":
            rows_of.setdefault((r["source"], r["account"]), []).append(r)
    # Rows a pre-release build kept under «credits» count like activity, except where the same row (date,
    # signed amount, description) is already in that account's activity: never dropped, never counted twice.
    for r in counted:
        if r["section"] == "credits":
            same = [x for x in rows_of.get((r["source"], r["account"]), []) if x["section"] == "activity"
                    and x["date"] == r["date"] and x["amount"] == r["amount"]
                    and fc.norm_desc(x["description"]) == fc.norm_desc(r["description"])]
            if not same:
                rows_of.setdefault((r["source"], r["account"]), []).append(r)
    # Only a card's own site or statements count as its transactions, never an aggregator. All of them are used:
    # rows the same event produced in two of them are one event group, of which counted_records keeps one.
    per_card = {}
    for s_ in led.get("sources", []):
        if s_["kind"] not in ("bank_card", "statement"):
            continue
        for a in s_["accounts"]:
            card = cards.get(a.get("inventory"))
            unit = a.get("unit") or s_.get("unit") or ""
            linked = (card or {}).get("finance_link")
            if not card or linked and linked.get("app") != "cardstore" or not CURRENCY.match(str(unit)):
                continue  # a finance app, when linked, stays the source of the card's transactions
            if rows_of.get((s_["id"], a["id"])):
                per_card.setdefault(card["id"], []).append((s_, a, unit))
    for card_id, parts in sorted(per_card.items()):
        card = cards[card_id]
        aid = f"ledger:card:{card_id}"
        if not card.get("finance_link"):  # a card's archive stays linked; add_to_archive joins these rows to it
            card["finance_link"] = {"app": "ledger", "account_id": aid, "account_name": card.get("nickname") or card_id}
        covs = [fc.coverage_state(led, s_["id"], a["id"], "activity") for s_, a, _ in parts]
        full = [c["covered"] for c in covs if c and c["state"] == "complete" and c.get("covered")]
        span = _latest_contiguous(full)
        partial = [c["covered"] for c in covs if c and c.get("covered")]
        if span:
            cov = {"from": span[0], "to": span[1]}
            note = None if len(_merge(full)) == 1 else (f"Complete only from {span[0]} to {span[1]}; earlier "
                                                         f"periods have gaps between the statements read.")
        elif partial:
            cov = {"from": min(x[0] for x in partial), "to": max(x[1] for x in partial)}
            note = "The card's own site was not read completely."
        else:
            cov, note = {"from": None, "to": None}, "The card's own site was not read completely."
        accounts[aid] = {"account_id": aid, "name": card.get("nickname") or card_id, "coverage": cov,
                         "complete": bool(span), "coverage_note": note, "scope": "filtered"}
        for s_, a, unit in parts:
            for r in rows_of[(s_["id"], a["id"])]:
                direction = "credit" if r["amount"] > 0 else "debit"
                txns.append({"id": r["id"], "account_id": aid, "date": r["date"], "posted_date": None,
                             "amount": abs(float(r["amount"])), "currency": unit, "direction": direction,
                             "kind": _kind(r["description"], direction), "description": r["description"],
                             "merchant": None, "category": None, "pending": False, "reversal_of": None,
                             "reversal_hint": bool(nz.REVERSAL_RE.search(r["description"]))})
    return view, accounts, txns


def add_to_archive(card, accounts, txns, l_accounts, l_txns):
    """A card with an archive still has the rows its site showed for dates the archive does not hold. Where both
    have a row it counts once, under the ledger's id, which recorded credits refer to."""
    link, aid = card["finance_link"], f"ledger:card:{card['id']}"
    left = [t for t in l_txns if t["account_id"] == aid]
    l_txns[:] = [t for t in l_txns if t["account_id"] != aid]
    span, own = l_accounts.pop(aid), accounts[link["account_id"]]
    free = [i for i, t in enumerate(txns) if t["account_id"] == link["account_id"]]
    # While archive rows wait for the person's decision the archive proves no dates: the site's rows stay, unless
    # the archive has the same amount within days under any wording.
    disputed = bool(link.get("review"))
    for days, any_text in [(0, False), (3, False)] + ([(3, True)] if disputed else []):
        rows, left = left, []
        for r in rows:
            near = [(gap, i) for i in free
                    for gap in [crd.same_event(r["date"], r["amount"], r["direction"], r["currency"], txns[i], days)]
                    if gap is not None and (any_text or fc.norm_desc(txns[i]["description"]) == fc.norm_desc(r["description"]))]
            if near:
                i = min(near)[1]
                free.remove(i)
                txns[i] = {**txns[i], "id": r["id"], "pending": False}  # the site shows it posted
            else:
                left.append(r)
    ranges = [] if disputed else link.get("ranges") or []
    txns += [{**r, "account_id": link["account_id"]} for r in left if not any(a <= r["date"] <= b for a, b in ranges)]
    if span["complete"] and "intervals" in own:
        spans = _merge([tuple(x) for x in own["intervals"]] + [(span["coverage"]["from"], span["coverage"]["to"])])
        accounts[link["account_id"]] = {**own, "intervals": spans, "complete": len(spans) == 1,
                                        "coverage": {"from": spans[0][0], "to": spans[-1][1]},
                                        "coverage_note": own.get("coverage_note") if disputed or len(spans) > 1 else None}


def inputs(led, txn_paths=None):
    """(ledger view, accounts, transactions): what is on record from every source, each row once."""
    accounts, txns = crd.load_txns(txn_paths) if txn_paths else ({}, [])
    view, l_accounts, l_txns = ledger_transactions(led)
    for card in view["cards"]:
        link = card.get("finance_link") or {}
        if link.get("app") == "cardstore" and f"ledger:card:{card['id']}" in l_accounts and link["account_id"] in accounts:
            add_to_archive(card, accounts, txns, l_accounts, l_txns)
    accounts.update(l_accounts)
    return view, accounts, list(txns) + l_txns


def build(led, today, txn_paths=None, days=45, year=None, facts_dir=None):
    year = year or today.year
    known, led = led["accounts"], rd.lk.one_booking(fl.without_unused(led))
    catalog = ff.load_catalog(facts_dir)
    view, accounts, txns = inputs(led, txn_paths)
    page = rd.build(view, catalog, today, accounts, txns)
    cr = crd.analyze(view, catalog, accounts, txns, today, year)
    cr["totals"] = crd.totals(cr)
    items = exp.collect(led, cr, today, days)
    table = bal.table(led, today)
    for r in table["accounts"]:
        r["link"] = _source_link(led, r.get("source"))
    credits_used, credit_lines = yir.credits_value(cr, led["_meta"]["settings"])
    y = yir.compute(led, year, None, credits_used, None, credit_lines)
    return {
        "as_of": today.isoformat(), "ledger_version": led["version"],
        "balances": table, "credits": cr, "deadlines": {"items": items, "days": days,
                                                        "unknown": unknown_deadlines(led, catalog, table)},
        "year_in_review": y, "collection": collection_state(led), "refresh_note": REFRESH_NOTE,
        "progress": pg.finish(pg.progress(led, catalog, today, known=known), view, page), "page": page,
    }


def not_read(r):
    """What the page says first: anything that makes its numbers incomplete."""
    prog, out = r["progress"], [r.get("from_backup")]
    if not prog["history_from"]:
        out.append("Not set yet: how far back to collect history.")
    gaps = pg.not_read_line(prog)
    if gaps:
        out.append(f"Not read yet: {gaps}. The numbers may be incomplete.")
    if pg.left_out_line(prog):
        out.append(f"Left out: {pg.left_out_line(prog)}.")
    out += [f"Check: {c}." for c in prog.get("conflicts", [])]
    out += [f"Could not be read completely: {p['what']}, {p['state']}, {p['why']}" for p in r["collection"]["problems"]]
    return [n for n in out if n]


def results_markdown(page, y):
    """The same lines and numbers as «Financial results» on the page, for every year on record."""
    years = page["resultYears"]
    res = {n: rd.results(page, n) for n in years}
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(page["currency"], page["currency"] + " ")
    show = lambda v: f"{'−' if v < -.5 else ''}{sym}{abs(v):,.0f}"  # noqa: E731
    problems = [p for p in y["problems"] if not p.startswith("Foregone cash back")]
    problems += [f"{n}: no card transactions on record, so the opportunity cost is not counted." for n in years
                 if not page["money"][str(n)]["spend"]]
    out = [f"**Points & Miles Year in Review {', '.join(map(str, years))}**", ""]
    if problems:
        out += ["**Incomplete — the numbers below leave things out:**"] + [f"- {p}" for p in problems] + [""]
    if page.get("incomplete"):
        out += [f"**Incomplete:** {' and '.join(page['incomplete'])} is not connected; only what the owner's own data shows about them is counted.", ""]
    out += ["| Line | " + " | ".join(f"{n} to date" if page["as_of"].startswith(str(n)) else str(n) for n in years) + " |",
            "|---|" + "---:|" * len(years)]
    for name, key, sign in (("Cash avoided on trips (fallback − fees)", "trips", 1), ("Redeemed credits and benefits", "credits", 1),
                            ("Cashback", "cashback", 1), ("**Income**", "income", 1), ("Point purchases", "purchases", -1),
                            ("Annual fees", "fees", -1), ("Other costs", "other", -1),
                            (f"Opportunity cost ({page['rate'] * 100:g}% cashback on the same spending)", "opportunity", -1),
                            ("**Net profit**", "profit", 1)):
        out.append(f"| {name} | " + " | ".join(show(sign * res[n][key]) for n in years) + " |")
    out += ["", "Unredeemed points are not part of the result. Lounge visits and phone cover are estimates."]
    out += [f"- {n}" for n in y["notes"]]
    if page["missing"]:
        out += ["", "**Still missing (ask or look up, then record):**"] + [f"- {m['text']}" for m in page["missing"]]
    return "\n".join(out)



def to_markdown(r):
    out = [f"# Points & Miles — as of {r['as_of']} (ledger version {r['ledger_version']})", ""]
    if r.get("from_backup"):
        out += [f"**{r['from_backup']}**", ""]
    prog = r.get("progress")
    if prog:
        missing = pg.not_read_line(prog)
        if not prog["history_from"]:
            out += ["**Not set yet:** how far back to collect history.", ""]
        if missing:
            out += [f"**Not read yet:** {missing}. The numbers below may be incomplete.", ""]
        if pg.left_out_line(prog):
            out += [f"**Left out:** {pg.left_out_line(prog)}.", ""]
        for c in prog.get("conflicts", []):
            out += [f"**Check:** {c}.", ""]
    out.append("## Balances")
    out.append("| Program | Balance | As of | Source | State |")
    out.append("|---|---:|---|---|---|")
    for a in r["balances"]["accounts"]:
        b = "unknown" if a["balance"] is None else f"{a['balance']:,} {a['unit']}"
        src = (a.get("source") or {}).get("name") or (a.get("source") or {}).get("kind") or ""
        if a.get("link"):
            src = f"[{src}]({a['link']})"
        state = a["state"] + (f" ({a['age_days']} days old)" if a["state"] == "stale" else "")
        out.append(f"| {a['nickname']} | {b} | {a['as_of'] or '—'} | {src} | {state} |")
        if a.get("aggregator"):
            g = a["aggregator"]
            out.append(f"| ↳ {g['source'].get('name') or 'aggregator'} | {g['balance']:,} | "
                       f"{g.get('freshness') or 'age unknown'} | not counted | |")
    out += ["", crd.to_markdown(r["credits"]), ""]
    out.append(exp.to_markdown(r["deadlines"]["items"], r["deadlines"]["days"], dt.date.fromisoformat(r["as_of"])))
    if r["deadlines"]["unknown"]:
        out.append("")
        out.append("**Deadlines whose date is unknown** (unknown is not safe): " + "; ".join(r["deadlines"]["unknown"]))
    out += ["", results_markdown(r["page"], r["year_in_review"]), ""]
    c = r["collection"]
    out.append("## What was read")
    if prog and prog["items"]:
        since = f" since {prog['history_from']}" if prog["history_from"] else ""
        out += ["", f"| Program or card | Balance | History{since} | Awards | Status | Credits | Transactions |", "|---|---|---|---|---|---|---|"]
        for row in pg.rows(prog):
            out.append(f"| {row['label']} | {row['balance']} | {row['history']} | {row['awards']} | {row['status']} | {row['credits']} | {row['transactions']} |")
        out.append("")
    for a in c["accounts"]:
        span = f"{a['first']} to {a['last']}" if a["first"] else "no rows"
        flag = " — totals preliminary until you decide on the marked rows" if a["preliminary"] else ""
        out.append(f"- {a['source']} — {a['account']}: {a['rows_counted']} rows, {span}{flag}")
    if c["problems"]:
        out.append("")
        out.append("**Could not be read completely:**")
        out += [f"- {p['what']}: {p['state']} — {p['why']}" for p in c["problems"]]
    if c["open_links"] or c["rows_not_shown"]:
        out.append("")
        out.append(f"**Waiting for your decision:** {c['open_links']} pair(s) of rows that may be the same, "
                   f"{c['rows_not_shown']} row(s) no longer shown on a site. The earlier rows stay counted until "
                   f"you decide.")
    out += ["", r["refresh_note"]]
    if prog and prog["next"]["step"] != "report":
        n = prog["next"]
        out += ["", "## Next step toward the full report", n["do"]] + ([f"Tell the person: {n['say']}"] if n.get("say") else [])
        out += [f"- `{q['id']}` {q['ask']} {q.get('why') or ''} [{' / '.join(q['options'])}]" for q in n.get("questions", [])]
    return "\n".join(out)


def page_pictures(page, folder):
    """The logos and card pictures this page shows; the person's own come from their ledger folder."""
    cards = {c["id"]: c["picture"] for c in page["cards"]}
    found = pictures.load("cards", set(cards.values()) - {None}, folder / "pictures")
    return {"programs": pictures.load("programs", page["programs"], folder / "pictures"),
            "cards": {k: found[p] for k, p in cards.items() if p in found},
            "wordmarks": pictures.load("wordmarks", page["programs"])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--transactions", nargs="*", default=[])
    ap.add_argument("--today")
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--year", type=int)
    ap.add_argument("--facts")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--html", help="where to write the HTML page (default: the ledger folder's reports/)")
    ap.add_argument("--no-pictures", action="store_true", help="draw tiles instead of program logos and card pictures")
    import cardstore
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    from_backup = None
    try:
        led = fl.load(a.ledger)
    except fl.LedgerError as e:
        import fpstore
        good = fpstore.newest_good_backup(Path(a.ledger).resolve().parent)
        if not good:
            print(json.dumps({"refused": str(e)}))
            sys.exit(2)
        led, from_backup = good
    if not from_backup:
        try:
            a.transactions = cardstore.local_inputs(led, a.ledger, a.transactions)
        except fl.LedgerError as e:
            print(json.dumps({"refused": str(e)}))
            sys.exit(2)
    r = build(led, today, a.transactions, a.days, a.year, a.facts)
    if from_backup:
        r["from_backup"] = (f"ledger.json cannot be read; this report is shown read-only from the backup "
                            f"{from_backup} (version {led['version']}). Nothing is written until you decide how to "
                            f"restore.")
    folder = Path(a.ledger).resolve().parent
    if (not a.html and a.format == "md" and not from_backup and (folder / "bin" / "commit").is_file()
            and (folder / "reports").is_dir()):  # the person's ledger folder, not a ledger file they attached
        a.html = str(folder / "reports" / f"report-{today.isoformat()}.html")  # never older than the text
    if a.html:
        Path(a.html).write_text(report_page.render(r["page"], not_read(r), {} if a.no_pictures else page_pictures(r["page"], folder)), encoding="utf-8")
    if a.format == "md":
        print(to_markdown(r) + (f"\n\nThe report page: {a.html}" if a.html else ""))
    else:
        print(json.dumps(r, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
