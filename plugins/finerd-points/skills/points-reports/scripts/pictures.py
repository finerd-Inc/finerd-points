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
         "bilt.com", "resource.alaskaair.net", "www.google.com", "gstatic.com")
LOOKUP = "https://itunes.apple.com/lookup?country=us&entity=software&id="
LARGEST, WAIT, ALL = 600_000, 8, 25  # bytes per picture; seconds per answer; seconds for everything


def allowed(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and any(parts.hostname == h or (parts.hostname or "").endswith("." + h) for h in HOSTS)


def kind(data):
    """The picture's type from its own bytes: what a server says about it is not trusted."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "svg" if data.lstrip()[:4] == b"<svg" else None


def fits(name, data):
    """SVG only for wordmarks: the page uses those as a stencil, where a browser runs no code and loads nothing."""
    return kind(data) is not None and (kind(data) == "svg") <= (".wordmark" in name)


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
            if not job.exception() and fits(jobs[job], job.result()):
                keep(jobs[job], job.result())
    except concurrent.futures.TimeoutError:
        pass
    for job in jobs:
        job.cancel()
    pool.shutdown(wait=False)


def load(listed, folder=None, use=(), get=None):
    """{id: data address} for the ids in `use`. folder: where pictures are kept (None: not kept)."""
    folder = Path(folder) if folder else None
    every = {**(listed.get("programs") or {}), **(listed.get("cards") or {}),
             **{f"{i}.wordmark": a for i, a in (listed.get("wordmarks") or {}).items()}}
    names = {i: f"{i}.{hashlib.sha256(a.encode()).hexdigest()[:8]}" for i, a in every.items()}  # a changed address is a new picture
    address = {names[i]: a for i, a in every.items()}
    have = {}
    if folder and folder.is_dir():
        for p in folder.iterdir():
            if p.suffix in (".png", ".jpg", ".jpeg", ".webp", ".svg") and p.stat().st_size <= LARGEST:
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
        data = next((have[n] for n in (i, names.get(i)) if n in have and fits(n, have[n])), None)
        if data:
            form = kind(data).replace("svg", "svg+xml")
            out[i] = f"data:image/{form};base64,{base64.b64encode(data).decode()}"
    return out
