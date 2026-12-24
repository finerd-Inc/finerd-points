"""finerd points — how far the person is from the full report: what is read, what is left, the next step.

The full report needs, for every program in the inventory, its balance, its history since `history_from`
and its awards (free nights, upgrades, companion certificates); for every card whose catalog entry has
credits, what the issuer shows as used. Only a read through `collect` counts: a program counts as read
when a source account names it as its `inventory`, and a balance typed in by hand reads no history or
awards. `ledger.py open`, `apply` and `progress` print this, so every conversation, in any app, knows the
next step from the ledger itself rather than from memory.

Python 3.9+, standard library only.
"""
import datetime as _dt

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
    """Read = the issuer's benefits page was read (a `benefits` read), the card's own activity was read
    completely, or a finance app is linked. Credits recorded one by one, without the page read, are not."""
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
    if link.get("account_id"):
        return {"state": "read", "via": "finance_app"}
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


PART_WORDS = {"balance": "balance", "history": "history", "awards": "awards", "credits": "credits"}


def progress(led, catalog=None, today=None):
    """{history_from, items: [{id, label, kind, parts, left}], left, next}."""
    if catalog is None:
        catalog = _catalog()
    hf = led["_meta"]["setup"].get("history_from")
    if not fl.is_date(hf):
        hf = None  # an unusable date counts as not asked
    links, conflicts = _links(led)
    obs = [o for o in fl.active_observations(led) if o["source"].get("kind") not in AGGREGATOR_OBS_KINDS]
    cards = {c["id"]: c for c in led.get("cards", [])}
    items = []
    for it in led.get("inventory", []):
        if it["kind"] not in ("program", "card"):
            continue
        lk = links.get(it["id"], [])
        if it["kind"] == "program":
            parts = {"balance": _balance(led, it["id"], obs), "history": _history(lk, hf),
                     "awards": _awards(led, it["id"], lk)}
        else:
            card = cards.get(it["id"])
            if card is None or not _card_needs_credits(card, catalog):
                parts = {"credits": {"state": "none_known"}}
            else:
                parts = {"credits": _credits(led, card, lk, obs, today)}
        left = [k for k, v in parts.items() if v["state"] == "not_read" or v.get("unfinished")]
        items.append({"id": it["id"], "label": it["label"], "kind": it["kind"], "person": it.get("person"),
                      "parts": parts, "left": left})
    todo = [i for i in items if i["left"]]
    partly = [f"{i['label']} ({k})" for i in items for k, v in i["parts"].items() if v["state"] == "partly"]
    if not hf:
        dflt = default_history_from(today, led["_meta"]["setup"].get("timezone"))
        nxt = {"step": "history_from", "default": dflt,
               "do": f"This ledger has no history date. Record the default, "
                     f"{{\"op\":\"set_setup\",\"key\":\"history_from\",\"value\":\"{dflt}\"}}, in the next batch "
                     f"and tell the person in one sentence that history is collected from {dflt}; another date only "
                     f"if they ask. History reads are refused until it is set."}
    elif not items:
        nxt = {"step": "inventory",
               "do": "Ask which loyalty programs and credit cards the person has (or look in their connected email, "
                     "`points` skill) and add each to the inventory."}
    elif todo:
        i = todo[0]
        what = ", ".join(PART_WORDS[k] for k in i["left"])
        cut = [f"{PART_WORDS[k]} — {i['parts'][k]['why'].rstrip('.')}" for k in i["left"] if i["parts"][k].get("unfinished")]
        nxt = {"step": "read", "item": i["id"], "label": i["label"], "parts": i["left"],
               "do": f"Read {i['label']} ({what}) with the `collect` skill: ask the person to open the site and sign "
                     f"in. Name the source account's `inventory` as {i['id']!r} so this read counts."
                     + (f" Stopped early last time: {'; '.join(cut)}. Read it again from the newest row to the end "
                        f"(history back to {hf}); rows already in the ledger are matched, not added twice."
                        if cut else "")}
    else:
        have = "; ".join(f"{w}: {', '.join(i['label'] for i in items if i['kind'] == k) or 'none'}"
                         for k, w in (("program", "programs"), ("card", "cards")))
        nxt = {"step": "report",
               "do": f"Everything in the inventory is read ({have}). Build the full report (`points-reports`) and "
                     f"show it; then ask which other loyalty programs and credit cards the person has: each one joins "
                     f"the inventory and is read next."
                     + (f" Read only partly: {'; '.join(partly)}; the report says why." if partly else "")}
    return {"history_from": hf, "items": items, "read": len(items) - len(todo), "total": len(items),
            "conflicts": conflicts,
            "left": [{"item": i["id"], "label": i["label"], "parts": i["left"]} for i in todo], "next": nxt}


def state_text(part):
    """Short plain words for one part, for the report."""
    s = part["state"]
    if s == "not_read":
        return "not read"
    if s == "none_known":
        return "none in the catalog"
    if s == "partly":
        return f"partly: {part.get('why')}"
    if "from" in part:
        return f"from {part['from']}"
    if "count" in part:
        return f"{part['count']} recorded" + (f" ({part['note']})" if part.get("note") else "")
    if "as_of" in part:
        return f"as of {part['as_of']}"
    return {"finance_app": "from the finance app", "card_activity": "from the card's activity",
            "issuer_page": "from the issuer's page"}.get(part.get("via"), "read")


def not_read_line(prog):
    """«World of Hyatt: history, awards; Aeroplan: balance, history, awards», or None when nothing is left."""
    if not prog["left"]:
        return None
    parts = {i["id"]: i["parts"] for i in prog["items"]}
    return "; ".join(f"{x['label']}: " + ", ".join(
        PART_WORDS[p] + (" (read only in part)" if parts[x["item"]][p].get("unfinished") else "") for p in x["parts"])
        for x in prog["left"])


def rows(prog):
    """One row per program and card for the report: what is read of its balance, history, awards and credits."""
    return [{"label": i["label"], "kind": i["kind"],
             **{k: state_text(i["parts"][k]) if k in i["parts"] else "" for k in ("balance", "history", "awards",
                                                                                   "credits")}}
            for i in prog["items"]]
