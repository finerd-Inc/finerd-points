"""Offline per-card transaction archive. No network, bank sessions or ledger mutations."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import fpcollect as fc
import fpledger as fl
import normalize as nz

DAY = timedelta(days=1)
LIMIT = 20 * 1024 * 1024
KINDS = {"csv": "exports", "statement": "statements", "guide": "benefits", "activity": "activity"}


class ArchiveError(fl.LedgerError, ValueError):
    """Shown to the person as it is, like every other refusal."""


def require(ok, message):
    if not ok:
        raise ArchiveError(message)


def slug(s):
    require(isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}", s), "Unsafe identifier")
    return s


def owner_dir(person):
    """transactions/loyalty/ belongs to the account histories, so a person with that id gets another folder."""
    return "_loyalty" if person == "loyalty" else fl.path_part(person)


def path(root, *parts):
    p = Path(root)
    for name in parts:
        require(name not in ("", ".", "..") and Path(name).name == name, "Unsafe archive path")
        p = p / name
        require(not p.is_symlink(), "Archive paths cannot contain links")
    return p


def span(start, end):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    require(a <= b and a.isoformat() == start and b.isoformat() == end, "Invalid ISO date range")
    return a, b


def union(ranges):
    out = []
    for a, b in sorted(span(*r) for r in ranges):
        if out and (a - out[-1][1]).days <= 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[a.isoformat(), b.isoformat()] for a, b in out]


def missing(ranges, start, end):
    cursor, stop = span(start, end)
    gaps = []
    for left, right in union(ranges):
        a, b = span(left, right)
        if a > stop:
            break
        if a > cursor:
            gaps.append([cursor.isoformat(), (a - DAY).isoformat()])
        if b >= stop:
            return gaps
        cursor = max(cursor, b + DAY)
    if cursor <= stop:
        gaps.append([cursor.isoformat(), end])
    return gaps


def location(root, card):
    return path(root, "transactions", owner_dir(card["person"]), fl.path_part(card["id"]) + ".json")


def read(root, card):
    p = location(root, card)
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ArchiveError(f"The card archive {p.name} is damaged: {e}") from e
        require(isinstance(d, dict) and d.get("contract") == nz.CONTRACT and d.get("card") == card["id"] and
                d.get("owner") == card["person"], "Wrong card archive")
        return d
    return dict(contract=nz.CONTRACT, owner=card["person"], card=card["id"],
                source={"app": "cardstore"}, documents=[], transactions=[], accounts=[], review=[])


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def money(raw):
    s = str(raw).strip().replace("$", "").replace(",", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    n = Decimal(s)
    require(n.is_finite() and abs(n) < 10**12 and n == n.quantize(Decimal("0.01")), "Invalid amount")
    return n


def parse_date(s, fmt):
    return datetime.strptime(s.strip(), fmt).date().isoformat()


HOLDER = re.compile(r"(?i)name on card|card ?(member|holder)|authori[sz]ed user|^card$|^card (number|no\.?|last)|last (4|four)")


def check_holders(rows, headers, spec):
    """A file that names several cards or cardholders says who paid. Their trips are not this person's, so the file is
    not read until the column is mapped and the person's own name or card endings are given."""
    mapped, own = spec.get("columns", {}).get("cardholder"), spec.get("own")
    names = lambda h: sorted({row[h].strip() for row in rows if (row.get(h) or "").strip()})
    if mapped:
        others = spec.get("others") or []
        require(isinstance(own, list) and own and isinstance(others, list) and not set(own) & set(others),
                f"Give in `own` which values of «{mapped}» are the person's own")
        left = [n for n in names(mapped) if n not in own and n not in others]
        require(not left, f"«{mapped}» also names {', '.join(left)}: list each in `own` or in `others`")
        return
    several = [h for h in headers if HOLDER.search(h.strip()) and len(names(h)) > 1]
    require(not several, f"The file names more than one card or cardholder in {', '.join(f'«{h}»' for h in several)}: map `cardholder` "
                         "to the column with the name (else the card ending) and sort its values into `own` (the person's) and `others`")


