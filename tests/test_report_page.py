"""The report page: its numbers, where they come from, and that they show without scripts. All data is made up."""
import datetime as dt
import html
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shared" / "lib"))
import fpcollect as fc  # noqa: E402
import fpfacts as ff  # noqa: E402
import fpledger as fl  # noqa: E402
import points_flow as pf  # noqa: E402
import report  # noqa: E402
import report_data as rd  # noqa: E402
import report_page  # noqa: E402
import status_goals as sg  # noqa: E402

TODAY = dt.date(2026, 11, 16)
CATALOG = ff.load_catalog(None)


def put(led, ops):
    fl.apply_batch(led, ops, fl.preview_batch(led, ops)[0])


def history(led, source, account, rows, person="me"):
    put(led, [{"op": "add_source", "id": source, "kind": "program", "name": source, "unit": "points",
               "accounts": [{"id": account, "label": account, "person": person, "unit": "points", "inventory": account}]}])
    rd_ = {"source": source, "account": account, "section": "activity", "read_id": f"r-{source}",
           "requested": ["2025-01-01", "2026-11-16"], "covered": ["2025-01-01", "2026-11-16"], "state": "complete",
           "terminal": "end of the list", "continuity": "running balance chains", "read_at": "2026-11-16T12:00:00Z",
           "unit": "points", "rows": [dict(zip(("date", "amount", "description", "type", "status"), (*r, "posted"))) for r in rows]}
    ops, _ = fc.plan_read(led, rd_)
    put(led, ops)


