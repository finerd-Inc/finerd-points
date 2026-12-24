"""finerd points ledger folder (spec v2, appendix E). Python 3.9+, standard library only.

The ledger is one `ledger.json` in a dedicated folder, with these beside it:
  bin/commit   the commit script (fp_commit.sh), the only thing that replaces ledger.json
  work/        candidates and working files (redacted like the ledger)
  journal/     one entry per commit: planned → committed | abandoned
  backups/     the version each commit replaced
  locks/       released locks (renamed, never deleted: a chat may rename but not delete)
  reports/     the HTML report when the host cannot show one in the conversation

Every writer — Claude Code, Cowork, or a chat working through the person's connected computer —
stages a candidate in work/ and runs bin/commit. The connector's own overwrite of ledger.json is
never used.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

import cardstore
import fpledger as fl
import loyalty
import fpcollect  # noqa: F401  (registers the schema-2 operations)

PROTOCOL = 1
SCRIPT = Path(__file__).resolve().with_name("fp_commit.sh")
SUBDIRS = ("bin", "work", "journal", "backups", "locks", "reports")
OWN_NAMES = set(SUBDIRS) | {"transactions", "archive", "ledger.json", ".lock", ".lock-guard", ".DS_Store"}
DEFAULT_FOLDER = "~/finerd points"
# Paths that are certainly synced by a cloud client; a ledger there can get conflict copies.
CLOUD_PARTS = ("Library/CloudStorage", "Library/Mobile Documents", "Dropbox", "OneDrive", "Google Drive",
               "iCloud Drive", "Box Sync")
MAYBE_SYNCED = ("Documents", "Desktop")  # iCloud «Desktop & Documents» may sync these
OP_RE = re.compile(r"^[0-9a-f][0-9a-f-]{7,63}$")
BACKUPS_KEEP = 20


class StoreError(fl.LedgerError):
    pass


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def script_hash():
    return file_sha(SCRIPT)


def new_op_id():
    return f"{secrets.token_hex(8)}-{secrets.token_hex(4)}"


# ---------------------------------------------------------------- the folder

def check_folder(folder):
    """Resolve the folder and refuse places that are not a dedicated, unsynced ledger folder.
    Returns (path, warnings)."""
    p = Path(folder).expanduser()
    root = p.resolve()
    home = Path.home().resolve()
    if root in (Path("/"), home, home.parent) or root.parent == Path("/"):
        raise StoreError(f"{root} is not a dedicated folder. Choose a folder only for the ledger, "
                         f"such as {DEFAULT_FOLDER}.")
    s = str(root)
    for part in CLOUD_PARTS:
        if f"/{part}" in s:
            raise StoreError(f"{root} is inside a cloud-synced folder ({part}). Sync can create conflicting copies "
                             f"of the ledger; choose a folder outside it, such as {DEFAULT_FOLDER}.")
    warnings = []
    try:
        rel = root.relative_to(home)
        if rel.parts and rel.parts[0] in MAYBE_SYNCED:
            warnings.append(f"{rel.parts[0]} may be synced by iCloud on this Mac; {DEFAULT_FOLDER} is safer.")
    except ValueError:
        pass
    if root.exists():
        if not root.is_dir():
            raise StoreError(f"{root} is a file, not a folder.")
        foreign = sorted(x.name for x in root.iterdir() if x.name not in OWN_NAMES)
        if foreign:
            raise StoreError(f"{root} already holds other files ({', '.join(foreign[:5])}). Choose an empty folder "
                             f"only for the ledger.")
    return root, warnings


def install(folder):
    """Create the folder layout and install bin/commit. Choosing the folder approves this.
    Returns (path, warnings)."""
    root, warnings = check_folder(folder)
    created = not root.exists()
    root.mkdir(parents=True, exist_ok=True)
    if created:
        os.chmod(root, 0o700)
    _no_links(root)
    for d in SUBDIRS:
        (root / d).mkdir(exist_ok=True)
    install_script(root)
    return root, warnings


def install_script(root):
    """Put this skill's copy of the commit script at bin/commit (replaced, never edited in place).
    Returns True if it was (re)installed."""
    dst = Path(root) / "bin" / "commit"
    if dst.is_symlink() or (Path(root) / "bin").is_symlink():
        raise StoreError("bin/commit or bin/ is a symbolic link; refusing to install through it.")
    if dst.exists() and file_sha(dst) == script_hash():
        return False
    dst.parent.mkdir(exist_ok=True)
    tmp = dst.with_name(f".commit-{secrets.token_hex(4)}")
    tmp.write_bytes(SCRIPT.read_bytes())
    os.chmod(tmp, 0o700)
    os.replace(tmp, dst)
    return True


def _no_links(root):
    """Refuse a folder whose own parts are symbolic links: every path written or removed must stay inside it."""
    for name in ("ledger.json", "archive", "transactions") + SUBDIRS:
        if (root / name).is_symlink():
            raise StoreError(f"{name} in {root} is a symbolic link. finerd points writes only real files inside "
                             f"the ledger folder; replace the link with a real folder or file.")


def _inside(root, path):
    """True when path is inside root after resolving links (and is not itself a link)."""
    p = Path(path)
    if p.is_symlink():
        return False
    try:
        p.resolve().relative_to(root)
        return True
    except ValueError:
        return False


def _root(folder):
    root = Path(folder).expanduser().resolve()
    if not (root / "bin").is_dir():
        raise StoreError(f"{root} is not a finerd points ledger folder (no bin/). Set it up first.")
    _no_links(root)
    return root


# ---------------------------------------------------------------- read

def read(folder):
    """Return (ledger or None, base_hash, base_version). The hash is of the exact bytes parsed.
    A damaged ledger raises StoreError naming the newest good backup; writers stop there, and readers may
    use read_backup() to show it, marked as a backup (spec v2, appendix E step 3)."""
    root = _root(folder)
    p = root / "ledger.json"
    try:
        data = p.read_bytes()
    except FileNotFoundError:
        return None, "none", 0
    try:
        led = loyalty.hydrate(root, fl.loads(data.decode("utf-8")))
    except (fl.LedgerError, UnicodeDecodeError) as e:
        good = newest_good_backup(root)
        hint = (f" The newest good backup is {good[1]} (version {good[0]['version']}); finerd points can show "
                f"it read-only, and writes nothing until the person decides." if good else " No good backup was found.")
        raise StoreError(f"ledger.json cannot be read ({e}).{hint}")
    return led, hashlib.sha256(data).hexdigest(), led["version"]


def newest_good_backup(root):
    """(ledger, file name) of the newest backup that loads, or None."""
    root = Path(root)
    cands = []
    for b in (root / "backups").glob("ledger.v*.json"):
        if b.is_symlink():
            continue
        m = re.match(r"^ledger\.v(\d+)-", b.name)
        cands.append((int(m.group(1)) if m else -1, b))
    for _, b in sorted(cands, reverse=True):
        try:
            return loyalty.hydrate(root, fl.loads(b.read_text(encoding="utf-8"))), b.name
        except (fl.LedgerError, OSError, UnicodeDecodeError):
            continue
    return None


def read_backup(folder):
    """Read-only fallback when ledger.json is damaged: (ledger, backup name) or raises StoreError."""
    good = newest_good_backup(_root(folder))
    if not good:
        raise StoreError("Neither ledger.json nor any backup can be read.")
    return good


# ---------------------------------------------------------------- commit

def _write_new(path, data):
    fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def serialize(led):
    return (json.dumps(led, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def stage(folder, candidate, base_version, op_id, batch=None):
    """Write the candidate, its meta file and the batch into work/. Returns (name, hash)."""
    root = _root(folder)
    if not OP_RE.match(op_id):
        raise StoreError("Bad operation id.")
    data = serialize(candidate)
    h = hashlib.sha256(data).hexdigest()
    name = f"cand-{op_id}.json"
    w = root / "work" / name
    _write_new(w, data)
    _write_new(w.with_name(name + ".meta"),
               f"protocol={PROTOCOL}\nop_id={op_id}\nversion={base_version + 1}\nhash={h}\n".encode())
    if batch is not None:
        _write_new(w.with_name(name + ".batch.json"), (json.dumps(batch, ensure_ascii=False) + "\n").encode())
    return name, h


def parse_output(text):
    out = {"notes": [], "recovered": [], "problems": []}
    for line in text.splitlines():
        if line.startswith("RESULT="):
            head, _, reason = line.partition(" REASON=")
            for tok in head.split():
                k, _, v = tok.partition("=")
                out[k.lower()] = v
            if reason:
                out["reason"] = reason
        elif line.startswith("NOTE="):
            out["notes"].append(line[5:])
        elif line.startswith("RECOVERED="):
            out["recovered"].append(line[10:])
        elif line.startswith("PROBLEM="):
            out["problems"].append(line[8:])
        elif line.startswith("CHAIN="):
            out["chain"] = line[6:]
    return out


def run_script(folder, args, env=None, timeout=300):
    root = _root(folder)
    script = root / "bin" / "commit"
    if not script.exists() or file_sha(script) != script_hash():
        raise StoreError("bin/commit in the ledger folder is missing or differs from this version of finerd points. "
                         "Run setup again to reinstall it before writing.")
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(["/bin/sh", str(script), *args], capture_output=True, text=True, env=e, timeout=timeout)
    res = parse_output(p.stdout)
    res["exit"] = p.returncode
    if p.stderr.strip():
        res["stderr"] = p.stderr.strip()[-500:]
    return res


def check(folder):
    """Resolve planned journal entries and check the journal chain (run on every open)."""
    return run_script(folder, ["check"])


def prepare_candidate(led, base_version, op_id, writer, summary=""):
    cand = json.loads(json.dumps(led))
    cand["version"] = base_version + 1
    cand["updated_at"] = fl.iso(fl.now_utc())
    cand.setdefault("commits", []).append({
        "commit_id": op_id, "base_version": base_version, "at": cand["updated_at"],
        "writer": writer, "summary": fl.clean_text(summary, 200),
    })
    fl.validate(cand)
    return cand


def publish(folder, led, base_hash, base_version, writer="claude-code", summary="", batch=None, op_id=None,
            env=None):
    """Publish `led` (already changed in memory) as base_version + 1 through bin/commit.
    Returns the script's result: result=committed with version and hash, or refused with code and reason."""
    op_id = op_id or new_op_id()
    cand = prepare_candidate(led, base_version, op_id, writer, summary)
    disk = cand
    if loyalty.KEY in cand:
        disk = loyalty.stage(_root(folder), cand)
        cand[loyalty.KEY] = disk[loyalty.KEY]
    name, h = stage(folder, disk, base_version, op_id, batch)
    res = run_script(folder, ["commit", op_id, base_hash, str(base_version), name, h], env=env)
    res["op_id"] = op_id
    if res.get("result") == "committed":
        led.clear()
        led.update(cand)
    else:
        # a refused candidate is never published: mark it finished so cleanup removes it in 30 days
        mark_done(folder, name, name + ".meta", name + ".batch.json")
    return res