def csv_rows(raw, spec):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    headers = reader.fieldnames or []
    require(len(set(headers)) == len(headers), "Duplicate CSV header")
    # Positive normalized values are money back, negative values are charges.
    cols = spec["columns"]
    split = {"credit", "debit"} <= cols.keys()
    require(("amount" in cols) != split, "Choose one signed amount or separate credit/debit columns")
    require({"date", "description"} <= cols.keys() and set(cols.values()) <= set(headers),
            "Check the CSV column mapping")
    require(split or spec["negative_is"] in ("credit", "debit"), "Verify the sign of a known purchase")
    lines = [(reader.line_num, row) for row in reader]
    require(all(None not in row and None not in row.values() for _, row in lines), "Malformed CSV row")
    check_holders([row for _, row in lines], headers, spec)
    for line, row in lines:
        r = {k: row[v].strip() for k, v in cols.items()}
        for name in ("date", "posted_date"):
            if r.get(name):
                r[name] = parse_date(r[name], spec.get("date_format", "%Y-%m-%d"))
        if split:
            debit, credit = money(r["debit"] or 0), money(r["credit"] or 0)
            require(bool(debit) != bool(credit), "Expected one nonzero debit or credit")
            r["amount"] = abs(credit) - abs(debit)
        else:
            r["amount"] = money(r["amount"]) * (1 if spec["negative_is"] == "debit" else -1)
        if "status" in r:
            r["status"] = r["status"].lower()
        if r.get("cardholder"):
            r["paid_by"] = "owner" if r["cardholder"] in spec["own"] else "other"
        yield line, r


def pdf_rows(raw, spec):
    """Conservative layout: full date, description, signed amount. Other layouts need reviewed rows."""
    from pypdf import PdfReader
    require(spec["negative_is"] in ("credit", "debit"), "Missing sign convention")
    pdf = PdfReader(io.BytesIO(raw))
    pattern = re.compile(r"^\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d\d-\d\d)\s+(.+?)\s+(-?\$?[\d,]+\.\d\d)\s*$")
    for page, data in enumerate(pdf.pages, 1):
        for line, text in enumerate((data.extract_text() or "").splitlines(), 1):
            m = pattern.fullmatch(text)
            if m:
                day, desc, value = m.groups()
                yield f"{page}:{line}", dict(date=parse_date(day, "%m/%d/%Y" if "/" in day else "%Y-%m-%d"),
                                             description=desc, amount=money(value) *
                                             (1 if spec["negative_is"] == "debit" else -1))


def normalize(r, cid, currency, ref):
    amt = money(r["amount"])
    direction = "debit" if amt < 0 else "credit"
    desc = fl.clean_text(r["description"])
    require(desc and str(r.get("currency", currency)) == currency, "Missing description or mixed currencies")
    status = r.get("status", "posted")
    require(status in ("pending", "posted"), "Unrecognized transaction status")
    up = desc.upper()
    if nz.MARKER_RE.search(desc):
        kind = "noncash"
    elif amt < 0:
        kind = "fee" if nz.FEE_RE.search(desc) else "purchase"
    elif nz.PAYMENT_RE.search(desc):
        kind = "payment"
    elif "CREDIT" in up and not re.search(r"\b(REFUND|RETURN)", up):
        kind = "credit"
    else:
        kind = "refund"
    posted = r.get("posted_date") or None
    if posted:
        span(posted, posted)
    # whose card paid, never the other person's name
    who = {"paid_by": r["paid_by"]} if r.get("paid_by") in ("owner", "other") else {}
    return dict(who, id=digest((cid + ref).encode())[:24], account_id="card:" + cid, date=r["date"],
                posted_date=posted, description=desc, merchant=fl.clean_text(r.get("merchant")) or None,
                currency=currency, direction=direction, amount=float(abs(amt)), kind=kind, category=None,
                pending=status == "pending", reversal_of=None, reversal_hint=bool(nz.REVERSAL_RE.search(desc)),
                bank_id=digest(str(r["site_id"]).encode()) if r.get("site_id") else None, evidence=[ref])


def pair(rows, candidates):
    """Match each new row to an earlier transaction, as many as possible, closest dates first. A fare charged every
    day fits both its own day and a neighbour's, so taking the first fit would leave one over and add it twice."""
    owner, chosen = {}, {}
    def distance(i, x):
        t = rows[i]
        return (x["date"] != t["date"]) + (x["posted_date"] != t["posted_date"])
    options = [sorted(c, key=lambda x: distance(i, x)) for i, c in enumerate(candidates)]
    for level in range(3):
        for i, c in enumerate(options):
            for x in c:
                if i not in chosen and x["id"] not in owner and distance(i, x) == level:
                    owner[x["id"]], chosen[i] = i, x
    for start in range(len(rows)):  # move earlier choices along when that makes room for one more row
        if start in chosen or not options[start]:
            continue
        came, queue, free = {}, [start], None
        while queue and free is None:
            i = queue.pop(0)
            for x in options[i]:
                if x["id"] not in came:
                    came[x["id"]] = (i, x)
                    if x["id"] not in owner:
                        free = x["id"]
                        break
                    queue.append(owner[x["id"]])
        while free is not None:
            i, x = came[free]
            free = chosen[i]["id"] if i in chosen else None
            owner[x["id"]], chosen[i] = i, x
    return chosen


