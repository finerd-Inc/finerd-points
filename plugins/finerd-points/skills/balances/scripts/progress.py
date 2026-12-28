"""finerd points — how far the person is from the full report: what is read, what is left, the next step.

The finished report is the goal, and `next` is the one step that brings it closer: `do` is for the assistant,
`say` is what the person hears, `waits_for` is "person" when only they can act (sign in, answer) and None when the
assistant goes on by itself.

The full report needs, for every program in the inventory, its balance, its history since `history_from`, its
awards (free nights, upgrades, companion certificates) and, where the program has tiers, the person's status; for
every card, all its transactions since then, saved in the folder, and for a card whose catalog entry has credits, what
the issuer shows as used. Then the rows only the person can judge, what has to be looked up elsewhere, and last the
answers only the person has. A part the person
leaves out, and a question they cannot answer, is recorded, so nobody asks again and the report still names it. Only a read through `collect` counts: a program counts as read
when a source account names it as its `inventory`, and a balance typed in by hand reads no history or
awards. `ledger.py open`, `apply` and `progress` print this, so every conversation, in any app, knows the
next step from the ledger itself rather than from memory.

Python 3.9+, standard library only.
"""
import datetime as _dt
import re

import fpledger as fl

AGGREGATOR_SOURCE_KINDS = ("aggregator",)
AGGREGATOR_OBS_KINDS = ("awardwallet", "aggregator")
DONE_STATES = ("complete", "ends_unreconciled")
REACH_DAYS = 7  # a history counts as read when it reaches within this many days of the day it was read


def _catalog():
    try:
        import fpfacts as ff
        return ff.load_catalog()
    except Exception:  # a skill folder without the catalog: card credits are judged without it
        return None


default_history_from = fl.default_history_from


def _links(led):
    """(inventory id -> [(source, account)], conflicts). Direct sources only (an aggregator never stands in for a
    site), and only accounts of the same person as the inventory item: a link between two people's accounts
    (refused since 0.2.4, possible in older ledgers) is named as a conflict instead."""
    item = {i["id"]: i for i in led.get("inventory", [])}
    out, conflicts = {}, []
    for s in led.get("sources", []):
        if s["kind"] in AGGREGATOR_SOURCE_KINDS:
            continue
        for a in s["accounts"]:
            inv = a.get("inventory")
            if not inv:
                continue
            owner = (item.get(inv) or {}).get("person")
            if owner and a.get("person") and owner != a["person"]:
                conflicts.append(f"{s['name']} — {a.get('label') or a['id']} belongs to {a['person']} but is linked "
                                 f"to {(item.get(inv) or {}).get('label', inv)}, which belongs to {owner}; its rows "
                                 f"may be counted there")
                continue
            out.setdefault(inv, []).append((s, a))
    return out, conflicts


def _coverages(links, section):
    """Newest recorded first, so that of two with the same `read_at` the later one is the latest."""
    return [c for s, a in links for c in reversed(s.get("coverage", []))
            if c["account"] == a["id"] and c["section"] == section]


def _why(c):
    return c.get("stop_reason") or {"partial": "not read to its end",
                                    "ends_unreconciled": "both ends reached, continuity not shown",
                                    "unavailable": "the site did not show it"}.get(c["state"], c["state"])


def _merge(intervals):
    out = []
    for f, t in sorted(intervals):
        if out and _dt.date.fromisoformat(f) <= _dt.date.fromisoformat(out[-1][1]) + _dt.timedelta(days=1):
            out[-1][1] = max(out[-1][1], t)
        else:
            out.append([f, t])
    return out


def _partly(part, unfinished):
    return {"state": "partly", **part, **({"unfinished": True} if unfinished else {})}


def _stopped_early(links):
    """The accounts' latest reads that stopped before their end."""
    reads = [r for r in (_coverages([link], "activity") for link in links) if r]
    return [c for c in (max(r, key=lambda c: c["read_at"]) for r in reads) if c["state"] == "partial"]


def _more_to_read(links, history_from, reach):
    """Can the sites still give more? Judged by what was asked of them, not by what came back: a site whose own end
    came first has no more to give. Yes when an account's latest read stopped early, or when the reads that reached
    an end did not ask for everything from `history_from` until now."""
    covs = _coverages(links, "activity")
    if _stopped_early(links):
        return True
    if max(covs, key=lambda c: c["read_at"])["state"] == "unavailable":
        return False
    asked = _merge([tuple(c["requested"]) for c in covs if c["state"] in DONE_STATES])
    return not any((not history_from or f <= history_from) and t >= reach for f, t in asked)


