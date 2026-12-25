"""Logos and card pictures: where they come from, what is refused, and the page without them."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "shared" / "lib"), str(ROOT / "tests"), str(ROOT / "tools")]
import build  # noqa: E402
import pictures  # noqa: E402
import report_data as rd  # noqa: E402
import report_page  # noqa: E402
import test_report_page as made_up  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class Pictures(unittest.TestCase):
    def test_pictures_come_from_the_plugins_own_files(self):
        found = pictures.load("programs", ["world-of-hyatt", "nobody-knows-it"])
        self.assertEqual(set(found), {"world-of-hyatt"})
        self.assertTrue(found["world-of-hyatt"].startswith("data:image/png;base64,"))
        self.assertTrue(pictures.load("wordmarks", ["bilt-rewards"])["bilt-rewards"].startswith("data:image/svg+xml;base64,"))

    def test_the_persons_own_picture_comes_first_and_a_wrong_file_is_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "my-card.png").write_bytes(PNG)
            (Path(d) / "world-of-hyatt.png").write_bytes(b"<svg onload=alert(1)></svg>")
            shipped = pictures.load("programs", ["world-of-hyatt"])
            self.assertEqual(set(pictures.load("cards", ["my-card"], d)), {"my-card"})
            self.assertEqual(pictures.load("programs", ["world-of-hyatt"], d), shipped)

    def test_only_reviewed_pictures_can_ship(self):
        self.assertEqual(build.check_pictures(), [])
        hashes, folder = build.picture_hashes(), ROOT / "shared" / "assets" / "pictures"
        data = (folder / "programs" / "world-of-hyatt.png").read_bytes()
        self.assertTrue(build.picture_ok("programs/world-of-hyatt.png", data, hashes))
        self.assertFalse(build.picture_ok("programs/world-of-hyatt.png", data + b"x", hashes))
        self.assertFalse(build.picture_ok("programs/other.png", data, hashes))
        for bad in (b"<svg><script>1</script></svg>", b"<svg onload='x'></svg>", b"<svg><image href='https://example.com/x'/></svg>", b"<svg fill='url(https://example.com)'></svg>"):
            self.assertFalse(build.svg_ok(bad), bad)

    def test_no_script_opens_the_network(self):
        for p in (ROOT / "shared" / "lib").glob("*.py"):
            self.assertNotRegex(p.read_text(encoding="utf-8"), re.compile(r"^\s*(?:import|from) (?:urllib\.request|http|socket|ftplib|smtplib)\b", re.M), p.name)


class OnThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = rd.build(made_up.household(), made_up.CATALOG, made_up.TODAY)

    def test_logos_and_card_pictures_replace_tiles_where_they_are_known(self):
        src = "data:image/png;base64,AAAA"
        page = report_page.render(self.data, (), {"programs": {"world-of-hyatt": src}, "cards": {"gold": src}})
        self.assertIn("img-src data:", page)
        self.assertEqual(page.count(f"background-image:url({src})"), 2)  # each picture once, however often it is shown
        self.assertIn('class=\\"cardFace logo pic', page)
        self.assertIn('class="tile logo pic', page)
        plain = report_page.render(self.data)
        self.assertNotRegex(plain, r"logo pic|background-image:url")
        self.assertIn('class="cardFace" style="background:linear-gradient', plain.replace('\\"', '"'))
        self.assertIn(">Amex Gold</span></button>", plain.replace('\\"', '"').replace("\\u003c", "<"))  # no picture: the name says which card

    def test_a_secured_tier_looks_like_its_metal_or_its_program(self):
        led = made_up.household()
        made_up.put(led, [{"op": "observe", "subject": "account:hyatt", "field": f, "value": v, "source": {"kind": "person"}, "as_of": "2026-11-15",
                           "confidence": "confirmed"} for f, v in (("status_tier", "Globalist"), ("qualifying_nights_2026", 61))])
        data, src = rd.build(led, made_up.CATALOG, made_up.TODAY), "data:image/png;base64,AAAA"
        self.assertTrue(data["status"]["wins"])
        tiles = lambda tier, **pics: re.search(r'<button type="button" class="win.*?</button>', report_page.Page(  # noqa: E731
            {**data, "status": {**data["status"], "wins": [{**data["status"]["wins"][0], "tier": tier}]}}, pics).status())[0]
        own = tiles("Globalist", programs={"world-of-hyatt": src})
        self.assertIn('style="background:#0072ce"', own)
        self.assertNotIn("<span>World of Hyatt</span>", own)  # its logo already says it
        self.assertIn('aria-label="World of Hyatt Globalist"', own)
        self.assertIn("<span>World of Hyatt</span>", tiles("Globalist"))
        self.assertIn('class="win gold"', tiles("Gold Elite"))
        self.assertIn('class="medal"', tiles("Gold", wordmarks={"world-of-hyatt": src}))

    def test_logos_of_thin_parts_do_not_overlap(self):
        page = report_page.Page(self.data)
        ids = [i for i, p in self.data["programs"].items() if p["rates"]]
        page.d = {**self.data, "balances": {**self.data["balances"], "rows": [
            {"program": ids[0], "amount": 100000 if n == 0 else 3000, "as_of": "2026-11-15"} for n in range(6)]}}
        at = [(float(x), float(y)) for x, y in re.findall(r'ringLogo out[^>]*left:([\d.]+)%;top:([\d.]+)%', page.wallet(0))]
        self.assertEqual(len(at), 5)
        for (x, y), (x2, y2) in zip(at, at[1:]):
            self.assertGreater(((x - x2) ** 2 + (y - y2) ** 2) ** .5, 8)  # percent of the ring's box; a logo is about 7


if __name__ == "__main__":
    unittest.main()