def reconcile(d, rows, doc):
    """Match against earlier imports only. Identical charges within one file retain multiplicity."""
    by_day, by_id = defaultdict(list), defaultdict(list)
    for old in d["transactions"]:
        for day in {old["date"], old["posted_date"]} - {None}:
            by_day[day, old["currency"], old["direction"], old["amount"]].append(old)
        if old.get("bank_id"):
            by_id[old["bank_id"]].append(old)
    near = []
    for t in rows:
        key = (t["currency"], t["direction"], t["amount"])
        candidates = {}
        for ds in sorted({t["date"], t["posted_date"]} - {None}):
            for x in by_day[(ds,) + key]:
                if not (x.get("bank_id") and t["bank_id"] and x["bank_id"] != t["bank_id"]):
                    candidates[x["id"]] = x
        near.append(candidates)
    known = {x["id"] for t in rows for x in by_id.get(t["bank_id"], [])}
    exact = pair(rows, [[] if by_id.get(t["bank_id"]) else
                        [x for x in near[i].values() if fc.norm_desc(x["description"]) == fc.norm_desc(t["description"])
                         and x["pending"] == t["pending"] and x["id"] not in known] for i, t in enumerate(rows)])
    taken = {x["id"] for x in exact.values()}
    for i, t in enumerate(rows):
        day = date.fromisoformat(t["date"])
        key = (t["currency"], t["direction"], t["amount"])
        candidates = near[i]
        direct = by_id.get(t["bank_id"], [])
        pending = []
        if not t["pending"]:
            for delta in range(8):
                for x in by_day[((day - delta * DAY).isoformat(),) + key]:
                    if x["pending"] and x["id"] not in taken and fc.norm_desc(x["description"]) == fc.norm_desc(t["description"]):
                        pending.append(x)
        match = None
        if direct:
            x = direct[0]
            if (len(direct) == 1 and x["id"] not in taken and
                    (x["currency"], x["direction"], x["amount"]) == key and
                    (x["pending"] or x["id"] in candidates)):
                match = x
        elif i in exact:
            match = exact[i]
        elif len(pending) == 1 and not candidates:
            match = pending[0]
        if match:
            taken.add(match["id"])
            if match["pending"] and not t["pending"]:
                match.update(t, id=match["id"], evidence=match["evidence"], bank_id=t["bank_id"] or match["bank_id"])
            if t["evidence"][0] not in match["evidence"]:
                match["evidence"].extend(t["evidence"])
            match["bank_id"] = match["bank_id"] or t["bank_id"]
            match["posted_date"] = match["posted_date"] or t["posted_date"]
        else:
            possible = direct or pending or [x for x in candidates.values() if x["id"] not in taken]
            if possible:
                d["review"].append({"row": t, "possible": [x["id"] for x in possible]})
            else:
                d["transactions"].append(t)
    # A complete replacement export must not silently erase a previously posted charge.
    if doc["complete"] and doc["kind"] in ("activity", "csv", "statement"):
        disputed = {oid for item in d["review"] for oid in item.get("possible", [])}
        for t in d["transactions"]:
            day = t["posted_date"] or t["date"]
            if (not t["pending"] and doc["from"] <= day <= doc["to"] and
                    t["id"] not in taken and t["id"] not in disputed and
                    not t["evidence"][0].startswith(doc["id"] + ":")):
                d["review"].append({"missing": t["id"], "document": doc["id"]})


def summarize(d):
    ranges = union([(x["from"], x["to"]) for x in d["documents"] if x["complete"]])
    d["ranges"] = ranges
    ok = bool(ranges) and not d["review"]
    d["accounts"] = [dict(account_id="card:" + d["card"], name=d["card"], scope="all" if ok else "filtered",
                          coverage={"from": ranges[0][0] if ranges else None, "to": ranges[-1][1] if ranges else None},
                          intervals=ranges if ok else [], complete=ok and len(ranges) == 1,
                          coverage_note="Unresolved transaction differences" if d["review"] else
                          "Incomplete transaction coverage" if not ok or len(ranges) > 1 else None)]