def _history(links, history_from):
    """Read = complete reads join, without a gap, from `history_from` to within a week of the latest read of this
    history (a failed later read counts as the latest, so an old complete read does not hide it). Partly and
    `unfinished` = more could still be read; partly without it = the site itself shows no more."""
    covs = _coverages(links, "activity")
    if not covs:
        return {"state": "not_read"}
    last = max(covs, key=lambda c: c["read_at"])
    done = [c for c in covs if c["state"] in DONE_STATES and c.get("covered")]
    latest = last["read_at"][:10]
    reach = (_dt.date.fromisoformat(latest) - _dt.timedelta(days=REACH_DAYS)).isoformat()
    more = _more_to_read(links, history_from, reach)
    if done:
        spans = _merge([tuple(c["covered"]) for c in done])
        for f, t in spans:
            if (not history_from or f <= history_from) and t >= reach and not _stopped_early(links):
                return {"state": "read", "from": f, "to": t, "read_at": latest}
        why = "complete only " + ", ".join(f"from {f} to {t}" for f, t in spans)
        for c in _stopped_early(links) or ([last] if last["state"] not in DONE_STATES else []):
            why += f"; the read of {c['read_at'][:10]}: {_why(c)}"
        return _partly({"read_at": latest, "why": why}, more)
    out = _partly({"why": _why(last), "read_at": last["read_at"]}, more)
    if last.get("covered"):
        out["from"], out["to"] = last["covered"]
    return out


def _awards(led, item_id, links):
    certs = [c for c in led.get("certificates", []) if c.get("account") == item_id]
    covs = _coverages(links, "certificates")
    if covs:
        last = max(covs, key=lambda c: c["read_at"])
        if last["state"] == "complete":
            return {"state": "read", "count": len(certs), "read_at": last["read_at"]}
        if last["state"] == "unavailable":
            return {"state": "read", "count": len(certs), "read_at": last["read_at"], "note": _why(last)}
        return _partly({"count": len(certs), "why": _why(last), "read_at": last["read_at"]},
                       last["state"] == "partial")
    return {"state": "not_read", "count": len(certs)}  # awards recorded without a read of the awards page


def _status(led, item_id, catalog, obs):
    """None when the catalog has no tiers for the program. Read = the tier, or the numbers toward one, is on record;
    a member without a tier is recorded as «Member»."""
    program = next((a["program"] for a in led.get("accounts", []) if a["id"] == item_id), None)
    rule = ((catalog or {}).get("status") or {}).get("programs", {}).get(program)
    if not rule and "status" not in ((catalog or {}).get("programs", {}).get(program) or {}).get("reads", ()):
        return None
    fields = [re.compile(r"^(status_tier|status|elite_status|tier)$")]
    fields += [re.compile("^" + re.escape(f).replace(r"\{year\}", r"\d{4}").replace(r"\{cycle\}", r"[\d_-]+") + "$")
               for m in (rule or {"metrics": {}})["metrics"].values() for f in m["fields"]]
    seen = [o for o in obs if o["subject"] == f"account:{item_id}" and any(rx.match(o["field"]) for rx in fields)]
    if not seen:
        return {"state": "not_read"}
    return {"state": "read", "as_of": max(o["as_of"] for o in seen)}


def _transactions(led, card, links, today, archive_known):
    """Read = the card's archive in the folder, together with complete reads of its own site, holds every day from
    `history_from` (or the day the card was opened) to within a week of the latest read. A finance app is another way to
    get the rows, not a copy in the folder."""
    start = led["_meta"]["setup"].get("history_from")
    since = card.get("opened_on") or card.get("held_from")
    if start and fl.is_date(since):
        start = max(start, since)
    if start and fl.is_date(card.get("closed_on")) and card["closed_on"] < start:
        return {"state": "read", "note": "closed before this period"}
    link = card.get("finance_link") or {}
    archived = link.get("app") == "cardstore"
    covs = [c for c in _coverages(links, "activity") if c["state"] in DONE_STATES and c.get("covered")]
    spans = _merge([tuple(c["covered"]) for c in covs] + ([tuple(x) for x in link.get("intervals", [])] if archived else []))
    if not spans:
        if archived:
            return _partly({"why": "files are saved, but no period is confirmed as complete"}, True)
        if not archive_known:
            return {"state": "not_checked"}
        return {"state": "not_read"}
    reads = [c["read_at"][:10] for c in covs] + ([link["read_at"]] if archived and link.get("read_at") else [])
    latest = max(reads) if reads else (today or _dt.date.today()).isoformat()
    reach = (_dt.date.fromisoformat(latest) - _dt.timedelta(days=REACH_DAYS)).isoformat()
    if fl.is_date(card.get("closed_on")):
        reach = min(reach, card["closed_on"])
    for f, t in spans:
        if (not start or f <= start) and t >= reach:
            return {"state": "read", "from": f, "to": t, "read_at": latest}
    return _partly({"why": "saved only " + ", ".join(f"from {f} to {t}" for f, t in spans), "read_at": latest}, True)