def create(folder, led, writer="claude-code"):
    """Publish a brand-new ledger as version 1 (refused if one exists)."""
    fl.validate(led)
    return publish(folder, led, "none", 0, writer, "first ledger")


def _preview_lines(text):
    # The preview's first line names the base version and its last line the batch hash; both change when
    # another writer published first, while the planned changes themselves may not.
    return [ln for ln in text.splitlines() if not ln.startswith(("Planned changes (ledger version", "Batch "))]


PREVIEW_MAX_AGE = 3600


def preview(folder, batch):
    """Render the preview the person must see and remember it in work/ for apply_and_publish.
    Returns (hash, text)."""
    root = _root(folder)
    led, _, _ = read(folder)
    if led is None:
        raise StoreError("There is no ledger in this folder yet. Set it up first.")
    h, text = fl.preview_batch(led, batch)
    rec = {"hash": h, "base_version": led["version"], "text": text, "at": fl.iso(fl.now_utc())}
    p = root / "work" / f"preview-{h}.json"
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(4)}")
    tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return h, text


def _seen_preview(root, batch, confirm_hash, led):
    p = root / "work" / f"preview-{confirm_hash}.json" if re.match(r"^[0-9a-f]{16}$", confirm_hash or "") else None
    if p is None or not p.exists():
        raise StoreError("Show the preview of this batch to the person before applying it.")
    rec = json.loads(p.read_text(encoding="utf-8"))
    age = fl.now_utc().timestamp() - fl.parse_iso(rec["at"]).timestamp()
    if age > PREVIEW_MAX_AGE:
        raise StoreError("That preview is more than an hour old. Show it to the person again.")
    expected = fl.sha({"base": rec["base_version"], "ledger": led["ledger_id"], "batch": batch})
    if expected != confirm_hash or rec["hash"] != confirm_hash:
        raise StoreError("This batch is not the one the person saw (hash mismatch). Show the preview again.")
    return rec["text"]