def fill_merchants(d, raw, spec, doc):
    """The same file read again with its merchant or cardholder column mapped: only what was missing until now is added."""
    if not {"merchant", "cardholder"} & set(spec.get("columns", {})):
        return False
    require(spec["row_count"] == doc["count"], "Different row count on reimport")
    by_line = {f"{doc['id']}:{line}": normalize(r, d["card"], doc["currency"], f"{doc['id']}:{line}") for line, r in csv_rows(raw, spec)}
    changed = False
    for t in d["transactions"]:
        new = next((by_line[e] for e in t["evidence"] if e in by_line), None)
        if not new or (new["date"], new["amount"]) != (t["date"], t["amount"]):
            continue
        for k in ("merchant", "paid_by"):
            if new.get(k) and not t.get(k):
                t[k], changed = new[k], True
    return changed


def prepare(d, raw, spec):
    kind = spec["kind"]
    require(kind in KINDS and 0 < len(raw) <= LIMIT, "Unsupported or oversized file")
    start, end = spec["from"], spec["to"]
    span(start, end)
    currency = spec.get("currency", "USD")
    require(re.fullmatch("[A-Z]{3}", currency), "Currency must be an ISO code")
    sha = digest(raw)
    identity = digest(f"{sha}:{kind}:{start}:{end}".encode())
    existing = next((x for x in d["documents"] if x["id"] == identity), None)
    require(all(x["issuer"] == slug(spec["issuer"]) for x in d["documents"]), "Issuer mismatch")
    if existing and existing["parsed"] and (existing["complete"] or not spec.get("complete")):
        return existing, kind == "csv" and fill_merchants(d, raw, spec, existing)
    suffix = {"statement": "pdf", "guide": "pdf", "csv": "csv", "activity": "json"}[kind]
    if kind == "activity":
        payload = json.loads(raw)
        require(payload["account"] == d["card"] and payload["unit"] == currency, "Activity card/currency mismatch")
    if suffix == "pdf":
        require(raw.startswith(b"%PDF-"), "Expected PDF")
    dates = end if suffix == "pdf" else start + "_" + end
    doc = dict(id=identity, sha256=sha, kind=kind, issuer=slug(spec["issuer"]), currency=currency,
               file=dates + "_" + sha[:16] + "." + suffix, complete=False, parsed=False,
               imported_at=fl.now_utc().isoformat(), **{"from": start, "to": end})
    if existing:
        require(not existing["parsed"] or not spec.get("archive_only"), "Already parsed")
        d["documents"].remove(existing)
    d["documents"].append(doc)
    if kind == "guide" or spec.get("archive_only"):
        doc["parsed"] = kind == "guide"
        summarize(d)
        return doc, True
    if kind == "csv":
        data = csv_rows(raw, spec)
    elif kind == "activity":
        data = enumerate(payload["rows"], 1)
    elif "rows" in spec:
        data = enumerate(spec["rows"], 1)
    else:
        data = pdf_rows(raw, spec)
    rows = []
    for line, r in data:
        t = normalize(r, d["card"], currency, f"{identity}:{line}")
        day = t["posted_date"] or t["date"]
        span(t["date"], t["date"])
        require(start <= day <= end, "Transaction outside supplied interval")
        rows.append(t)
    require(len(rows) == spec["row_count"], "Row count mismatch; check file or mapping")
    if kind == "statement" and "rows" not in spec:
        require(rows and spec.get("checked_layout") is True, "Check PDF layout and row count or supply reviewed rows")
    if kind == "statement" and any(t["pending"] for t in rows):
        raise ValueError("A closed statement must contain posted transactions only")
    if kind == "statement" or "opening" in spec:
        net = sum((money(t["amount"]) * (1 if t["direction"] == "debit" else -1)
                   for t in rows if not t["pending"]), Decimal(0))
        require(money(spec["opening"]) + net == money(spec["closing"]), "Statement does not reconcile")
        doc.update(opening=str(spec["opening"]), closing=str(spec["closing"]))
    if kind == "activity" and spec.get("complete"):
        require(payload.get("state") == "complete" and payload.get("covered") == [start, end]
                and not payload.get("incomplete_days"), "Partial activity cannot prove coverage")
    if existing and existing["parsed"]:
        require(len(rows) == existing["count"], "Different row count on reimport")
    doc.update(parsed=True, complete=spec.get("complete") is True, count=len(rows))
    reconcile(d, rows, doc)
    summarize(d)
    return doc, True