def _balance(led, item_id, obs):
    cur = fl.current(led, f"account:{item_id}", "balance", obs)
    if not cur:
        return {"state": "not_read"}
    return {"state": "read", "as_of": cur["as_of"], "source": cur["source"].get("kind")}


def _card_needs_credits(card, catalog):
    if catalog is None:
        return bool(card.get("catalog_ref"))
    cf = catalog["cards"].get(card.get("catalog_ref") or "")
    return bool(cf and cf.get("benefits"))


def _credits(led, card, links, obs, today=None):
    """Read = the issuer's benefits page was read (a `benefits` read) or the card's own activity was read
    completely. A linked finance app saves nothing in the folder, so the link alone is not a read; neither are
    credits recorded one by one, without the page read."""
    link = card.get("finance_link") or {}
    if link.get("app") == "cardstore":
        if not _coverages(links, "benefits"):
            # As for a program's history: read up to within a week of the latest import, however old that is now.
            start = led["_meta"]["setup"].get("history_from")
            if start and fl.is_date(card.get("opened_on")):
                start = max(start, card["opened_on"])
            latest = _dt.date.fromisoformat(link["read_at"]) if link.get("read_at") else today or _dt.date.today()
            reach = (latest - _dt.timedelta(days=REACH_DAYS)).isoformat()
            if start and any(a <= start and b >= reach for a, b in link.get("intervals", [])):
                return {"state": "read", "via": "card_activity"}
        # An incomplete archive does not undo what was read another way.
        rest = _credits(led, {**card, "finance_link": link.get("replaces")}, links, obs, today)
        if rest["state"] == "read" or _coverages(links, "benefits"):
            return rest
        return _partly({"via": "card_activity", "why": "Local card history has gaps or unresolved rows."}, True)
    page = _coverages(links, "benefits")
    if page:
        last = max(page, key=lambda c: c["read_at"])
        if last["state"] in ("complete", "unavailable"):
            return {"state": "read", "via": "issuer_page", "read_at": last["read_at"]}
        return _partly({"via": "issuer_page", "why": _why(last), "read_at": last["read_at"]},
                       last["state"] == "partial")
    covs = _coverages(links, "activity")
    if covs:  # the latest read of the card's activity decides, so an old complete one does not hide a failed one
        last = max(covs, key=lambda c: c["read_at"])
        if last["state"] in DONE_STATES:
            return {"state": "read", "via": "card_activity", "read_at": last["read_at"]}
        return _partly({"via": "card_activity", "why": _why(last), "read_at": last["read_at"]},
                       last["state"] == "partial")
    recorded = sum(1 for o in obs if o["subject"].startswith(f"benefit:{card['id']}/"))
    return {"state": "not_read", "count": recorded} if recorded else {"state": "not_read"}


PART_WORDS = {"cards": "list of cards", "balance": "balance", "history": "history", "awards": "awards", "status": "status",
              "credits": "credits", "transactions": "transactions"}
HOW = {"cards": "every card behind the sign-in joins the inventory (`add_inventory`, `add_card`), then observe `inventory:<bank id>` `cards` with their ids; the cards themselves are read in the same visit",
       "history": "each row with its own words, never one total: they say where the points came from (purchases, a welcome bonus that may come in small monthly parts, offers); "
                  "a page that shows only a total usually has the rows behind «activity», «details» or a filter by type; for every award booking also the travel dates, nights and fees, from the program's bookings page",
       "status": "observe `status_tier` as the site shows it (`Member` when there is none) and the nights, points or money "
                 "counted toward the next tier; also the points' expiry date when shown",
       "transactions": "every transaction, saved with `references/card-archive.md`, together with the annual fee and the "
                       "day the card was opened when shown; where the bank has a travel portal, also its trips page (hotel or route, dates, cabin, price), "
                       "recorded as `paid_trip:<id>` (`references/finding-answers.md`)"}
