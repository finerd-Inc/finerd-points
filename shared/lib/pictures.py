"""Program logos and card pictures for the report page, read from files. Nothing here opens the network.

assets/pictures/ holds one file per program or card in the catalog; facts/pictures.json says where each came from.
The person's own `<ledger folder>/pictures/<program or card id>.png` (or .jpg, .webp) is used first. Where there is
no picture the page draws a tile."""
import base64
from pathlib import Path

SHIPPED = Path(__file__).resolve().parent.parent / "assets" / "pictures"
LARGEST = 600_000  # bytes per picture


def kind(data):
    """The picture's type from its own bytes, not from the file's name."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _address(path, svg=False):
    if not path.is_file() or path.stat().st_size > LARGEST:
        return None
    data = path.read_bytes()
    form = "svg+xml" if svg else kind(data)
    return f"data:image/{form};base64,{base64.b64encode(data).decode()}" if form else None


def load(part, ids, own=None, shipped=SHIPPED):
    """{id: data address} for the ids that have a picture. part: programs | cards | wordmarks; own: the person's folder.
    Wordmarks are drawings (SVG) that the page uses as a stencil; they come only with the plugin."""
    out = {}
    for i in ids:
        if part == "wordmarks":
            found = _address(shipped / part / f"{i}.svg", svg=True)
        else:
            mine = [Path(own) / f"{i}{end}" for end in (".png", ".jpg", ".jpeg", ".webp")] if own else []
            found = next(filter(None, map(_address, [*mine, shipped / part / f"{i}.png"])), None)
        if found:
            out[i] = found
    return out
