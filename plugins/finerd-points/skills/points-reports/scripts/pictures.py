#!/usr/bin/env python3
"""Program logos and card pictures for the report page.

The only script that opens the network. The pictures are other companies' trademarks, so the plugin ships their
addresses (facts/pictures.json) and never the pictures. The first report fetches them from Apple's App Store and the
card issuers, and keeps them in `<ledger folder>/pictures/`; later reports read them from there.

It asks for the whole list, whatever the person holds, so nobody learns which programs or cards are theirs. A picture
that cannot be fetched is left out and the page draws a tile with initials instead; the report never fails over one.
The person's own `<program or card id>.png` (or .jpg, .webp) in that folder is used first.
"""
import base64
import concurrent.futures
import hashlib
import json
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path

HOSTS = ("itunes.apple.com", "mzstatic.com", "aexp-static.com", "creditcards.chase.com", "www.bankofamerica.com",
         "img.bilt.com", "www.google.com", "gstatic.com")
LOOKUP = "https://itunes.apple.com/lookup?country=us&entity=software&id="
LARGEST, WAIT, ALL = 600_000, 8, 25  # bytes per picture; seconds per answer; seconds for everything


def allowed(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and any(parts.hostname == h or (parts.hostname or "").endswith("." + h) for h in HOSTS)


def kind(data):
    """The picture's type from its own bytes: what a server says about it is not trusted. No SVG: it can hold code."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    return "webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


class _SameHosts(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if allowed(newurl) else None


def _opener():
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():  # Python from python.org on a Mac has no certificates
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _SameHosts())


def download(url, opener=None):
    if not allowed(url):
        raise ValueError(f"not a picture host: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "finerd-points"})
    with (opener or _opener()).open(req, timeout=WAIT) as r:
        data = r.read(LARGEST + 1)
    if len(data) > LARGEST:
        raise ValueError(f"too large: {url}")
    return data


def _fetch(wanted, get, keep):
    """wanted: {name: address}. Calls keep(name, bytes) for every picture that arrived in time."""
    end = time.monotonic() + ALL
    apps = sorted({a[4:] for a in wanted.values() if a.startswith("app:")})
    icons = {}
    if apps:
        try:
            for app in json.loads(get(LOOKUP + ",".join(apps)))["results"]:
                icons[str(app["trackId"])] = app["artworkUrl512"].replace("512x512bb.jpg", "120x120bb.png")
        except Exception:  # no network, or an answer in another form: tiles
            pass
    links = {n: icons.get(a[4:]) if a.startswith("app:") else a for n, a in wanted.items()}
    pool = concurrent.futures.ThreadPoolExecutor(8)
    jobs = {pool.submit(get, u): n for n, u in links.items() if u}
    try:
        for job in concurrent.futures.as_completed(jobs, timeout=max(1, end - time.monotonic())):
            if not job.exception() and kind(job.result()):
                keep(jobs[job], job.result())
    except concurrent.futures.TimeoutError:
        pass
    for job in jobs:
        job.cancel()
    pool.shutdown(wait=False)


def load(listed, folder=None, use=(), get=None):
    """{id: data address} for the ids in `use`. folder: where pictures are kept (None: not kept)."""
    folder = Path(folder) if folder else None
    names = {i: f"{i}.{hashlib.sha256(a.encode()).hexdigest()[:8]}" for part in ("programs", "cards")
             for i, a in (listed.get(part) or {}).items()}  # a changed address is a new picture
    address = {names[i]: a for part in ("programs", "cards") for i, a in (listed.get(part) or {}).items()}
    have = {}
    if folder and folder.is_dir():
        for p in folder.iterdir():
            if p.suffix in (".png", ".jpg", ".jpeg", ".webp") and p.stat().st_size <= LARGEST:
                have[p.stem] = p.read_bytes()
    missing = {n: a for n, a in address.items() if n not in have}

    def keep(name, data):
        have[name] = data
        if folder:
            try:
                folder.mkdir(exist_ok=True)
                (folder / f"{name}.{kind(data)}").write_bytes(data)
            except OSError:
                pass
    if missing:
        if get is None:
            opener = _opener()
            get = lambda url: download(url, opener)  # noqa: E731
        _fetch(missing, get, keep)
    out = {}
    for i in use:
        data = next((have[n] for n in (i, names.get(i)) if n in have and kind(have[n])), None)
        if data:
            out[i] = f"data:image/{kind(data)};base64,{base64.b64encode(data).decode()}"
    return out