# What the report still lacks and where it is found, in this order; each way is described in `references/finding-answers.md`.
FIND = {"who_pays": "whether somebody else pays with a card too: the cardholder column of the bank's file, its statement, the card list on the site, its emails",
        "propose": "bought points, fees and trips found in the transactions: run `points_flow.py propose` and record what it prepares; tell the person in one sentence, do not ask",
        "joined": "a company the person pays that has tiers, and no account of theirs is known: the email first, at every address, then the company's site; an account is added with "
                  "`add_account` and read like any other",
        "reached": "since when a status is held, and how it came: the program's page and history, then every mailbox for the message about reaching, keeping or matching it, also "
                   "forwarded ones and ones that came through a group address",
        "closed": "a yearly fee that did not come: the bank's card list and the card's statements, then emails about closing the account or a fee given back; closed is `card:<id>` `closed` true",
        "hidden_card": "a card no sign-in has shown: the program names it in its history; it is behind another sign-in at its bank",
        "lounge": "lounge visits: Priority Pass visit history, then the visit emails, then who travelled along",
        "trip": "points spent without a trip: the booking email of that day, then the program's bookings page",
        "sources": "points whose source is not on record: the rows of the program's own history, or its filter by type; never spending because there is a card",
        "welcome": "a card without a welcome bonus on record: the rows of the program's history from the day it was opened, also small ones that come every month; then the offer's email",
        "older": "months a site no longer shows: the program's and the hotels' emails, the bank's transfers to the program, older statements",
        "booked": "the booking date of a free night: the booking email, else the stay itself",
        "stay": "a stay without a payment: point histories of every person in the ledger, the hotel's and the program's emails, the banks' transfers",
        "others": "somebody else's points and cards in the person's own data: emails that name another member, points moved or pooled, bookings that are not in their own account, "
                  "nights without a hotel; record each as a trip or a `found:<person>/<name>` `trace`",
        "gift": "free nights given away: the booking emails after that day; a stay found is a trip `for_guest`",
        "purchase": "a points purchase: the seller's email of that day, then the program's history of every person in the ledger",
        "credit": "credits not known to be used: the issuer's benefits page, then the wallet the credit goes to (Uber, Bilt, United TravelBank and the like)",
        "cash_back": "cash back taken: the bank's rewards summary for the year, else the credits in the card's transactions",
        "phone": "phone bills: the transactions of these cards",
        "held": "since when a card is held: the card's account page, the oldest statement, the approval email",
        "segment": "personal or business: the card's name on its site or statement",
        "paid": "trips paid with money: `lookups.py` lists the charges; booking emails, then the bookings pages; record each as `paid_trip:<id>` `booking`, also the ones not found",
        "one_date": "a price read on one later date: the days around it too (`lookups.py --typical`), then the typical one",
        "bill": "the room price of a paid stay: the hotel's bill in the program's past stays or in the email, else the nightly rate and taxes of the booking email; dinner, parking and "
                "spa are left out",
        "price": "prices without points: `lookups.py` says for each trip what the person's own paid trips show and what to look up"}


def _skipped(led, item_id, obs):
    """What the person decided to leave out: {part: why}."""
    o = fl.current(led, f"inventory:{item_id}", "skip", obs)
    value = o["value"] if o else []
    said = next((x for x in obs if o and x["id"] == o["observation"]), {})
    why = said.get("note") or ("the person left it out" if (said.get("source") or {}).get("kind") == "person" else "not read")
    return {p: why for p in (value if isinstance(value, list) else [value])}


def _login(item, card, account, catalog):
    """The company whose site shows this item, so that everything behind one sign-in is read in one visit."""
    cards = (catalog or {}).get("cards", {})
    if item["kind"] == "bank":
        name = item["label"]
    elif item["kind"] == "card":
        name = (cards.get((card or {}).get("catalog_ref") or "") or {}).get("issuer")
    else:
        program = (account or {}).get("program")
        bank = ((catalog or {}).get("programs", {}).get(program) or {}).get("kind") == "bank" or program == "bilt-rewards"
        name = next((c["issuer"] for c in cards.values() if bank and c.get("rewards_program") == program), None)
    return name and (name, item.get("person"))


def _site(item, card, account, catalog):
    """The host to open for this item: the catalog's `hosts` of the program, or of the program that belongs to the
    card's bank. None when the catalog does not know it: then the host comes from the person."""
    programs = (catalog or {}).get("programs", {})
    if item["kind"] == "card":
        cards = (catalog or {}).get("cards", {})
        entry = cards.get((card or {}).get("catalog_ref") or "") or {}
        own = entry.get("hosts") or next((programs[c["rewards_program"]].get("hosts") for c in cards.values()
                                          if entry.get("issuer") and c.get("issuer") == entry["issuer"]
                                          and (programs.get(c.get("rewards_program")) or {}).get("kind") == "bank"), None)
    elif item["kind"] == "bank":
        own = next((_site({"kind": "card"}, {"catalog_ref": ref}, None, catalog)
                    for ref, c in (catalog or {}).get("cards", {}).items() if c.get("issuer") == item["label"]), None)
        return own
    else:
        own = (programs.get((account or {}).get("program")) or {}).get("hosts")
    return own[0] if own else None


def _lounge_cards(led, catalog, obs):
    """Cards with lounge entry whose visits nobody has looked up yet."""
    known = {o["subject"].split("/")[0][8:] for o in obs if o["field"].endswith("_visits")} | {
        c for o in obs if o["field"] == "looked" and o["subject"].startswith("question:lounge:") for c in o["subject"].split(":")[-1].split("+")}
    return [c["id"] for c in led.get("cards", []) if not c.get("closed_on") and c["id"] not in known and any(
        (b.get("gives") or {}).get("what") == "lounge" for b in ((catalog or {}).get("cards", {}).get(c.get("catalog_ref") or "") or {}).get("benefits", []))]


