"""Per-account loyalty histories. Commit immutable JSON first, then switch the ledger manifest."""
import argparse
import copy
import hashlib
import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import fpledger as fl

FORMAT = "finerd-points/loyalty@1"
KEY = "loyalty_history"


def check(ok, message):
    if not ok:
        raise fl.LedgerError(message)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def filename(root, owner, aid, digest):
    check(re.fullmatch(r"[a-f0-9]{64}", digest), "Invalid loyalty checksum")
    p = Path(root)
    check(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._-]*", aid), "Invalid account identifier")
    for name in ("transactions", "loyalty", owner, aid + "." + digest[:16] + ".json"):
        check(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._-]*", name), "Invalid loyalty path")
        p = p / name
        check(not p.is_symlink(), "Refusing symbolic link in loyalty history")
    return p


def files(root, led):
    accounts = {a["id"]: a for a in led["accounts"]}
    for aid, ref in led.get(KEY, {}).items():
        check(aid in accounts, "Loyalty history for an unknown account")
        yield aid, filename(root, accounts[aid]["person"], aid, ref["sha256"])


def day(raw):
    try:
        return datetime.strptime(raw, "%Y%m%d").date().isoformat()
    except ValueError:
        return None


# Only specific historical encodings are moved. Status, balances, future bookings,
# totals, deadlines and unknown extensions are left alone.
DATED = re.compile(
    r"(transfer_in|transfer_out|transfer_recipient|movement|status|purchase_base|purchase_bonus|"
    r"aspire|aspire_bonus|membership_rex|hgv|redemption|booking|refund|award|duty_free_[ab]|"
    r"duty_free_qpoints|expiration|travelbank|flight|rental_points|past_rental|redeemed|auto_redeemed)"
    r"_(20\d\d)_?(\d{4})(_\w+)?$"
)
PROGRAMS = {"amazon": "amazon-rewards", "hyatt": "world-of-hyatt", "ihg": "ihg-one-rewards"}


def classify(field, o):
    """Return section, grouping key, time, type and metric. Never use as_of as an invented posting date."""
    tx, summary = "transactions", "summaries"
    m = re.fullmatch(r"(miles|pqp|pqf)_(20\d{6})_(\w+)", field)
    if m:
        metric, stamp, label = m.groups()
        kind = "flight" if re.fullmatch(r"ua\d+", label) else "earning"
        return tx, stamp + "_" + label, day(stamp), kind, metric
    m = re.fullmatch(r"(rental_points|status_points)_(20\d{6})", field)
    if m:
        return tx, "rental_" + m[2], day(m[2]), "rental", m[1]
    m = re.fullmatch(r"debit_notice_(20\d{6})", field)
    if m:
        return summary, field, day(m[1]), "notice", "notice_amount"
    m = DATED.fullmatch(field)
    if m:
        kind, year, md, suffix = m.groups()
        metric, key = kind, field
        if kind in ("purchase_base", "purchase_bonus"):
            key, kind = "purchase_" + year + md + (suffix or ""), "purchase"
        elif kind == "transfer_recipient":
            key, kind = field.replace("recipient", "out"), "transfer_out"
        elif kind == "award" and suffix == "_cash":
            key, metric = field[:-5], "cash"
        return tx, key, day(year + md), kind, metric
    m = re.fullmatch(r"activity_(\w+)_(\d{4}-\d\d-\d\d)_\d+", field)
    if m:
        return tx, field, m[2], m[1], "detail"
    m = re.fullmatch(r"activity_(\d{6})_\d+", field)
    if m:
        return tx, field, day("20" + m[1]), "activity", o.get("unit", "amount")
    m = re.fullmatch(r"activity_(20\d\d)_(\d\d)_(\d\d)", field)
    if m:
        return tx, field, day("".join(m.groups())), "activity", "detail"
    m = re.fullmatch(r"earn_(20\d\d)_(\d{4})(?:_\d+)?", field)
    if m:
        return tx, field, day(m[1] + m[2]), "earning", "points"
    m = re.fullmatch(r"(points_net|cash_net|summit_earned|summit_status)_(20\d\d_\d\d)", field)
    if m:
        return summary, m[2], m[2].replace("_", "-"), "monthly", m[1]
    m = re.fullmatch(r"posted_net_(20\d\d)_(\d{4})_(\d{4})", field)
    if m:
        start, end = day(m[1] + m[2]), day(m[1] + m[3])
        return (summary, field, start + "/" + end, "period", "net") if start and end else None
    m = re.fullmatch(r"net_rewards_(20\d{6})", field)
    if m:
        return summary, field, day(m[1]), "statement", "net"
    if re.fullmatch(r"travel_bank_event_usd_\d+", field):
        return tx, field, None, "travel_bank", "USD"
    m = re.fullmatch(r"rental_(20\d\d)_\d+", field)
    if m:
        stamp = re.match(r"\d{4}-\d\d-\d\d", o.get("note", ""))
        return tx, field, stamp[0] if stamp else m[1], "rental", "days"
    m = re.fullmatch(r"(?:redemption_\w+_|estoril_)(20\d\d)(?:_points_redeemed)?", field)
    if m:
        return tx, field, m[1], "redemption", "points_redeemed"
    return None