def apply_and_publish(folder, batch, confirm_hash, writer="claude-code", session=None, summary="", retries=3,
                      env=None):
    """Apply a previewed batch and publish it. If another writer published first, reload, preview the same batch
    on the new version and publish again only when the planned changes read exactly as the person saw them;
    otherwise return needs_preview with the new preview for the person."""
    root = _root(folder)
    led, bh, bv = read(folder)
    if led is None:
        raise StoreError("There is no ledger in this folder yet. Set it up first.")
    seen = _preview_lines(_seen_preview(root, batch, confirm_hash, led))
    res = None
    for _ in range(retries):
        h, text = fl.preview_batch(led, batch)
        if _preview_lines(text) != seen:
            return {"result": "needs_preview", "preview": text, "hash": h,
                    "reason": "The ledger changed in another conversation and this batch now reads differently."}
        results = fl.apply_batch(led, batch, h, session)
        res = publish(folder, led, bh, bv, writer, summary, batch=batch, env=env)
        res["results"] = results
        if res.get("result") == "committed" or res.get("code") != "10":
            return res
        led, bh, bv = read(folder)
    return res


# ---------------------------------------------------------------- household redaction of older copies

REMOVED = "(removed at a household member's request)"


def _load_json(path):
    if Path(path).is_symlink():
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _rewrite_json(path, fn):
    if Path(path).is_symlink():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    new = fn(data)
    if new is None:
        return False
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def scrub_person(folder, person_id, led_now):
    """Remove a household member's data from every older copy in the folder: backups, candidates, working
    reads, batches and saved previews. Claude Code or Cowork run it (a chat cannot rewrite these files);
    `open --cleanup` runs it for every redaction not yet applied to the files. Returns the files changed."""
    root = _root(folder)
    gone_accounts = set()
    changed = []
    # Per-person archives are kept separate so an approved privacy withdrawal
    # can also remove their private exports without touching other people.
    import shutil
    removed = person_id and not any(person["id"] == person_id for person in led_now["people"])
    if removed:
        for bucket in ("transactions", "archive"):
            p = root / bucket / cardstore.owner_dir(person_id)
            if (root / bucket).is_symlink() or p.is_symlink():
                raise StoreError("Refusing to scrub through a symbolic link")
            if p.is_dir():
                shutil.rmtree(p)
                changed.append(str(p.relative_to(root)))

    def is_ledger(x):
        return isinstance(x, dict) and "people" in x and "_meta" in x

    for path in sorted((root / "backups").glob("*.json")) + sorted(
            p for p in (root / "work").glob("*.json") if is_ledger(_load_json(p))):
        def scrub_ledger(led):
            if not isinstance(led, dict) or "people" not in led:
                return None
            gone_accounts.update(f"{s_['id']}/{a['id']}" for s_ in led.get("sources", []) for a in s_["accounts"]
                                 if a.get("person") == person_id)
            try:
                led = loyalty.hydrate(root, led)
            except fl.LedgerError:  # an old copy whose history files are damaged or gone must lose this person too
                fl.apply_redaction(led, person_id)
                left = {a["id"] for a in led["accounts"]}
                led[loyalty.KEY] = {k: v for k, v in led[loyalty.KEY].items() if k in left}
                return led
            fl.apply_redaction(led, person_id)
            return loyalty.stage(root, led) if loyalty.KEY in led else led
        _rewrite_json(path, scrub_ledger)
    if removed:
        folder = root / "transactions" / "loyalty"
        old = folder / fl.path_part(person_id)
        if folder.is_symlink() or old.is_symlink():
            raise StoreError("Refusing to remove a linked loyalty folder")
        if old.is_dir():
            shutil.rmtree(old)
            changed.append(str(old.relative_to(root)))
    gone_accounts.update(f"{s_['id']}/{a['id']}" for s_ in led_now.get("sources", []) for a in s_["accounts"]
                         if a.get("person") == person_id)

    refs = fl._removed_refs(led_now)
    refs["person"].add(person_id)
    refs["source_account"].update(gone_accounts)

    def mentions(op):
        return fl.names_removed(op, refs)

    work_files = sorted(p for p in (root / "work").glob("*.json") if not p.is_symlink())
    for path in sorted((root / "journal").glob("*.batch.json")) + work_files:
        data = _load_json(path)
        if data is None or is_ledger(data):
            continue
        if isinstance(data, list) and all(isinstance(x, dict) and "op" in x for x in data):       # a batch
            fn = lambda b: [op for op in b if not mentions(op)]  # noqa: E731
        elif isinstance(data, dict) and "text" in data and "hash" in data:                          # a preview
            fn = lambda p: {**p, "text": REMOVED}  # noqa: E731
        elif isinstance(data, (dict, list)):                                                           # reads
            def fn(r):
                reads = r if isinstance(r, list) else [r]
                keep = [x for x in reads if isinstance(x, dict) and not mentions(x)
                        and not mentions(x.get("source_op") or {})]
                return keep if isinstance(r, list) else (keep[0] if keep else {"removed": REMOVED})
        else:
            continue
        if _rewrite_json(path, fn):
            changed.append(str(path.relative_to(root)))
    return changed