def _sign_ins(todo, whose, host):
    """Every site still to be read, once each: [{site, host, items, bank}]. Programs first, banks last: a bank signs the
    person out within minutes, so its sign-in should be the freshest."""
    out = {}
    for i in todo:
        key = i["login"] or ("", i["id"])
        s = out.setdefault(key, {"site": i["login"][0] if i["login"] else whose(i), "host": None, "items": [], "bank": bool(i["login"])})
        s["items"].append(i["id"])
        s["host"] = s["host"] or host(i)
    return sorted(out.values(), key=lambda s: s["bank"])


def _unlisted(led, catalog, obs, known=()):
    """Programs the person's own cards earn in, or that a card or a tier they hold gives a status in, and nobody listed:
    [(what brings it, program id, how)]. known: every account ever added, also one that turned out not to exist."""
    have = {(a["program"], a["person"]) for a in [*led.get("accounts", []), *known]}
    out, seen = [], set()
    for c in led.get("cards", []):
        fact = (catalog or {}).get("cards", {}).get(c.get("catalog_ref") or "") or {}
        for program in filter(None, [fact.get("rewards_program"), *fact.get("also_earns", [])]):
            key = (program, c["person"])
            if key not in have | seen and not c.get("closed_on") and "rewards_program" not in _skipped(led, c["id"], obs):
                seen.add(key)
                out.append((c, program, "earns"))
        for g in [b["gives"] for b in fact.get("benefits", []) if (b.get("gives") or {}).get("what") == "status"]:
            key = (g["program"], c["person"])
            if key not in have | seen and not c.get("closed_on"):
                seen.add(key)
                out.append((c, g["program"], f"can give {g['tier']} at"))
    rules = ((catalog or {}).get("status") or {}).get("programs", {})
    for a in led.get("accounts", []):
        now = fl.current(led, f"account:{a['id']}", "status_tier", obs)
        tier = next((t for t in rules.get(a["program"], {}).get("tiers", []) if now and fl.plain_tier(t["name"]) == fl.plain_tier(now["value"])), {})
        for program, gives in (tier.get("matches") or {}).items():
            if (program, a["person"]) not in have | seen:
                seen.add((program, a["person"]))
                out.append((a, program, f"{tier['name']} can be matched to {gives} at"))
    return out


def _step(step, do, say=None, **more):
    return {"step": step, "waits_for": "person" if say else None, "do": do, **({"say": say} if say else {}), **more}


SETUP = _step("setup", "There is no ledger in this folder. If the person keeps one elsewhere, open that folder. Otherwise set it "
              "up with the `points` skill now, then go on to the first program.")