def source_accounts(led):
    return {(s["id"], a["id"]): a.get("inventory") for s in led["sources"] for a in s["accounts"]}


def history_account(o, docs, by_program, owners):
    subject, field = o["subject"], o["field"]
    if subject.startswith("account:"):
        aid = subject[8:]
        if aid in docs:
            return aid, classify(field, o)
    if subject.startswith("card:"):
        m = re.fullmatch(r"(hyatt|ihg|amazon)_(redeemed_)?(20\d\d_\d\d)(?:_(\w+))?", field)
        if m:
            candidates = by_program[owners.get(subject[5:]), PROGRAMS[m[1]]]
            if len(candidates) == 1:
                return candidates[0], ("summaries", subject + ":" + m[3], m[3].replace("_", "-"),
                                       "card_statement", m[4] or "redeemed")
    return None, None


def split(led):
    """Lossless projection. Only this compact ledger is serialized for a migrated folder."""
    core = copy.deepcopy(led)
    docs, groups, rewards = {}, {}, defaultdict(list)
    by_program = defaultdict(list)
    owners = {c["id"]: c["person"] for c in led["cards"]}
    for a in led["accounts"]:
        aid = a["id"]
        by_program[a["person"], a["program"]].append(aid)
        docs[aid] = dict(contract=FORMAT, ledger_id=led["ledger_id"], account=aid, owner=a["person"],
                         program=a["program"], unit=a["unit"], transactions=[], summaries=[],
                         excluded=[], snapshots=[], sources={})
    mapping = source_accounts(led)
    core["records"], core["observations"] = [], []
    for pos, r in enumerate(led["records"]):
        aid = mapping.get((r["source"], r["account"]))
        if aid not in docs or r["section"] != "activity":
            core["records"].append(r)
            continue
        entry = dict(copy.deepcopy(r), record_index=pos)
        docs[aid]["transactions"].append(entry)
        if r["description"].casefold() == "reward bonus" and r.get("state") == "active":
            rewards[aid, r["date"], r["amount"]].append(entry)
    void = {c["target"] for c in led["corrections"] if c.get("action") == "void"}
    states = defaultdict(list)
    for o in led["observations"]:
        if o["subject"].startswith("account:") and o["id"] not in void:
            group = o["source"]["kind"] in ("aggregator", "awardwallet")
            states[o["subject"], o["field"], group].append(o)
    previous = set()
    for (subject, field, _), candidates in states.items():
        if len(candidates) > 1:
            current = fl.current(led, subject, field, candidates)
            keep = {current["observation"]} | {r["observation"] for r in current["conflicts"]}
            previous.update(x["id"] for x in candidates if x["id"] not in keep)
    for pos, o in enumerate(led["observations"]):
        field = o["field"]
        aid, decoded = history_account(o, docs, by_program, owners)
        target = None
        match = re.fullmatch(r"bonus_(20\d\d)_(\d\d)_(\d\d)_(-?\d+)(?:_(\d+))?", field)
        if match and aid and docs[aid]["program"] == "world-of-hyatt":
            date = "-".join(match.groups()[:3])
            rows = rewards[aid, date, int(match[4])]
            ref = re.match(r"^(rec-[\w-]+)\b", o.get("note", ""))
            choices = [x for x in rows if x["id"] == ref[1]] if ref else rows
            if len(choices) == 1 and (ref or not match[5]):
                target = choices[0]
                decoded = ("transactions", target["id"], date, "bonus", "bonus_source")
        if not decoded and aid and o["id"] in previous:
            decoded = ("snapshots", o["id"], o["as_of"], "snapshot", field)
        if not decoded:
            core["observations"].append(o)
            continue
        section, key, when, kind, metric = decoded
        doc = docs[aid]
        if o["id"] in void:
            section, key, target = "excluded", o["id"], None
        if target is None:
            group = (aid, section, key)
            target = groups.get(group)
            if target is None or metric in target["metrics"]:
                target = dict(id=o["id"], date=when, type=kind, metrics={})
                if kind == "flight" and re.fullmatch(r"\d{8}_ua\d+", key):
                    target["flight"] = key.split("_")[1].upper()
                if kind == "card_statement":
                    target["card"] = o["subject"][5:]
                doc[section].append(target)
                groups[group] = target
        if metric in target.get("metrics", {}):
            core["observations"].append(o)
            continue
        target.setdefault("metrics", {})[metric] = o["value"]
        if kind == "qn":
            nights = re.search(r"(\d+) Qualifying Night", str(o["value"]))
            if nights:
                target["metrics"]["qualifying_nights"] = int(nights[1])
        if kind == "activity" and doc["program"] == "flying-blue":
            xp = re.search(r"\bXP (-?\d+)\b", o.get("note", ""))
            if xp:
                target["metrics"]["xp"] = int(xp[1])
        if kind == "flight":
            route = re.search(r"\b[A-Z]{3}-[A-Z]{3}\b", o.get("note", ""))
            if route:
                target["route"] = route[0]
        proof = {k: v for k, v in o.items() if k not in ("value", "subject", "source")}
        sid = sha(encode(o["source"]))[:20]
        doc["sources"][sid] = o["source"]
        proof.update(index=pos, source_key=sid)
        target.setdefault("provenance", {})[metric] = proof
    core[KEY] = {}
    for aid, doc in docs.items():
        core[KEY][aid] = dict(sha256=sha(encode(doc)), transactions=len(doc["transactions"]),
                              summaries=len(doc["summaries"]), snapshots=len(doc["snapshots"]))
    return core, docs