def household():
    led = fl.new_ledger("Robin Example", storage="folder")
    put(led, [
        {"op": "add_person", "id": "p2", "name": "Sam Example", "consent": {"given": True, "on": "2026-01-01"}},
        {"op": "add_inventory", "id": "hyatt", "kind": "program", "label": "World of Hyatt", "person": "me"},
        {"op": "add_account", "id": "hyatt", "person": "me", "program": "world-of-hyatt", "nickname": "World of Hyatt", "unit": "points"},
        {"op": "add_inventory", "id": "hilton2", "kind": "program", "label": "Hilton Honors", "person": "p2"},
        {"op": "add_account", "id": "hilton2", "person": "p2", "program": "hilton-honors", "nickname": "Hilton Sam", "unit": "points"},
        {"op": "add_card", "id": "gold", "person": "me", "nickname": "Amex Gold", "catalog_ref": "amex-gold", "held_from": "2025-01-01"},
        {"op": "add_card", "id": "hy", "person": "me", "nickname": "Chase · World of Hyatt Visa Signature",
         "catalog_ref": "chase-world-of-hyatt", "held_from": "2024-01-01"},
        {"op": "add_card", "id": "shop", "person": "me", "nickname": "Shop Visa", "segment": "business", "rewards": "points"},
        {"op": "add_card", "id": "flat", "person": "me", "nickname": "Flat Cash", "rewards": "cashback"},
        {"op": "observe", "subject": "account:hyatt", "field": "balance", "value": 40000, "unit": "points",
         "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
        {"op": "observe", "subject": "benefit:gold/resy-credit/2025-H1", "field": "used_amount", "value": 50, "unit": "USD",
         "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
        {"op": "observe", "subject": "benefit:gold/lounge-visits/2026", "field": "actual_visits", "value": 2,
         "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
        {"op": "observe", "subject": "benefit:gold/lounge-visits/2026", "field": "confirmed_guest_visits", "value": 1,
         "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
        {"op": "add_cost", "id": "fee-hy", "date": "2026-02-01", "kind": "annual_fee", "amount": 95, "currency": "USD", "card": "hy"},
        {"op": "add_cost", "id": "fee-gold", "date": "2026-03-01", "kind": "annual_fee", "amount": 325, "currency": "USD", "card": "gold"},
        {"op": "add_redemption", "id": "t1", "person": "me", "program": "world-of-hyatt", "booked_on": "2026-05-10", "points": 30000,
         "fees": 20, "fallback": 520, "normalized": 720, "status": "booked", "description": "Lake </script> Hotel · Suite", "kind": "hotel",
         "nights": 2, "ends_on": "2026-06-03", "price_source": "looked_up"},
        {"op": "add_redemption", "id": "t2", "person": "me", "program": "world-of-hyatt", "booked_on": "2026-06-10", "points": 0, "fees": 0,
         "certificates": 1, "fallback": 180, "normalized": 200, "status": "booked", "description": "Harbour Inn", "ends_on": "2027-01-03"},
        {"op": "add_redemption", "id": "t3", "person": "me", "program": "world-of-hyatt", "booked_on": "2026-07-10", "points": 9000,
         "fees": 0, "fallback": 333, "normalized": 400, "status": "cancelled", "description": "Never went"},
        {"op": "add_redemption", "id": "t4", "person": "me", "program": "world-of-hyatt", "booked_on": "2026-08-10", "points": 5000,
         "fees": 10, "fallback": 100, "normalized": 100, "currency": "EUR", "fx_rate": 1.1, "fx_source": "ECB", "status": "booked", "description": "No rate yet"},
        {"op": "set_setting", "key": "foregone_cashback_rate", "value": .02}])
    del led["redemptions"][-1]["fx_rate"]  # possible in a ledger from before the rate was required
    return led


def transactions(led, rows):
    accounts = {}
    for c in led["cards"]:
        c["finance_link"] = {"app": "csv", "account_id": f"x-{c['id']}"}
        accounts[f"x-{c['id']}"] = {"id": f"x-{c['id']}", "name": c["nickname"], "currency": "USD", "scope": "all",
                                    "coverage": {"from": "2026-01-01", "to": "2026-11-16", "complete": True}}
    txns = [{"id": f"t{i}", "account_id": f"x-{card}", "date": day, "amount": amount, "currency": "USD", "direction": way, "kind": kind,
             "description": text, "pending": False} for i, (card, day, amount, way, kind, text) in enumerate(rows)]
    return accounts, txns


SPEND = [("gold", "2026-04-01", 1000.0, "debit", "purchase", "Grocer"), ("gold", "2026-04-09", 100.0, "credit", "refund", "Grocer"),
         ("shop", "2026-06-17", 3.88, "debit", "purchase", "PURCHASE INTEREST CHARGE"), ("shop", "2026-05-01", 2000.0, "debit", "purchase", "Paper supplier"), ("flat", "2026-05-02", 9000.0, "debit", "purchase", "Sofa")]


def page_data(rows=SPEND, change=None):
    led = household()
    if change:
        change(led)
    accounts, txns = transactions(led, rows)
    return rd.build(led, CATALOG, TODAY, accounts, txns)


def visible(page):
    """What a preview shows: the page without its scripts and without what is hidden."""
    page = re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


class Results(unittest.TestCase):

    def test_each_line(self):
        r = rd.results(page_data(), 2026)
        self.assertEqual(r["trips"], 500)                    # cancelled out; no rate for the euro trip; the card's free night is a benefit
        self.assertEqual(r["unknown"], 1)
        self.assertEqual(r["credits"], 45 + 180)             # three lounge admissions at 15 and the free night that came with the annual fee
        self.assertEqual(r["card_used"], 45 + 180)           # the card table shows both
        self.assertEqual(r["fees"], 420)
        self.assertAlmostEqual(r["opportunity"], (900 + 2000) * .02)  # refund netted, cash-back card left out
        self.assertAlmostEqual(rd.results(page_data(), 2026, business=False)["opportunity"], 18)
        self.assertAlmostEqual(r["profit"], 680 + 45 - 420 - 58)

    def test_last_years_credit_told_today_counts_last_year(self):
        d = page_data([("gold", "2025-04-01", 10.0, "debit", "purchase", "Kiosk")] + SPEND)
        resy = {r["year"]: r["used"] for r in d["records"] if r["name"].startswith("Resy")}
        self.assertEqual(resy, {2025: 50, 2026: 0})

    def test_a_credit_counts_at_what_it_is_worth_to_the_person(self):
        def half(led):
            put(led, [{"op": "observe", "subject": "benefit:gold/resy-credit/2026-H1", "field": "used_amount", "value": 50, "unit": "USD",
                       "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
                      {"op": "set_setting", "key": "credit_values", "value": {"gold/resy-credit": .5}}])
        self.assertEqual(rd.results(page_data(change=half), 2026)["credits"], 45 + 180 + 25)

    def test_what_is_unknown_is_named(self):
        text = " ".join(m["text"] for m in page_data()["missing"])
        self.assertIn("No rate yet", text)
        self.assertNotIn("Never went", text)

    def test_the_text_report_says_the_same(self):
        led = household()
        md = report.to_markdown(report.build(led, TODAY))
        self.assertIn("| Cash avoided on trips (fallback − fees) | $500 |", md)
        self.assertIn("no card transactions on record", md)


class Page(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = page_data()
        cls.page = report_page.render(cls.data, ["Not read yet: Example Bank."])
        cls.seen = visible(cls.page)

    def test_the_numbers_show_where_scripts_are_blocked(self):
        r = rd.results(self.data, 2026)
        for key in ("income", "trips", "credits", "expenses", "fees", "opportunity", "profit"):
            self.assertIn(report_page.cash(r[key]), self.seen, key)
        for words in ("Net profit", "Lake", "Harbour Inn", "Still ahead", "World of Hyatt", "menus and pop-ups can’t run here",
                      "Not read yet: Example Bank."):
            self.assertIn(words, self.seen)
        self.assertNotRegex(self.seen, r"\b(None|NaN|undefined|nan)\b")

    def test_no_person_is_named(self):
        for word in ("Robin", "Sam Example", "finerd points"):
            self.assertNotIn(word, self.page)

    def test_text_from_a_site_cannot_become_markup(self):
        self.assertEqual(self.page.count("<script"), 2)
        self.assertEqual(self.page.count("</script>"), 2)
        self.assertIn("&lt;/script&gt;", self.page)

    def test_nothing_is_loaded_from_outside(self):
        self.assertIn("default-src 'none'", self.page)
        self.assertNotRegex(self.page, r"""(?:src|href)=["']?(?:https?:)?//|url\((?!"?data:image/)|@import""")

    def test_every_menu_choice_has_its_piece(self):
        d = json.loads(re.search(r'id="data">(.*?)</script>', self.page, re.S)[1])
        periods, views = d["years"] + ([0] if len(d["years"]) > 1 else []), range(len(self.data["valuations"]))
        for p in periods:
            for key in [f"year/{p}", f"redemptions/{p}"] + [f"{k}/{p}/{v}" for k in ("wallet", "inflow", "overlap") for v in views]:
                self.assertIn(d["book"][key], range(len(d["pieces"])))

    def test_a_menu_choice_changes_the_values(self):
        page = report_page.Page(self.data)
        self.assertNotEqual(page.wallet(0), page.wallet(1))
        rate = self.data["programs"]["world-of-hyatt"]["rates"][1]
        self.assertIn(report_page.cash(40000 * rate / 100), page.wallet(1))

    def test_old_browsers_can_read_it(self):
        for name in ("report.js", "report.css"):
            text = (ROOT / "shared" / "assets" / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"color-mix|:has\(|hasOwn|replaceAll|groupBy|structuredClone|\?\.|\?\?|=>", name)

    def test_a_fixed_column_covers_the_margin_beside_it(self):
        """The coupon book scrolls to the edge of its panel, and its first column stops at the inner margin: without
        a cover the cards that scrolled away showed again to the left of the column."""
        css = (ROOT / "shared" / "assets" / "report.css").read_text(encoding="utf-8")
        fixed = [r for r in re.findall(r"[^{}]*{[^{}]*}", css) if "position:sticky;left:0" in r]
        self.assertEqual(len(fixed), 1)  # a new table with a fixed column needs the same look
        self.assertIn("padding:0 var(--pad)", css.split(".mxScroll{")[1].split("}")[0])
        self.assertIn("box-shadow:calc(-1*var(--pad) - 1px) 0 var(--solid)", fixed[0])

    def with_a_partner(self):
        def change(led):
            put(led, [
                {"op": "add_card", "id": "sams", "person": "p2", "nickname": "Sam's Aspire", "catalog_ref": "amex-hilton-aspire", "held_from": "2025-01-01"},
                {"op": "add_card", "id": "sams-gold", "person": "p2", "nickname": "Sam's Gold", "catalog_ref": "amex-gold", "held_from": "2025-01-01"},
                {"op": "add_cost", "id": "fee-sams", "date": "2026-04-01", "kind": "annual_fee", "amount": 550, "currency": "USD", "card": "sams"},
                {"op": "add_cost", "id": "fee-sams-gold", "date": "2026-04-01", "kind": "annual_fee", "amount": 10, "currency": "USD", "card": "sams-gold"},
                {"op": "add_cost", "id": "pts-sam", "date": "2026-04-02", "kind": "points_purchase", "amount": 70, "currency": "USD", "program": "hilton-honors", "person": "p2"},
                {"op": "add_redemption", "id": "sam1", "person": "p2", "program": "hilton-honors", "booked_on": "2026-05-10", "points": 90000, "certificates": 1, "nights": 3, "fees": 0,
                 "fallback": 600, "normalized": 600, "status": "booked", "description": "Bay Resort", "kind": "hotel", "ends_on": "2026-06-03", "price_source": "looked_up"}])
        return page_data(change=change)

    def test_what_belongs_to_another_player_has_the_same_mark_everywhere(self):
        """Only the card without a picture said whose it was; the partner's other cards looked like one's own."""
        page = report_page.Page(self.with_a_partner(), {"cards": {"sams": "data:image/png;base64,AAAA"}})
        mark = '<abbr class="who" title="Player 2">P2</abbr>'
        book = page.cards(2026, 0)
        heads = re.findall(r'<th scope="col"([^>]*)>(.*?)</th>', book)[1:]
        self.assertEqual([("theirs" in c, mark in h) for c, h in heads], [(False, False)] * 2 + [(True, True)] * 2)  # their cards stand together, with a picture or without
        self.assertEqual(["first" in c for c, _ in heads], [False, False, True, False])
        self.assertIn(f"Bay Resort {mark}", page.trips(2026))
        self.assertIn(mark, page.results(2026))
        self.assertEqual(report_page.whose("Hilton Honors · Player 2"), f"Hilton Honors {mark}")
        self.assertEqual(report_page.whose("<b> · Player 12"), '&lt;b&gt; <abbr class="who" title="Player 12">P12</abbr>')
        self.assertNotIn('class="who"', report_page.Page(page_data()).cards(2026, 0))
        self.assertIn("/matrixCell|theirs|first/g", (ROOT / "shared" / "assets" / "report.js").read_text(encoding="utf-8"))  # the mark is no state of a cell

    def test_a_partners_free_night_is_found_in_their_own_stay(self):
        night = {r["card"]: r for r in self.with_a_partner()["records"] if r.get("award") and r["year"] == 2026}
        self.assertEqual((night["sams"]["taken"], night["sams"]["used"], night["sams"]["nights"]), (True, 200, 3))  # one of three nights of a stay paid mostly with points
        self.assertEqual((night["hy"]["taken"], night["hy"]["used"], night["hy"]["nights"]), (True, 180, 1))  # a stay paid with the night alone comes first

    def test_a_cards_free_night_offsets_its_fee_and_is_no_cash_avoided(self):
        d = self.with_a_partner()
        trips, page = {t["name"].split(" · ")[0]: t for t in d["trips"]}, report_page.Page(d)
        self.assertEqual(round(trips["Bay Resort"]["byCard"], 4), .3333)
        self.assertEqual(sorted(t["byCard"] for t in d["trips"] if t["byCard"] not in (0, trips["Bay Resort"]["byCard"])), [1])
        shown, r = page.trips(2026), page.result(2026)
        self.assertEqual(shown.count(" · card benefit</td>"), 2)
        self.assertEqual(shown.count(" byCard"), 1)
        self.assertIn('<span data-out="cash">$400</span>', shown)  # 600 less the night that Sam's card gave
        self.assertIn('<span data-out="card">$200</span>', shown)
        self.assertEqual((r["trips"], r["credits"]), (rd.results(d, 2026)["trips"], rd.results(d, 2026)["credits"]))
        self.assertEqual(round(r["trips"] + r["credits"]), 500 + 180 + 600 + 45)  # moved, neither lost nor counted twice
        self.assertIn(f'id="avoided">${r["trips"]:,.0f}<', shown)

    def test_a_closed_card_offers_nothing_and_keeps_what_was_used(self):
        """A card closed on an unknown day still showed $424 of credits to use and asked for nothing about its missing fee."""
        def shut(led):
            put(led, [{"op": "observe", "subject": "benefit:gold/resy-credit/2026-H1", "field": "used_amount", "value": 50, "unit": "USD",
                       "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"},
                      {"op": "observe", "subject": "card:gold", "field": "closed", "value": True, "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"}])
        before, d = page_data(), page_data(change=shut)
        gold = [r for r in d["records"] if r["card"] == "gold" and r["year"] == 2026 and not r.get("estimate")]
        self.assertGreater(sum(r["open"] for r in before["records"] if r["card"] == "gold"), 0)
        self.assertEqual((sum(r["open"] for r in gold), sum(r["used"] for r in gold)), (0, 50))
        self.assertFalse([r for r in gold if r.get("also")])
        self.assertNotIn("gold", d["renewals"])
        self.assertIn("<small>Closed</small>", report_page.Page(d).cards(2026, 0))
        self.assertNotIn("<small>Closed</small>", report_page.Page(before).cards(2026, 0))

    def test_the_last_day_a_closed_card_was_open_is_read_from_what_it_did(self):
        led = household()
        put(led, [{"op": "observe", "subject": "card:gold", "field": "closed", "value": True, "source": {"kind": "person"}, "as_of": "2026-11-15", "confidence": "confirmed"}])
        day = lambda led, txns=(): next(c for c in fl.with_closed(led, txns)["cards"] if c["id"] == "gold").get("closed_on")  # noqa: E731
        self.assertEqual(day(led), "2026-03-01")  # its last yearly fee; the credit of 2025 is older
        led["cards"][0]["finance_link"] = {"app": "csv", "account_id": "x"}
        self.assertEqual(day(led, [{"account_id": "x", "date": "2026-07-04"}]), "2026-07-04")
        self.assertNotIn("closed_on", next(c for c in led["cards"] if c["id"] == "gold"))  # only for reading
        for key, first in (("2026-07", "2026-07-01"), ("2026-Q3", "2026-07-01"), ("2026-H2", "2026-07-01"), ("2026", "2026-01-01"), ("CY2026-05-11", "2026-05-11"), ("trip", None)):
            self.assertEqual(fl._period_start(key), first)

    def test_a_fee_that_did_not_come_is_looked_up_before_it_is_asked(self):
        led = household()
        put(led, [{"op": "add_cost", "id": "fee-old", "date": "2025-09-20", "kind": "annual_fee", "amount": 90, "currency": "USD", "card": "shop"}])
        accounts, txns = transactions(led, SPEND + [("shop", "2026-11-10", 5.0, "debit", "purchase", "Paper")])
        asked = lambda t: [m for m in rd.build(led, CATALOG, TODAY, accounts, t)["missing"] if m["kind"] == "closed"]  # noqa: E731
        self.assertEqual([(m["id"], m["find"]) for m in asked(txns)], [("closed:shop:2026", "closed")])
        self.assertEqual(asked(txns[:-1]), [])  # nothing read past that day: the card is read first

    def test_an_empty_ledger_makes_a_page(self):
        led = fl.new_ledger("Robin Example", storage="folder")
        self.assertIn("Financial results", visible(report_page.render(rd.build(led, CATALOG, TODAY))))


class Flow(unittest.TestCase):

    def test_sources_and_transfers(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-02-01", 60000, "Bonus points after spend, new cardmember offer", "bonus"),
                                             ("2026-03-01", 5000, "Transfer from bank partner", "transfer_in"),
                                             ("2026-04-01", 1200, "Stay at Harbour Inn", "activity")])
        rows = pf.flow(led, TODAY)["rows"]
        self.assertEqual(sum(r[3] for r in rows), 61200)     # a transfer is not income
        self.assertIn(1200, [r[3] for r in rows if r[1] == "stays"])

    def programs(self, *ids):
        led = household()
        put(led, [op for i, program in ids for op in ({"op": "add_inventory", "id": i, "kind": "program", "label": i, "person": "me"},
                                                      {"op": "add_account", "id": i, "person": "me", "program": program, "nickname": i, "unit": "points"})])
        return led

    def test_a_transfer_bonus_is_found_when_the_bank_writes_the_airline(self):
        """The bank writes the airline («AIR FRANCE»), the program writes the bank or nothing at all."""
        led = self.programs(("mr", "amex-membership-rewards"), ("fb", "flying-blue"), ("ba", "british-airways-club"), ("hh", "hilton-honors"), ("bilt", "bilt-rewards"), ("all", "accor"))
        history(led, "amex-site", "mr", [("2026-02-10", -20000, "AIR FRANCE (card ending 9999)", None), ("2026-02-10", -20000, "AIR FRANCE (card ending 9999)", None),
                                         ("2026-03-11", -640, "AIR FRANCE TICKETS (card ending 9999)", None), ("2026-04-12", -10000, "HILTON HOTELS (card ending 9999)", None)])
        history(led, "fb-site", "fb", [("2026-02-10", 24000, "MEMBERSHIP REWARDS PROMO", None), ("2026-02-10", 24000, "MEMBERSHIP REWARDS PROMO", None)])
        history(led, "hh-site", "hh", [("2026-04-12", 25000, "MEMBERSHIP REX", None)])
        history(led, "bilt-site", "bilt", [("2026-03-20", -8000, "British Airways Avios · Transferred Bilt Points", None), ("2026-01-05", -3000, "Accor Live Limitless · Transferred Bilt Points", None),
                                           ("2026-07-05", -6000, "Accor Live Limitless · Transferred Bilt Points", None), ("2026-08-08", -4000, "World of Hyatt · Transferred Bilt Points", None)])
        history(led, "ba-site", "ba", [("2026-03-20", 6000, "Collection · Bilt Rewards", None), ("2026-03-20", 8000, "Collection", None)])
        history(led, "all-site", "all", [("2026-01-05", 2000, "Earn Bilt Rewards", None), ("2026-07-05", 10000, "Earn Bilt Rewards", None)])
        history(led, "hyatt-site", "hyatt", [("2026-08-08", 4000, "Reward Bonus", None)])
        rows = pf.flow(led, TODAY)["rows"]
        self.assertEqual({r[2]: r[3] for r in rows if r[1] == "transfer_bonus"}, {"fb": 8000, "ba": 6000, "hh": 5000, "all": 6000})
        self.assertEqual([r for r in rows if r[2] in ("fb", "ba", "hh", "all", "hyatt") and r[1] != "transfer_bonus"], [])  # what was only moved is no income

    def test_the_points_of_a_co_branded_card_are_told_by_its_spending(self):
        """A hotel writes «Reward Bonus» for every card: only the spending of a card proves whose points they are."""
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-03-14", 1501, "Reward Bonus", None), ("2026-04-14", 30000, "Reward Bonus", None), ("2026-04-14", 1900, "Reward Bonus", None), ("2026-05-14", 420, "Reward Bonus", None),
                                             ("2026-04-28", 650, "Reward Bonus", None)])
        spend = [("hy", "2026-02-25", 1500.5, "debit", "purchase", "Paper"), ("hy", "2026-03-28", 2000.0, "debit", "purchase", "Desk"), ("hy", "2026-04-02", 100.0, "credit", "refund", "Desk")]
        accounts, txns = transactions(led, spend)
        earns = {"hy": "world-of-hyatt", "gold": "amex-membership-rewards"}
        got = lambda seg: {r[1]: r[3] for r in pf.flow(led, TODAY, segments={"hy": seg}, txns=txns, earns=earns)["rows"]}  # noqa: E731
        self.assertEqual(got("business"), {"business_spend": 1501 + 1900 + 420, "business_signup_bonus": 30000, "partners": 650})  # the same day of the month belongs to the card, another day does not
        self.assertEqual(got("personal")["personal_spend"], 1501 + 1900 + 420)
        self.assertEqual({r[1] for r in pf.flow(led, TODAY)["rows"]}, {"partners"})  # nothing proves it: the row keeps its own words

    def test_a_banks_card_ending_is_told_by_the_shops(self):
        led = self.programs(("mr", "amex-membership-rewards"))
        put(led, [{"op": "add_card", "id": "biz", "person": "me", "nickname": "Biz", "segment": "business"}])
        history(led, "amex-site", "mr", [(f"2026-03-0{d}", 100 * d, f"{shop} (card ending 8888)", None) for d, shop in ((1, "Paper Mill"), (2, "Print House"), (3, "Sample Hosting"))]
                + [("2026-03-05", 40, "BUSINESS LUNCH CAFE (card ending 7777)", None), ("2026-03-06", 50, "GROCER (card ending 7777)", None), ("2026-03-07", 60, "BAKERY (card ending 7777)", None)])
        spend = [("biz", "2026-03-01", 100, "debit", "purchase", "PAPER MILL"), ("biz", "2026-03-02", 200, "debit", "purchase", "PRINT HOUSE LTD"), ("biz", "2026-03-04", 300, "debit", "purchase", "SAMPLE HOSTING"),
                 ("gold", "2026-03-05", 40, "debit", "purchase", "BUSINESS LUNCH"), ("gold", "2026-03-06", 50, "debit", "purchase", "GROCER"), ("gold", "2026-03-07", 60, "debit", "purchase", "BAKERY")]
        _, txns = transactions(led, spend)
        rows = pf.flow(led, TODAY, segments={"biz": "business", "gold": "personal"}, txns=txns, earns={"biz": "amex-membership-rewards", "gold": "amex-membership-rewards"})["rows"]
        self.assertEqual({r[1]: r[3] for r in rows}, {"business_spend": 600, "personal_spend": 150})  # a shop with «business» in its name is no business card

    def test_money_in_a_wallet_is_a_source_of_its_own(self):
        led = self.programs(("cash", "bilt-cash"))
        history(led, "wallet", "cash", [("2026-01-09", 70, "Card Bilt Cash Welcome Bonus", None), ("2026-01-09", 40, "Card Annual Bilt Cash", None),
                                        ("2026-03-01", 11.5, "Shop · Earn Bilt Cash", None), ("2026-03-02", -1.5, "Shop · Bilt Cash Reversal", None), ("2026-04-01", 50, "Earn $50 Bilt Cash", None),
                                        ("2026-05-02", -25, "Bilt Cash Redemption: Point Accelerator", None), ("2026-06-03", -30, "Bilt Cash Redemption: Hotels", None),
                                        ("2026-06-04", 30, "Refund Hotels Bilt Cash Redemption", None), ("2026-07-06", -90, "Bilt Cash Redemption: Hotels", None)])
        self.assertEqual({r[1]: r[3] for r in pf.flow(led, TODAY)["rows"]}, {"signup_bonus": 70, "annual_grant": 40, "personal_spend": 10, "milestones": 50})
        self.assertIn(90, [t["points"] for t in pf.missing_trips(led, TODAY)])
        put(led, [{"op": "add_redemption", "id": "w", "person": "me", "program": "bilt-rewards", "booked_on": "2026-07-06", "points": 0, "fees": 0, "wallet_credit": 90, "fallback": 90, "normalized": 90, "status": "booked", "description": "Inn"}])
        self.assertEqual([t for t in pf.missing_trips(led, TODAY) if t["points"] in (25, 90)], [])  # on record with its wallet money; an accelerator is no trip

    def test_a_second_persons_purchase_is_found_and_offered(self):
        led = household()
        history(led, "hilton-site", "hilton2", [("2026-09-02", 100000, "Purchased points", "purchase")], person="p2")
        accounts, txns = transactions(led, [("shop", "2026-09-01", 480.0, "debit", "purchase", "HILTON HONORS BY POINTS")])
        found = pf.purchases(led, txns, TODAY)
        self.assertEqual([p["why"] for p in found["problems"]], ["not a cost yet"])
        self.assertEqual((found["proposals"][0]["amount"], found["proposals"][0]["person"]), (480.0, "p2"))
        put(led, found["proposals"])
        self.assertEqual(pf.purchases(led, txns, TODAY)["problems"], [])

    def test_a_booking_without_a_trip_is_offered_without_a_price(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-05-10", -30000, "Free night booking", "redemption"), ("2026-09-10", -12000, "Free night booking", "redemption")])
        trips = pf.missing_trips(led, TODAY)
        self.assertEqual([t["points"] for t in trips], [12000])  # the one of May is in the ledger
        self.assertIsNone(pf.trip_proposals(trips)[0]["fallback"])


class RealHistories(unittest.TestCase):
    """What a run on real accounts asked needlessly (December 2026), with invented numbers and places."""

    def bank(self):
        led = household()
        put(led, [{"op": "add_inventory", "id": "mr", "kind": "program", "label": "Membership Rewards", "person": "me"},
                  {"op": "add_account", "id": "mr", "person": "me", "program": "amex-membership-rewards", "nickname": "MR", "unit": "points"}])
        return led

    def test_a_banks_transfers_and_paid_charges_are_not_trips(self):
        led = self.bank()
        history(led, "mr-site", "mr", [("2026-06-06", -200000, "AIR FRANCE (card ending 1)", None), ("2026-07-01", -320, "SOFTWARE STORE", None),
                                       ("2026-07-02", -45000, "Travel booking, flight LIS-YUL", None)])
        self.assertEqual([t["points"] for t in pf.missing_trips(led, TODAY)], [45000])

    def test_an_unnamed_arrival_is_matched_to_the_banks_row(self):
        led = self.bank()
        put(led, [{"op": "add_inventory", "id": "ba", "kind": "program", "label": "Club", "person": "me"},
                  {"op": "add_account", "id": "ba", "person": "me", "program": "british-airways-club", "nickname": "Club", "unit": "points"}])
        history(led, "mr-site", "mr", [("2026-08-05", -200000, "BRITISH AIRWAYS (card ending 1)", None)])
        history(led, "ba-site", "ba", [("2026-08-05", 260000, "Collection", None), ("2026-08-20", 500, "Collection", None)])
        got = {r[1]: r[3] for r in pf.flow(led, TODAY)["rows"] if r[2] == "ba"}
        self.assertEqual(got, {"transfer_bonus": 60000, "unsorted": 500})

    def test_a_booking_changed_the_same_day_counts_once(self):
        led = household()
        nights = [("2026-06-24", -44000, "Redeemed points for stay on 2027-01-10", None), ("2026-06-24", -47000, "Redeemed points for stay on 2027-01-09", None),
                  ("2026-06-24", -53000, "Redeemed points for stay on 2027-02-10", None), ("2026-06-24", -52000, "Redeemed points for stay on 2027-02-09", None),
                  ("2026-06-24", 44000, "Stay reversal for 2027-01-10", None), ("2026-06-24", 47000, "Stay reversal for 2027-01-09", None)]
        history(led, "hyatt-site", "hyatt", nights)
        self.assertEqual([t["points"] for t in pf.missing_trips(led, TODAY)], [105000])

    def test_a_booking_given_back_whole_is_no_trip(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-06-24", -44000, "Award stay", None), ("2026-06-24", 44000, "Rollback: Award stay", None)])
        self.assertEqual(pf.missing_trips(led, TODAY), [])

    def test_a_card_purchase_at_a_points_seller_is_not_bought_points(self):
        self.assertEqual(pf.classify("Hotel Points by Point 800 USA · 2X Points on All Transactions", bank=True), "personal_spend")
        self.assertEqual(pf.classify("CORNER CAFE · 1x All Transactions", bank=True), "personal_spend")
        self.assertEqual(pf.classify("POINTS.COM · Bilt accrual"), "moved")
        self.assertEqual(pf.classify("AMERICAN EXPRESS MEMBERSHIP REWARD MILES"), "moved")
        self.assertEqual(pf.classify("POINTS.COM instant points"), "purchased")

    def test_bought_points_and_their_bonus_are_one_purchase(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-09-02", 240000, "Points Purchase, Base", None), ("2026-09-02", 288000, "Points Purchase 120% Bonus", None)])
        found = pf.purchases(led, [], TODAY)["problems"]
        self.assertEqual([p["entry"]["points"] for p in found], [528000])

    def test_an_answer_settles_a_question_and_not_knowing_keeps_it_named(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-09-10", -12000, "Free night booking", "redemption"), ("2026-10-10", -13000, "Free night booking", "redemption")])
        ids = [m["id"] for m in rd.build(led, CATALOG, TODAY)["missing"] if m["kind"] == "trip"]
        self.assertEqual(len(ids), 2)
        for i, value in zip(ids, ("the booking was given back", "unknown")):
            put(led, [{"op": "observe", "subject": f"question:{i}", "field": "answer", "value": value, "source": {"kind": "person"},
                       "as_of": "2026-11-01", "confidence": "confirmed"}])
        self.assertEqual([m["id"] for m in rd.build(led, CATALOG, TODAY)["missing"] if m["kind"] == "trip"], ids[1:])

    def test_days_before_the_history_starts_do_not_open_a_year(self):
        led = household()
        accounts, txns = transactions(led, [("shop", "2023-12-28", 40.0, "debit", "purchase", "GROCERY"), ("shop", "2026-02-01", 40.0, "debit", "purchase", "GROCERY")])
        led["_meta"]["setup"]["history_from"] = "2023-01-01"
        self.assertIn(2023, rd.build(led, CATALOG, TODAY, accounts, txns)["resultYears"])
        led["_meta"]["setup"]["history_from"] = "2024-01-01"
        self.assertNotIn(2023, rd.build(led, CATALOG, TODAY, accounts, txns)["resultYears"])


class SmallRows(unittest.TestCase):

    def test_a_row_kept_as_a_sentence_still_counts(self):
        rows = pf.account_rows([
            {"id": "a", "date": "2026-02-01", "type": "earning", "metrics": {"detail": "Welcome gift +750 points, Lakeside Inn"}},
            {"id": "b", "date": "2026-02-02", "type": "duty_free_qpoints", "metrics": {"miles": 7}},
            {"id": "c", "date": "2026-02-03", "type": "tier_bonus", "metrics": {"tier_bonus": 40}}])
        self.assertEqual([(r["id"], r["points"]) for r in rows], [("a", 750), ("c", 40)])

    def test_a_hotels_welcome_is_a_stay_and_a_cards_welcome_is_not(self):
        led = household()
        history(led, "hyatt-site", "hyatt", [("2026-04-01", 500, "Welcome bonus, Lakeside Inn", None), ("2026-04-02", 60000, "Welcome bonus, new account", None)])
        got = {r[1]: r[3] for r in pf.flow(led, TODAY)["rows"]}
        self.assertEqual(got, {"stays": 500, "signup_bonus": 60000})

    def small_flows(self):
        """Large, small and tiny amounts, from several sources into several programs, over two years."""
        led = Flow.programs(self, ("hilton1", "hilton-honors"), ("ihg", "ihg-one-rewards"), ("united", "united-mileageplus"), ("blue", "trueblue"))
        history(led, "hyatt-site", "hyatt", [("2026-04-01", 100000, "Stay at Lakeside Inn", None), ("2026-04-03", 900, "Milestone reward", None), ("2025-05-01", 40000, "Stay at Lakeside Inn", None)])
        history(led, "hilton-site", "hilton1", [("2026-04-02", 90000, "Points purchase", None), ("2026-05-02", 4000, "Stay at Harbour Hotel", None), ("2025-05-03", 700, "Stay at Harbour Hotel", None)])
        history(led, "ihg-site", "ihg", [("2026-04-02", 700, "Stay at Garden Inn", None), ("2025-04-02", 50000, "Card purchases", None)])
        history(led, "united-site", "united", [("2026-04-02", 150, "Shopping partner", None)])
        history(led, "blue-site", "blue", [("2026-06-02", 90, "Shopping partner", None)])
        return report_page.Page(rd.build(led, CATALOG, TODAY))

    def test_two_rows_always_have_their_line_and_the_lines_add_up(self):
        """A bonus of 1% stood in the totals of both sides and had no line between them."""
        page, dollars = self.small_flows(), lambda text: int(text.replace("$", "").replace(",", ""))
        for period in page.periods():
            for view in range(len(page.d["valuations"])):
                drawn = page.flow(period, view)
                total = dollars(re.search(r"Where your (\$[\d,]+) worth", drawn)[1])
                for chart in drawn.split('class="flowChart ')[1:]:
                    bands = [(s, p, dollars(v)) for s, p, v in re.findall(r'<path data-s="([^"]+)" data-p="([^"]+)".*?(\$[\d,]+)</title>', chart)]
                    labels = [(k, v, dollars(c)) for k, v, c in re.findall(r'data-k="(.)" data-v="([^"]+)".*?(\$[\d,]+)</strong>', chart)]
                    self.assertEqual(len({b[:2] for b in bands}), len(bands))
                    for k, name, amount in labels:
                        own = [b[2] for b in bands if b["sp".index(k)] == name]
                        self.assertTrue(own, (period, view, name))
                        self.assertLessEqual(abs(sum(own) - amount), len(own), (period, view, name))  # each is rounded to a dollar
                    for k in "sp":
                        side = [a for x, _, a in labels if x == k]
                        self.assertLessEqual(abs(sum(side) - total), len(side), (period, view, k))
                    self.assertEqual({(k, b[i]) for b in bands for i, k in enumerate("sp")}, {x[:2] for x in labels})

    def test_a_minor_program_or_source_gets_no_row(self):
        page = self.small_flows()
        for period in page.periods():
            for view in range(len(page.d["valuations"])):
                drawn = page.flow(period, view)
                raw = {}
                for y, s, p, n in page.d["flow"]:
                    if not period or y == period:
                        raw[p] = raw.get(p, 0) + (page.worth(p, n, view) or 0)
                shown = set(re.findall(r'data-k="p" data-v="([^"]+)"', drawn))
                self.assertEqual(shown, {p for p, v in raw.items() if v >= sum(raw.values()) * .01})
                whole = int(re.search(r"Where your \$([\d,]+) worth", drawn)[1].replace(",", ""))
                for amount in re.findall(r'data-k="." data-v="[^"]+".*?\$([\d,]+)</strong>', drawn):
                    self.assertGreaterEqual(int(amount.replace(",", "")) + 1, whole * .0099)  # no tiny row on either side, also no «Other»
        text = visible(page.flow(2026, 0))
        self.assertNotIn("IHG", text)
        self.assertRegex(page.flow(2026, 0), r'<path data-s="stays" data-p="hilton-honors"')  # both have a row, so the line of a few dollars is there


class Fees(unittest.TestCase):

    def test_a_fee_from_before_the_first_trip_is_in_its_year_and_in_all_years(self):
        def older(led):
            put(led, [{"op": "add_cost", "id": "fee-old", "date": "2024-05-20", "kind": "annual_fee", "amount": 71, "currency": "USD", "card": "hy"}])
        data = page_data(change=older)
        page = report_page.Page(data)
        view = 0
        self.assertNotIn(2024, data["resultYears"])
        self.assertIn("$71", visible(page.cards(2024, view)))
        self.assertIn(f"${71 + 95 + 325}", visible(page.cards(None, view)))
        self.assertIn("$420", visible(page.cards(2026, view)))


class Terms(unittest.TestCase):

    def test_a_credit_counts_only_from_the_day_it_existed(self):
        def held(led):
            put(led, [{"op": "add_card", "id": "plat", "person": "me", "nickname": "Business Platinum", "catalog_ref": "amex-business-platinum", "held_from": "2025-01-01"},
                      {"op": "add_card", "id": "ihg", "person": "me", "nickname": "IHG Premier", "catalog_ref": "chase-ihg-premier", "held_from": "2025-01-01"}])
        accounts, _ = transactions(household(), [])
        led = household()
        held(led)
        accounts, txns = transactions(led, [("gold", "2025-04-01", 10.0, "debit", "purchase", "Grocer"), *SPEND])
        face = {(r["card"], r["year"], r["name"]): r["face"] for r in rd.build(led, CATALOG, TODAY, accounts, txns)["records"]}
        self.assertNotIn(("plat", 2025, "ChatGPT Business credit"), face)
        self.assertEqual(face["plat", 2026, "ChatGPT Business credit"], 300)
        self.assertEqual([face["plat", 2025, n] for n in ("Dell credit, terms until June 2025", "Dell credit", "Adobe credit, terms until June 2025")], [200, 150, 150])
        self.assertNotIn(("plat", 2026, "Dell credit, terms until June 2025"), face)
        self.assertEqual(face["plat", 2025, "Lodging credit"], 300)
        self.assertFalse([k for k in face if k[:2] == ("ihg", 2025) and ("voucher" in k[2] or "Airline" in k[2])])
        self.assertEqual(face["ihg", 2026, "IHG food-and-beverage voucher"], 25)


class Goals(unittest.TestCase):

    def _hyatt(self, nights):
        led = household()
        put(led, [{"op": "observe", "subject": "account:hyatt", "field": f, "value": v, "source": {"kind": "person"}, "as_of": "2026-11-15",
                   "confidence": "confirmed"} for f, v in (("status_tier", "Explorist"), ("qualifying_nights_2026", nights))])
        return sg.compute(led, CATALOG, TODAY)

    def test_near_is_next_and_far_is_further(self):
        self.assertIn("Globalist", [g["title"] for g in self._hyatt(56)["next"]])
        self.assertIn("Globalist", [g["title"] for g in self._hyatt(12)["further"]])


class Missed(unittest.TestCase):

    def test_a_charge_on_another_card_is_listed_not_counted(self):
        led = household()
        accounts, txns = transactions(led, SPEND + [("shop", "2026-10-01", 80.0, "debit", "purchase", "RESY BISTRO")])
        hits = rd.missed_candidates(led, CATALOG, accounts, txns, TODAY, 2026)
        self.assertIn(("gold", "resy-credit"), [(h["card"], h["benefit"]) for h in hits])
        self.assertEqual(rd.results(rd.build(led, CATALOG, TODAY, accounts, txns), 2026)["credits"], 45 + 180)


class Prices(unittest.TestCase):
    """Trip prices changed on the page and their way back into the ledger."""

    def test_the_page_offers_every_counted_trip_for_editing(self):
        data = page_data()
        page = report_page.render(data)
        shown = re.search(r'<section id="redemptions".*?</section>', page, re.S)[0]
        keys = {t["name"].split(" ")[0]: t["key"] for t in data["trips"]}
        self.assertIn(f'data-trip={keys["Lake"]}', shown)
        self.assertNotIn(f'data-trip={keys["Never"]}', shown)      # a cancelled trip has no price to change
        self.assertIn('data-price="fallback" value="520"', shown)  # readable without scripts too
        self.assertIn('data-price="fees" value="20"', shown)
        self.assertNotIn("t1", keys.values())

    def test_changes_go_back_to_the_ledger_and_into_the_next_report(self):
        led = household()
        put(led, [{"op": "amend", "target": "redemptions", "id": "t1", "field": "price_note", "value": "Old guess", "reason": "test"}])
        before = rd.results(rd.build(led, CATALOG, TODAY), 2026)["trips"]
        key = next(t["key"] for t in rd.build(led, CATALOG, TODAY)["trips"] if t["id"] == "t1")
        got = rd.changed_prices(led, f"Please save these.\n\nLake Hotel, booked May 2026: … [{key} fallback=900.5 fees=20]\n[0123456789 fees=1]")
        self.assertEqual(got["not_found"], ["0123456789"])
        self.assertEqual([(o["field"], o["value"]) for o in got["operations"]], [("fallback", 900.5), ("price_source", "person"), ("price_note", None)])
        put(led, got["operations"])
        data = rd.build(led, CATALOG, TODAY)
        self.assertAlmostEqual(rd.results(data, 2026)["trips"] - before, 900.5 - 520)
        self.assertEqual(next(t["key"] for t in data["trips"] if t["id"] == "t1"), key)
        self.assertEqual(rd.changed_prices(led, f"[{key} fallback=900.5]")["operations"], [])  # pasted twice: nothing new

    def test_a_trip_in_another_currency_is_turned_back_with_its_rate(self):
        led = household()
        led["redemptions"][-1]["fx_rate"] = 1.1
        key = next(t["key"] for t in rd.build(led, CATALOG, TODAY)["trips"] if t["id"] == "t4")
        self.assertEqual(rd.changed_prices(led, f"[{key} fallback=220]")["operations"][0]["value"], 200)


class PaidWith(unittest.TestCase):

    def test_only_what_the_tile_does_not_say_is_named(self):
        names = rd.Names(household(), CATALOG)
        for program, points, text, short in (
                ("world-of-hyatt", 45000, "45,000 Hyatt points + suite upgrade", "45,000 + SUA"),
                ("world-of-hyatt", 45000, "45,000 World of Hyatt points", "45,000"),
                ("world-of-hyatt", 0, "Hyatt free night (Cat 1–4)", "Free night (Cat 1–4)"),
                ("world-of-hyatt", 0, "2 × Hyatt free night", "2 × free night"),
                ("world-of-hyatt", 20000, "20,000 Hyatt points + $75", "20,000 + $75"),
                ("world-of-hyatt", 20000, "20,000 Bilt points", "20,000 Bilt points"),
                ("aeroplan", 30000, "30,000 United miles", "30,000 United miles"),
                ("bilt-cash", 0, "$50 Bilt Cash", "$50 Bilt Cash"),
                ("world-of-hyatt", 0, "Hyatt", "—")):
            self.assertEqual(names.paid({"program": program, "points": points}, text), short, text)


class Explained(unittest.TestCase):

    def test_balances_say_their_day_and_the_value_of_a_point(self):
        page = report_page.Page(page_data())
        text = visible(page.wallet(0))
        self.assertIn("Balances on November 15, 2026", text)
        self.assertIn("40,000 " + format(page.program("world-of-hyatt")["rates"][0], ".2f"), text)

    def test_the_date_of_an_older_balance_stands_in_the_explanation(self):
        def two(led):
            put(led, [{"op": "add_inventory", "id": "ihg", "kind": "program", "label": "IHG", "person": "me"},
                      {"op": "add_account", "id": "ihg", "person": "me", "program": "ihg-one-rewards", "nickname": "IHG", "unit": "points"},
                      {"op": "observe", "subject": "account:ihg", "field": "balance", "value": 90000, "unit": "points", "source": {"kind": "person"},
                       "as_of": "2026-10-02", "confidence": "confirmed"}])
        page = report_page.Page(page_data(change=two))
        self.assertIn("IHG One Rewards 90,000", visible(page.wallet(0)))  # one line for a program
        read = next(visible(i["html"]) for i in page.infos if i["title"].startswith("How balances"))
        self.assertIn("Oct 2, 2026: IHG One Rewards.", read)
        self.assertIn("Nov 15, 2026: World of Hyatt.", read)

    def test_a_secured_status_tells_what_it_gives_and_what_is_not_known(self):
        def top(led):
            put(led, [{"op": "observe", "subject": "account:hyatt", "field": f, "value": v, "source": {"kind": "person"}, "as_of": "2026-11-15",
                       "confidence": "confirmed"} for f, v in (("status_tier", "Globalist"), ("qualifying_nights_2026", 61))])
        page = report_page.Page(page_data(change=top))
        text = visible(page.status())
        self.assertIn("Secured for 2027", text)
        body = next(i["html"] for i in page.infos if i["title"].endswith("Globalist"))
        self.assertIn("30% bonus points", body)
        self.assertIn("61 of 60 nights", body)
        self.assertIn("The day you reached it is not on record.", body)
        self.assertIn('href="https://world.hyatt.com/', body)

    def test_every_mark_has_its_meaning(self):
        page = report_page.Page(page_data())
        shown = set(re.findall(r'class="matrixCell (\w*)"', page.cards(2026, 0)))
        self.assertTrue(shown)
        for s in shown:
            self.assertIn(report_page.STATES[s][0], visible(page.cards(2026, 0)))


class Command(unittest.TestCase):

    def test_the_command_writes_the_page(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / "ledger.json"
            led.write_text(json.dumps(household()))
            p = subprocess.run([sys.executable, str(ROOT / "shared" / "lib" / "report.py"), "--ledger", str(led), "--today", "2026-11-16",
                                "--no-pictures", "--html", str(Path(d) / "r.html")], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("$725", visible((Path(d) / "r.html").read_text(encoding="utf-8")))


class WhatElseTheCardsGive(unittest.TestCase):
    """The coupon book shows what a card gives beside its yearly credits, and Hyatt's rewards on the way."""
    @classmethod
    def setUpClass(cls):
        cls.catalog = ff.load_catalog(None)

    def _page(self, *ops):
        led = household()
        put(led, [{"op": "add_card", "id": i, "nickname": n, "catalog_ref": r, "person": "me", "opened_on": "2025-01-15"} for i, n, r in (
            ("summit", "Atmos Summit", "bofa-atmos-summit"), ("bilt", "Bilt Palladium", "bilt-palladium"))]
            + [{"op": "add_cost", "id": f"fee-{i}", "date": "2026-01-15", "kind": "annual_fee", "amount": 395, "currency": "USD", "card": i, "person": "me",
                "description": "Annual fee", "source": {"kind": "person"}} for i in ("summit", "bilt")] + list(ops))
        return rd.build(led, self.catalog, TODAY)

    def test_they_are_shown_and_never_added_to_the_face_value(self):
        data = self._page()
        also = {(r["card"], r["category"]): r for r in data["records"] if r.get("also") and r["year"] == 2026}
        self.assertEqual(also["summit", "Airport security"]["offer"], (120, 4))
        self.assertIn(("bilt", "Phone protection"), also)
        self.assertEqual(also["bilt", "Airport lounges"]["offer"], "Included")
        self.assertEqual({r[k] for r in also.values() for k in ("face", "used", "open", "lost", "unsure")}, {0})
        table = report_page.Page(data).cards(2026, 0)
        self.assertIn("$120 / 4 yrs", table)
        self.assertIn("Included", table)

    def test_counted_passes_have_a_value_and_a_last_day(self):
        passes = next(r for r in self._page()["records"] if r["card"] == "summit" and r["category"] == "Airport lounges" and r["year"] == 2026)
        self.assertEqual((passes["face"], passes["used"], passes["open"], passes["until"]), (8 * 15, 0, 2 * 15, "2026-12-31"))

    def test_a_credit_used_in_the_years_before_is_not_offered_again(self):
        data = self._page({"op": "observe", "subject": "benefit:summit/global-entry-tsa/2025", "field": "used_amount", "value": 120, "as_of": "2025-05-01",
                           "source": {"kind": "person"}, "confidence": "confirmed"})
        self.assertFalse([r for r in data["records"] if r["card"] == "summit" and r["category"] == "Airport security" and r["year"] == 2026 and r.get("also")])

    def test_milestones_say_what_was_chosen_and_what_comes_next(self):
        def see(f, v):
            return {"op": "observe", "subject": "account:hyatt", "field": f, "value": v, "as_of": "2026-11-15", "source": {"kind": "person"}, "confidence": "confirmed"}
        data = self._page(see("qualifying_nights_2026", 34), see("milestone_2026_20", "2026-05-02 | 2K Next Stay Award"))
        block = next(m for m in data["status"]["milestones"] if m["program"] == "world-of-hyatt")
        self.assertEqual([(r["at"], r["reached"], bool(r["got"])) for r in block["rows"]], [(20, True, True), (30, True, False), (40, False, False)])
        page = report_page.Page(data).status()
        self.assertIn("May 2, 2026 · 2K Next Stay Award", page)
        self.assertIn("Not on record what you got", page)
        self.assertIn("Next: A Guest of Honor Award", page)
        self.assertEqual(self._page(see("qualifying_nights_2026", 6))["status"]["milestones"], [])


if __name__ == "__main__":
    unittest.main()