def scrub_pending_redactions(folder, writer="claude-code"):
    """Apply every redaction not yet applied to the folder's older copies, then record that it was."""
    led, bh, bv = read(folder)
    if led is None:
        return []
    todo = [r for r in led["_meta"].get("redactions", []) if r.get("person") and not r.get("files_scrubbed")]
    if not todo:
        return []
    changed = []
    for r in todo:
        changed += scrub_person(folder, r["person"], led)
        r["files_scrubbed"] = True
    res = publish(folder, led, bh, bv, writer, "older copies scrubbed after a household member's removal")
    if res.get("result") != "committed":
        raise StoreError(f"The older copies were scrubbed but the ledger could not record it: {res.get('reason')}")
    return changed


# ---------------------------------------------------------------- export

def export_archive(folder, out_path):
    """One portable archive: the ledger, the list of its backups and the journal entries (spec v2, appendix D).
    Working files and locks are left out. Returns the archive path."""
    import zipfile
    root = _root(folder)
    led, bh, bv = read(folder)
    if led is None:
        raise StoreError("There is no ledger in this folder yet.")
    out = Path(out_path).expanduser().resolve()
    if out == root or root in out.parents and out.parent.name not in ("reports",):
        raise StoreError("Write the archive outside the ledger folder, or into its reports/ folder.")
    if out.exists():
        raise StoreError(f"{out} already exists; choose a new name (nothing is overwritten).")
    backups = [{"file": b.name, "sha256": file_sha(b), "bytes": b.stat().st_size}
               for b in sorted((root / "backups").glob("ledger.v*.json"))]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        raw = (root / "ledger.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != bh:
            raise StoreError("Ledger changed during export. Retry.")
        z.writestr("finerd-points/ledger.json", raw)
        for aid, path in loyalty.files(root, led):
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != led[loyalty.KEY][aid]["sha256"]:
                raise StoreError("History changed during export")
            z.writestr("finerd-points/" + path.relative_to(root).as_posix(), content)
        z.writestr("finerd-points/backups.json", json.dumps(backups, indent=1) + "\n")
        for j in sorted((root / "journal").glob("*.json")):
            if not j.name.endswith(".batch.json"):
                z.writestr(f"finerd-points/journal/{j.name}", j.read_bytes())
        z.writestr("finerd-points/README.txt",
                   f"finerd points ledger {led['ledger_id']}, version {bv}, sha256 {bh}.\n"
                   f"Restore: create an empty folder, run `ledger.py setup --folder <it> --import-file ledger.json`.\n")
    return str(out)


# ---------------------------------------------------------------- housekeeping (Claude Code / Cowork only)

def mark_done(folder, *names):
    """Rename working files (reads, batches) that were committed or discarded to done-<name>, so cleanup may
    remove them 30 days later. Renaming is allowed in a chat; deleting is not."""
    root = _root(folder)
    out = []
    for n in names:
        p = (root / "work" / Path(n).name)
        if p.exists() and _inside(root, p) and not p.name.startswith("done-"):
            dst = p.with_name("done-" + p.name)
            os.replace(p, dst)
            out.append(dst.name)
    return out


def cleanup(folder, now=None, keep_days=30):
    """Remove, 30 days after they were finished: candidates of committed operations, working files
    marked done, saved previews; released locks; backups beyond the last 20 plus one per month. Nothing else in
    work/ is touched — an unfinished read or batch stays until it is committed or discarded. Nothing is followed
    through a symbolic link. A chat cannot delete files, so this runs when Claude Code or Cowork opens the
    ledger. Returns the removed paths (relative)."""
    root = _root(folder)
    now = (now or fl.now_utc()).timestamp()
    limit = keep_days * 86400
    removed = []

    def rm(p):
        if _inside(root, p) and p.is_file():
            p.unlink()
            removed.append(str(p.relative_to(root)))

    finished = {}
    for j in (root / "journal").glob("*.json"):
        if j.name.endswith(".batch.json") or not _inside(root, j):
            continue
        try:
            entry = json.loads(j.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if entry.get("state") == "committed":  # an abandoned attempt stays until it is re-applied or discarded
            finished[Path(entry.get("candidate", "")).name] = j.stat().st_mtime
    for p in list((root / "work").iterdir()):
        if p.is_symlink() or not p.is_file():
            continue
        base = re.sub(r"(\.meta|\.batch\.json)$", "", p.name)
        if base in finished:
            if now - finished[base] > limit:
                rm(p)
        elif p.name.startswith("done-"):
            if now - p.stat().st_ctime > limit:  # ctime: when it was renamed to done-
                rm(p)
        elif p.name.startswith("preview-"):
            if now - p.stat().st_mtime > limit:
                rm(p)
    for p in list((root / "locks").iterdir()):
        if p.is_symlink() or not p.is_dir() or not _inside(root, p):
            continue
        for f in p.iterdir():
            if f.is_file() and not f.is_symlink():
                f.unlink()
        try:
            p.rmdir()
            removed.append(f"locks/{p.name}")
        except OSError:
            pass
    backups = sorted((b for b in (root / "backups").glob("ledger.v*.json") if not b.is_symlink()),
                     key=lambda x: x.stat().st_mtime, reverse=True)
    months = set()
    for i, b in enumerate(backups):
        month = fl.iso(fl._dt.datetime.fromtimestamp(b.stat().st_mtime, fl._dt.timezone.utc))[:7]
        if i < BACKUPS_KEEP or month not in months:
            months.add(month)
            continue
        rm(b)
    return removed