def restore(core, docs):
    """Expand only in memory for legacy reconciliation, correction and evidence readers."""
    led = copy.deepcopy(core)
    pending = defaultdict(dict)
    for aid, doc in docs.items():
        check(doc["contract"] == FORMAT and doc["account"] == aid and doc["ledger_id"] == led["ledger_id"],
              "Mismatched loyalty history")
        for section in ("transactions", "summaries", "excluded", "snapshots"):
            for t in doc[section]:
                if "record_index" in t:
                    i = t["record_index"]
                    check(i not in pending["records"], "Duplicate activity index")
                    entry = {k: v for k, v in t.items() if k not in ("record_index", "metrics", "provenance")}
                    native = {k: v for k, v in t.get("metrics", {}).items() if k not in t.get("provenance", {})}
                    if native:
                        entry["metrics"] = native
                    pending["records"][i] = entry
                for name, metadata in t.get("provenance", {}).items():
                    o = dict(metadata)
                    n = o.pop("index")
                    check(n not in pending["observations"], "Duplicate evidence index")
                    o["source"] = doc["sources"][o.pop("source_key")]
                    o["subject"] = "card:" + t["card"] if t.get("type") == "card_statement" else "account:" + aid
                    o["value"] = t["metrics"][name]
                    pending["observations"][n] = o
    for key, positions in pending.items():
        count = len(led[key]) + len(positions)
        check(all(0 <= n < count for n in positions), "History index out of bounds")
        remaining = iter(led[key])
        led[key] = [positions[n] if n in positions else next(remaining) for n in range(count)]
    return led