def _names(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def progress(led, catalog=None, today=None, archive_known=True, known=None):
    """{history_from, items: [{id, label, kind, parts, left}], left, next}. archive_known: False when the card
    archives beside the ledger cannot be seen (a chat that holds only ledger.json). known: every account of the ledger, when `led` leaves out the unused ones."""
    if catalog is None:
        catalog = _catalog()
    known = known or led.get("accounts", [])
    led = fl.read_here(fl.without_unused(led))
    hf = led["_meta"]["setup"].get("history_from")
    if not fl.is_date(hf):
        hf = None  # an unusable date counts as not asked
    links, conflicts = _links(led)
    obs = [o for o in fl.active_observations(led) if o["source"].get("kind") not in AGGREGATOR_OBS_KINDS]
    cards = {c["id"]: c for c in led.get("cards", [])}
    accounts = {a["id"]: a for a in led.get("accounts", [])}
    owner = next((p["id"] for p in led.get("people", []) if p.get("role") == "owner"), None)
    people = {p["id"]: p.get("name") or p["id"] for p in led.get("people", [])}
    unlisted = _unlisted(led, catalog, obs, known)
    items = []
    for it in led.get("inventory", []):
        if it["kind"] == "bank":  # known from its email only: open until its page has shown which cards there are
            if fl.current(led, f"inventory:{it['id']}", "cards", obs) is None and "cards" not in _skipped(led, it["id"], obs):
                items.append({"id": it["id"], "label": it["label"], "kind": "bank", "person": it.get("person"),
                              "parts": {"cards": {"state": "not_read"}}, "left": ["cards"], "login": _login(it, None, None, catalog)})
            continue
        if it["kind"] not in ("program", "card"):
            continue
        lk = links.get(it["id"], [])
        if it["kind"] == "program":
            parts = {"balance": _balance(led, it["id"], obs), "history": _history(lk, hf),
                     "awards": _awards(led, it["id"], lk)}
            status = _status(led, it["id"], catalog, obs)
            if status:
                parts["status"] = status
            reads = ((catalog or {}).get("programs", {}).get((accounts.get(it["id"]) or {}).get("program")) or {}).get("reads")
            if reads:  # a rental company: a tier and perhaps points or free days, no history worth the person's time
                parts = {k: v for k, v in parts.items() if k in reads}
        else:
            card = cards.get(it["id"])
            if card is None or not _card_needs_credits(card, catalog):
                parts = {"credits": {"state": "none_known"}}
            else:
                parts = {"credits": _credits(led, card, lk, obs, today)}
            if card is not None:
                parts["transactions"] = _transactions(led, card, lk, today, archive_known)
        for k, why in _skipped(led, it["id"], obs).items():
            if k in parts and (parts[k]["state"] == "not_read" or parts[k].get("unfinished")):
                parts[k] = {"state": "skipped", "why": why}
        left = [k for k, v in parts.items() if v["state"] == "not_read" or v.get("unfinished")]
        items.append({"id": it["id"], "label": it["label"], "kind": it["kind"], "person": it.get("person"),
                      "parts": parts, "left": left, "login": _login(it, cards.get(it["id"]), accounts.get(it["id"]), catalog)})
    todo = [i for i in items if i["left"]]
    partly = [f"{i['label']} ({k})" for i in items for k, v in i["parts"].items() if v["state"] == "partly"]
    whose = lambda i: i["label"] + (f" ({people.get(i['person'], i['person'])})" if i.get("person") not in (None, owner) else "")  # noqa: E731
    if not hf:
        dflt = default_history_from(today, led["_meta"]["setup"].get("timezone"))
        nxt = _step("history_from", f"This ledger has no history date. Record the default, "
                    f"{{\"op\":\"set_setup\",\"key\":\"history_from\",\"value\":\"{dflt}\"}}, in the next batch "
                    f"and tell the person in one sentence that history is collected from {dflt}; another date only "
                    f"if they ask. History reads are refused until it is set.", default=dflt)
    elif not items:
        nxt = _step("inventory", "Find the person's programs and cards yourself, do not ask for a list, nor whether you may look. Before you write "
                    "to the person, look in their connected email (`references/email-senders.md`: senders and dates only), not in a finance app: "
                    "a bank's own site shows the cards the email missed. Save what you found at once, without asking whether the list is right; keep "
                    "the uncertain ones for the question at the end. Say in one sentence what you found and where, and go on. Only "
                    "when nothing is connected, or nothing was found, ask `ask_instead`.",
                    ask_instead="Which loyalty programs and which credit cards do you have? List them all, also the ones you rarely use.")
    elif unlisted:
        names = [f"{c['nickname']} {how} {_program(p, catalog)}" for c, p, how in unlisted]
        tiers = any(how != "earns" for *_, how in unlisted)
        nxt = _step("inventory", f"Not on the person's list, but their cards or tiers lead there: {'; '.join(p for _, p, _ in unlisted)}. Add each to "
                    f"the inventory with `add_account` now, without asking, and say it in one sentence ({_names(names)}). Where the site or the "
                    f"person says that no such account exists, record `inventory:<card id>` `skip` [\"rewards_program\"] (`record-shapes.md`)."
                    + (" A card or a tier only offers a status elsewhere: it counts when the other company's own site or email shows it. The card's own benefits page shows whether it was ever enrolled: "
                       "«Enroll» there means the person did not take it. Then look in the email for that company; "
                       "its site joins the one round of sign-ins. Not enrolled and no mail, or no account there: add it all the same and record `inventory:<program id>` `not_used` true." if tiers else ""),
                    programs=[p for _, p, _ in unlisted])
    elif todo:
        i = todo[0]
        visit = [i] + [x for x in todo[1:] if i["login"] and x["login"] == i["login"]]
        site = i["login"][0] if i["login"] else whose(i)
        host = _site(next(x for x in led["inventory"] if x["id"] == i["id"]), cards.get(i["id"]), accounts.get(i["id"]), catalog)
        cut = [f"{PART_WORDS[k]} — {i['parts'][k]['why'].rstrip('.')}" for k in i["left"] if i["parts"][k].get("unfinished")]
        signs = _sign_ins(todo, whose, lambda x: _site(next(y for y in led["inventory"] if y["id"] == x["id"]), cards.get(x["id"]),
                                                      accounts.get(x["id"]), catalog))
        lounge = _lounge_cards(led, catalog, obs)
        if lounge:
            signs.insert(0, {"site": "Priority Pass", "host": "www.prioritypass.com", "items": lounge, "bank": False})
        names = [s["site"] for s in signs]
        nxt = _step("read", f"Read {i['label']} ({', '.join(PART_WORDS[k] for k in i['left'])}) with the `collect` skill: open "
                    + (f"https://{host}" if host else "the site (its address from the person)") + " in the person's own browser "
                    f"when you can reach it. What an earlier finerd points folder or export of the person has from this site's own pages, no older than 30 days, is taken over "
                    f"with its day instead of asking for a sign-in. Ask for all other sign-ins at once: open every site of `sign_ins` in its own tab, see which are signed in "
                    f"already, read and save those without asking, then send `say` once, naming only the others. After «done», open a site again in a new tab when its "
                    f"old one is out of reach; banks first, they sign people out within minutes. Close each tab when its site is saved. Name the source account's `inventory` as {i['id']!r} so this read counts."
                    + "".join(f" {PART_WORDS[k].capitalize()}: {HOW[k]}." for k in HOW if any(k in x["left"] for x in visit))
                    + (f" Behind the same sign-in, read in the same visit: {'; '.join(x['id'] + ' (' + ', '.join(x['left']) + ')' for x in visit[1:])}."
                       if visit[1:] else "")
                    + (f" Stopped early last time: {'; '.join(cut)}. Read it again from the newest row to the end "
                       f"(history back to {hf}); rows already in the ledger are matched, not added twice." if cut else "")
                    + (" Priority Pass: only the visit history (`references/finding-answers.md`)." if lounge else "")
                    + " What the site does not have, or the person does not want read, is recorded as skipped (`record-shapes.md`), "
                      "so nobody asks again; «not now» is not a skip: go on with the next one in `left`.",
                    f"{len(items) - len(todo)} of {len(items)} are done. "
                    + (f"Please sign in to these {len(names)} sites in your browser, all in one go, and tell me when you are done: {_names(names)}. "
                       "Leave out any you cannot open now." if len(names) > 1 else
                       f"One sign-in is left: {names[0]}. Please sign in there in your browser and tell me when you are in.")
                    + (" If you have more than one sign-in at a bank, start with any; I will ask for the others together." if any(s["bank"] for s in signs) else ""),
                    sign_ins=signs, site=host, item=i["id"], label=i["label"], parts=i["left"], same_visit=[x["id"] for x in visit[1:]])
    else:
        have = "; ".join(f"{w}: {', '.join(i['label'] for i in items if i['kind'] == k) or 'none'}"
                         for k, w in (("program", "programs"), ("card", "cards")))
        nxt = _step("report", f"Everything in the inventory is read or left out by the person ({have}). Build the full report "
                    f"(`points-reports`) and show it now, without asking; then ask once whether any other loyalty program, bank or credit "
                    f"card is missing, naming the uncertain ones from the email: each one joins the inventory and is read next."
                    + (f" Read only partly: {'; '.join(partly)}; the report says why." if partly else ""))
    return {"history_from": hf, "items": items, "read": len(items) - len(todo), "total": len(items),
            "conflicts": conflicts,
            "left": [{"item": i["id"], "label": i["label"], "parts": i["left"]} for i in todo], "next": nxt}


def _program(pid, catalog):
    known = (catalog or {}).get("programs", {}).get(pid) or ((catalog or {}).get("status") or {}).get("programs", {}).get(pid) or {}
    return known.get("name") or pid.replace("-", " ").title()


def finish(prog, led, page):
    """What stands between «everything is read» and the report: rows only the person can judge, then what has to be
    found elsewhere (`page["missing"]` with `find`), and only then the answers nothing shows (`ask`). An entry is asked
    only after its search is recorded. Changes `prog["next"]` when there is any."""
    if prog["next"]["step"] != "report":
        return prog
    rows = sum(1 for e in led.get("events", []) if e.get("kind") == "link" and e.get("state") == "unresolved") \
        + sum(1 for r in led.get("records", []) if r.get("not_shown") and not r["not_shown"].get("decision"))
    cards = [c["nickname"] for c in led.get("cards", []) if (c.get("finance_link") or {}).get("app") == "cardstore" and c["finance_link"].get("review")]
    if rows or cards:
        prog["next"] = _step("decide", "Show the person each open pair, with dates, amounts and texts, and record what they say: "
                             + "; ".join(filter(None, [
                                 f"{rows} in the ledger (`resolve_link`, `resolve_not_shown`, `points` skill)" if rows else "",
                                 f"card rows of {', '.join(cards)} (`cardstore.py review`, then `resolve`)" if cards else ""])) + ".",
                             "Everything is read. A few rows look like the same thing twice, and only you can tell. I will show them now.")
        return prog
    obs = fl.active_observations(led)
    todo = [m for m in page["missing"] if m.get("find") and (m["find"] == "paid" or not fl.current(led, f"question:{m['id']}", "looked", obs))
            and not fl.current(led, f"question:{m['id']}", "answer", obs)]
    if any(m["find"] == "who_pays" for m in todo):
        todo = [m for m in todo if m["find"] == "who_pays"]  # whose flights they are, before any is recorded as the person's own
    elif any(m["find"] == "propose" for m in todo):
        todo = [m for m in todo if m["find"] == "propose"]  # what it records answers some of the rest
    elif any(m["find"] != "price" for m in todo):
        todo = [m for m in todo if m["find"] != "price"]  # a price follows from the trips paid with money, so those come first
    if todo:
        kinds = [k for k in FIND if any(m["find"] == k for m in todo)]
        banks = sorted({c["issuer"] for m in todo if m["find"] == "hidden_card" for c in (_catalog() or {}).get("cards", {}).values()
                        if c.get("rewards_program") == m.get("program") and c.get("issuer")})
        sites = [f"{b}, with your other sign-in" for b in banks] + (["Priority Pass"] if "lounge" in kinds else [])
        sites += [s for m in todo for s in m.get("sites", [])]  # the bookings pages of the paid trips, in the same single round
        prog["next"] = _step("look_up", "Find these yourself, without asking the person; `references/finding-answers.md` says how for each: "
                             + "; ".join(FIND[k] for k in kinds) + ". Email and saved data first."
                             + (f" Sites that need a sign-in ({_names(sites)}, and any bookings page the emails leave open) are asked for once, all together."
                                if sites else "")
                             + " Record what is found with its source. Where every place was searched and nothing found, observe `question:<id>` `looked` "
                               "with the list of places: the report then names it, and it is not searched again.",
                             look_up=[{k: m[k] for k in ("id", "text", "find", "price") if m.get(k)} for m in todo], sign_ins=sites)
        return prog
    ask = [m for m in page["missing"] if m.get("ask") and not fl.current(led, f"question:{m['id']}", "answer", obs)]
    if ask:
        ask.sort(key=lambda m: -(m.get("worth") or 0))  # the answer that moves the report most comes first
        m = ask[0]
        prog["next"] = _step("answers", "First build and show the report as it is, once. Then ask this one question and nothing else, with `ask`, one sentence from `why`, and "
                             "the `options` as buttons where the host has them (AskUserQuestion in Claude Code), else as a short list. «I don't know» is always possible. "
                             "Record the answer as `question:<id>` `answer` (`record-shapes.md`; \"unknown\" stays named in the report and is not asked again), "
                             "do what follows from it (`finding-answers.md`, «One question at a time»), and look at `next` again for the next one.",
                             "The report is ready. " + ("One question can make it more exact." if len(ask) == 1 else f"{len(ask)} questions can make it more exact; I ask them one at a time.")
                             + " You can stop at any time.",
                             questions=[{"id": m["id"], "text": m["text"], "ask": m["ask"], "why": m.get("why"), "options": [*m.get("options", []), "I don't know"]}],
                             questions_left=len(ask))
    return prog


def state_text(part):
    """Short plain words for one part, for the report."""
    s = part["state"]
    if s == "not_read":
        return "not read"
    if s == "none_known":
        return "none in the catalog"
    if s == "partly":
        return f"partly: {part.get('why')}"
    if s == "skipped":
        return f"left out: {part['why']}"
    if s == "not_checked":
        return "not checked here"
    if "from" in part:
        return f"from {part['from']}"
    if "count" in part:
        return f"{part['count']} recorded" + (f" ({part['note']})" if part.get("note") else "")
    if "as_of" in part:
        return f"as of {part['as_of']}"
    return {"card_activity": "from the card's activity",
            "issuer_page": "from the issuer's page"}.get(part.get("via"), "read")


def not_read_line(prog):
    """«World of Hyatt: history, awards; Aeroplan: balance, history, awards», or None when nothing is left."""
    if not prog["left"]:
        return None
    parts = {i["id"]: i["parts"] for i in prog["items"]}
    return "; ".join(f"{x['label']}: " + ", ".join(
        PART_WORDS[p] + (" (read only in part)" if parts[x["item"]][p].get("unfinished") else "") for p in x["parts"])
        for x in prog["left"])


def left_out_line(prog):
    """What was not read, by the person's choice or because the site does not have it, or None."""
    out = []
    for i in prog["items"]:
        why = {}
        for k, v in i["parts"].items():
            if v["state"] == "skipped":
                why.setdefault(str(v["why"]).rstrip("."), []).append(PART_WORDS[k])
        if why:
            out.append(f"{i['label']}: " + ", ".join(f"{', '.join(parts)} ({reason})" for reason, parts in why.items()))
    return "; ".join(out) or None


def rows(prog):
    """One row per program and card for the report: what is read of its balance, history, awards and credits."""
    return [{"label": i["label"], "kind": i["kind"],
             **{k: state_text(i["parts"][k]) if k in i["parts"] else "" for k in PART_WORDS}}
            for i in prog["items"]]