def original(root, d, doc):
    return path(root, "archive", owner_dir(d["owner"]), slug(doc["issuer"]), fl.path_part(d["card"]),
                KINDS[doc["kind"]], doc["file"])


def save_original(dest, raw):
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if dest.exists():
        require(dest.read_bytes() == raw, "Archive checksum mismatch")
        return
    fd, tmp = tempfile.mkstemp(dir=dest.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(tmp, dest)
    finally:
        os.unlink(tmp)


def import_file(root, card, src, spec, confirm=None):
    """Preview is read-only. A changed input, card or previous JSON invalidates the preview."""
    p = location(root, card)
    src = Path(src)
    require(src.is_file() and not src.is_symlink() and src.stat().st_size <= LIMIT, "Expected local file <=20 MiB")
    raw = src.read_bytes()
    d = read(root, card)
    before = len(d["transactions"])
    state = digest(json.dumps([d, spec, digest(raw)], sort_keys=True).encode())
    doc, changed = prepare(d, raw, spec)
    dest = original(root, d, doc)
    if confirm:
        require(confirm == state, "Stale preview")
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with fl._Lock(p):
            latest = read(root, card)
            require(digest(json.dumps([latest, spec, digest(raw)], sort_keys=True).encode()) == state,
                    "Concurrent update; preview again")
            save_original(dest, raw)
            if changed:
                fl._atomic_write(p, d)
    return dict(card=d["card"], file=str(dest.relative_to(root)), new_rows=len(d["transactions"]) - before,
                review=len(d["review"]), coverage=d["ranges"], parsed=doc["parsed"],
                preview=state, saved=bool(confirm))


def damaged(root, d):
    docs = d["documents"]
    bad = []
    for doc in docs:
        p = original(root, d, doc)
        if not p.is_file() or digest(p.read_bytes()) != doc["sha256"]:
            bad.append(doc["id"])
    return bad


def plan(root, d, start, end, statements=()):
    first, last = span(start, end)
    docs = d["documents"]
    bad = damaged(root, d)
    gaps = missing(d.get("ranges", []), start, end)
    csv_gaps = missing([(x["from"], x["to"]) for x in docs if x["kind"] == "csv"
                        and x["complete"] and x["id"] not in bad], start, end)
    overlap = [[max(first, last - 59 * DAY).isoformat(), end]]
    windows = union(gaps + overlap)
    have = {x["to"] for x in docs if x["kind"] == "statement" and x["id"] not in bad}
    return dict(card=d["card"], missing_activity=gaps, refresh_activity=windows, refresh_csv=union(csv_gaps + overlap),
                missing_statements=sorted(set(statements) - have), damaged_or_missing=bad,
                parse_locally=[x["file"] for x in docs if not x["parsed"] and x["id"] not in bad],
                review=len(d["review"]), transactions=len(d["transactions"]))


def allowed(ledger):
    owners = {p["id"] for p in ledger["people"] if p.get("consent", {}).get("given")}
    return {c["id"]: c for c in ledger["cards"] if c.get("person") in owners}


def local_inputs(ledger, ledger_path, explicit):
    """Link only the in-memory view. Explicit input for the same card wins."""
    root = Path(ledger_path).parent
    paths = list(explicit or [])
    supplied, ranges, reviews = {}, {}, {}
    for p in paths:
        doc = json.loads(Path(p).read_text(encoding="utf-8"))
        for account in doc["accounts"]:
            aid = account["account_id"]
            if doc.get("card") and doc.get("owner"):
                owner = allowed(ledger).get(doc["card"], {}).get("person")
                require(owner == doc["owner"] and aid == "card:" + doc["card"], "Wrong card archive")
            supplied[aid] = account
            ranges[aid], reviews[aid] = doc.get("ranges", []), len(doc.get("review", []))
    for card in allowed(ledger).values():
        aid = "card:" + card["id"]
        if aid in supplied:
            card["finance_link"] = dict(app="cardstore", account_id=aid, account_name=card["nickname"],
                                        intervals=supplied[aid].get("intervals", []), ranges=ranges.get(aid, []),
                                        review=reviews.get(aid, 0), replaces=card.get("finance_link"))
            continue
        if not (root / "transactions").is_dir():
            continue
        p = location(root, card)
        if not p.exists():
            continue
        d = read(root, card)
        if (card.get("finance_link") or {}).get("account_id") in supplied:
            continue
        if not d["transactions"] and not d.get("ranges"):
            continue
        paths.append(p)
        reads = [(x["to"], x["imported_at"][:10]) for x in d["documents"] if x["complete"]]
        card["finance_link"] = dict(app="cardstore", account_id=aid, account_name=card["nickname"],
                                    intervals=d["accounts"][0]["intervals"], review=len(d["review"]),
                                    ranges=d.get("ranges", []), replaces=card.get("finance_link"),
                                    read_at=max(reads)[1] if reads else None)
    return paths


def resolve(root, card, index, choice, confirm):
    """Keep earlier evidence when an uncertain match is confirmed or rejected."""
    p = location(root, card)
    d = read(root, card)
    require(0 <= index < len(d["review"]), "Select a review item by index")
    token = digest(json.dumps([d, index, choice], sort_keys=True).encode())
    item = d["review"].pop(index)
    old = {t["id"]: t for t in d["transactions"]}
    if "missing" in item:
        require(choice == "keep", "Only keep can acknowledge a missing posted charge")
    elif choice == "different":
        d["transactions"].append(item["row"])
    else:
        require(choice in item["possible"], "Select a candidate ID or different")
        original_row, later = old[choice], item["row"]
        if original_row["pending"] and not later["pending"]:
            original_row.update(later, id=choice, evidence=original_row["evidence"])
        original_row["evidence"].extend(later["evidence"])
    d.setdefault("decisions", []).append(dict(item=item, choice=choice))
    summarize(d)
    if confirm:
        require(token == confirm, "Stale decision")
        with fl._Lock(p):
            latest = read(root, card)
            require(token == digest(json.dumps([latest, index, choice], sort_keys=True).encode()), "Concurrent update")
            fl._atomic_write(p, d)
    return dict(preview=token, item=item, choice=choice, saved=bool(confirm))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--card")
    sub = parser.add_subparsers(dest="action", required=True)
    ingest = sub.add_parser("import")
    ingest.add_argument("file", type=Path)
    ingest.add_argument("--spec", required=True, type=Path)
    ingest.add_argument("--confirm")
    check = sub.add_parser("plan")
    check.add_argument("--from", dest="start", required=True)
    check.add_argument("--to", required=True)
    check.add_argument("--statements", nargs="*", default=[], help="Available statement closing dates")
    sub.add_parser("coverage")
    sub.add_parser("verify")
    sub.add_parser("review")
    decision = sub.add_parser("resolve")
    decision.add_argument("index", type=int)
    decision.add_argument("choice")
    decision.add_argument("--confirm")
    search = sub.add_parser("search")
    search.add_argument("query")
    a = parser.parse_args()
    root = a.folder.expanduser().resolve()
    cards = allowed(fl.load(root / "ledger.json"))
    if a.card:
        require(a.card in cards, "Unknown or unauthorized card")
        cards = {a.card: cards[a.card]}
    if a.action == "import":
        require(a.card, "Select a card")
        print(json.dumps(import_file(root, cards[a.card], a.file,
                                     json.loads(a.spec.read_text(encoding="utf-8")), a.confirm), indent=2))
        return
    if a.action == "resolve":
        require(a.card, "Select a card")
        print(json.dumps(resolve(root, cards[a.card], a.index, a.choice, a.confirm), indent=2))
        return
    results = []
    for cid, card in cards.items():
        d = read(root, card)
        if a.action == "plan":
            results.append(plan(root, d, a.start, a.to, a.statements))
        elif a.action == "verify":
            results.append({"card": cid, "damaged_or_missing": damaged(root, d)})
        elif a.action == "review":
            old = {t["id"]: t for t in d["transactions"]}
            for i, item in enumerate(d["review"]):
                ids = item.get("possible", [item.get("missing")])
                results.append(dict(card=cid, index=i, item=item, candidates=[old[j] for j in ids]))
        elif a.action == "coverage":
            results.append(dict(card=cid, intervals=d.get("ranges", []), review=len(d["review"]),
                                documents=len(d["documents"]), transactions=len(d["transactions"])))
        else:
            needle = fc.norm_desc(a.query).replace(" ", "")
            require(needle, "Enter a merchant or description")
            for t in d["transactions"]:
                hay = fc.norm_desc(t["description"] + " " + (t["merchant"] or "")).replace(" ", "")
                if needle in hay:
                    results.append(dict(card=cid, **t))
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, ArithmeticError, OSError, ImportError, fl.LedgerError, csv.Error) as e:
        raise SystemExit(f"Archive operation failed: {e}") from None