def load_docs(root, core):
    docs = {}
    for aid, p in files(root, core):
        try:
            raw = p.read_bytes()
            check(sha(raw) == core[KEY][aid]["sha256"], f"Checksum mismatch for {aid}")
            docs[aid] = json.loads(raw)
        except (OSError, ValueError) as e:
            raise fl.LedgerError(f"Cannot read history for {aid}: {e}") from e
    return docs


def hydrate(root, core):
    if KEY not in core:
        return core
    led = restore(core, load_docs(root, core))
    fl.validate(led)
    return led


def stage(root, led):
    """An old manifest always names the old bytes, even if publication fails halfway."""
    core, docs = split(led)
    check(restore(core, docs) == dict(led, **{KEY: core[KEY]}), "Loyalty round-trip mismatch")
    for aid, dest in files(root, core):
        data = encode(docs[aid])
        if not dest.exists():
            dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=dest.parent)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    os.link(tmp, dest)
                except FileExistsError:
                    pass
            finally:
                os.unlink(tmp)
        check(dest.read_bytes() == data, f"Existing history corrupted for {aid}")
    check(hydrate(root, core) == dict(led, **{KEY: core[KEY]}), "Saved history verification failed")
    return core


def preview(led, base_hash):
    core, docs = split(led)
    check(restore(core, docs) == dict(led, **{KEY: core[KEY]}), "Cannot reconstruct all original records")
    actions = dict(version=led["version"], accounts=len(docs),
                   records_moved=len(led["records"]) - len(core["records"]),
                   observations_moved=len(led["observations"]) - len(core["observations"]),
                   observations_retained=len(core["observations"]),
                   bonus_annotations=sum("bonus_source" in t.get("metrics", {})
                                         for d in docs.values() for t in d["transactions"]),
                   transactions=sum(len(d["transactions"]) for d in docs.values()),
                   summaries=sum(len(d["summaries"]) for d in docs.values()),
                   historical_snapshots=sum(len(d["snapshots"]) for d in docs.values()),
                   excluded=sum(len(d["excluded"]) for d in docs.values()))
    actions["confirm"] = sha(encode([base_hash, core]))[:20]
    return actions


def main():
    import fpstore as st
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("action", choices=("migrate", "verify", "list", "show"))
    parser.add_argument("--confirm")
    parser.add_argument("--account")
    args = parser.parse_args()
    root = args.folder.expanduser().resolve()
    if args.action in ("list", "show"):
        core = fl.loads((root / "ledger.json").read_text(encoding="utf-8"))
        check(KEY in core, "Migrate this ledger first")
        if args.action == "list":
            print(json.dumps({a: dict(core[KEY][a], file=str(p.relative_to(root)))
                              for a, p in files(root, core)}, indent=2))
        else:
            check(args.account in core[KEY], "Unknown account")
            p = dict(files(root, core))[args.account]
            data = p.read_bytes()
            check(sha(data) == core[KEY][args.account]["sha256"], "History checksum mismatch")
            print(data.decode())
        return
    led, bh, bv = st.read(root)
    check(led is not None, "Missing ledger")
    if args.action == "migrate":
        if KEY in led:
            print("Already migrated.")
            return
        info = preview(led, bh)
        if args.confirm is None:
            print(json.dumps(info, indent=2))
            return
        check(args.confirm == info["confirm"], "Stale migration preview")
        check(st.check(root).get("exit") == 0, "Ledger journal check failed")
        led[KEY] = {}
        res = st.publish(root, led, bh, bv, writer="other", summary="Separate loyalty histories by account")
        check(res["result"] == "committed", "Migration refused: " + str(res))
        saved = st.read(root)[0]
        check(saved == led, "Post-commit verification failed")
        print(json.dumps(dict(version=saved["version"], result=res["result"], accounts=len(saved[KEY]))))
        return
    check(KEY in led, "Migrate this ledger first")
    if args.action == "verify":
        check(split(led)[0][KEY] == led[KEY], "Manifest differs from history")
        print(json.dumps(dict(verified=len(led[KEY]), version=bv)))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, fl.LedgerError) as exc:
        raise SystemExit(str(exc)) from None
