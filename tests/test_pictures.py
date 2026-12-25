"""Logos and card pictures: what is asked for, what is refused, and the page without them. Nothing here uses the network."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "shared" / "lib"), str(ROOT / "tests")]
import fpfacts as ff  # noqa: E402
import pictures  # noqa: E402
import report_data as rd  # noqa: E402
import report_page  # noqa: E402
import test_report_page as made_up  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
LISTED = {"programs": {"one": "app:11", "two": "app:22"}, "cards": {"card": "https://creditcards.chase.com/card.png"}}


class Server:
    def __init__(self, **bodies):
        self.asked, self.bodies = [], bodies

    def __call__(self, url):
        self.asked.append(url)
        if url.startswith(pictures.LOOKUP):
            return json.dumps({"results": [{"trackId": n, "artworkUrl512": f"https://is1-ssl.mzstatic.com/{n}/512x512bb.jpg"} for n in (11, 22)]}).encode()
        name = "card" if "card.png" in url else url.split("/")[3]
        if name not in self.bodies and self.bodies:
            raise OSError("no network")
        return self.bodies.get(name, PNG)


class Pictures(unittest.TestCase):
    def test_the_whole_list_is_asked_for_whatever_the_person_has(self):
        few, all_ = Server(), Server()
        self.assertEqual(set(pictures.load(LISTED, None, {"one"}, few)), {"one"})
        pictures.load(LISTED, None, {"one", "two", "card"}, all_)
        self.assertEqual(sorted(few.asked), sorted(all_.asked))
        self.assertEqual(len(few.asked), 4)

    def test_kept_pictures_are_not_asked_for_again_until_the_address_changes(self):
        with tempfile.TemporaryDirectory() as d:
            pictures.load(LISTED, Path(d) / "pictures", {"one"}, Server())
            again = Server()
            self.assertEqual(set(pictures.load(LISTED, Path(d) / "pictures", {"one", "card"}, again)), {"one", "card"})
            self.assertEqual(again.asked, [])
            moved = {**LISTED, "cards": {"card": "https://creditcards.chase.com/new/card.png"}}
            pictures.load(moved, Path(d) / "pictures", {"card"}, again)
            self.assertEqual(again.asked, ["https://creditcards.chase.com/new/card.png"])

    def test_the_persons_own_picture_comes_first_also_outside_the_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "my-card.png").write_bytes(PNG + b"mine")
            found = pictures.load(LISTED, d, {"my-card", "one"}, Server())
            self.assertEqual(set(found), {"my-card", "one"})

    def test_no_network_or_a_wrong_answer_leaves_tiles(self):
        def down(url):
            raise OSError("no network")
        self.assertEqual(pictures.load(LISTED, None, {"one", "card"}, down), {})
        self.assertEqual(pictures.load(LISTED, None, {"card"}, Server(card=b"<svg onload=alert(1)>")), {})

    def test_only_listed_hosts_over_https(self):
        for url in ("http://itunes.apple.com/x", "https://example.com/x", "https://itunes.apple.com.example.com/x", "file:///etc/hosts"):
            self.assertFalse(pictures.allowed(url), url)
            with self.assertRaises(ValueError):
                pictures.download(url)
        listed = ff.load_catalog(None)["pictures"]
        for part in ("programs", "cards", "wordmarks"):
            for i, a in listed[part].items():
                self.assertTrue(a.startswith("app:") or pictures.allowed(a), i)

    def test_no_other_script_opens_the_network(self):
        for p in (ROOT / "shared" / "lib").glob("*.py"):
            opens = re.search(r"^\s*(?:import|from) (?:urllib\.request|http|socket|ftplib|smtplib)\b", p.read_text(encoding="utf-8"), re.M)
            self.assertEqual(bool(opens), p.name == "pictures.py", p.name)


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

    def test_a_drawing_is_accepted_only_as_a_wordmark(self):
        self.assertTrue(pictures.fits("bilt-rewards.wordmark.12345678", b"<svg/>"))
        self.assertFalse(pictures.fits("bilt-rewards.12345678", b"<svg/>"))


if __name__ == "__main__":
    unittest.main()
