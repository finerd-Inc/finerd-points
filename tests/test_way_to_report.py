"""The session leads to the finished report by itself: every step says what to do and what to tell the person, and
nothing the report needs is left out silently. python3 -m unittest discover -s tests"""
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_progress import (BALANCE_FROM_PAGE, CATALOG, HYATT_ACC, HYATT_INV, HYATT_SRC, ROOT, STATUS, activity_read, apply,  # noqa: E402
                           awards_read, ledger, plan)
import cardstore as cs  # noqa: E402
import fpledger as fl  # noqa: E402
import lookups as lk  # noqa: E402
import points_flow as pf  # noqa: E402
import progress as pg  # noqa: E402
import report  # noqa: E402
import report_page  # noqa: E402
import status_goals as sg  # noqa: E402

TODAY = dt.date(2026, 12, 9)
NOW = dt.date.today().isoformat()  # an archive remembers the real day of its import
HYATT = [HYATT_INV, HYATT_ACC, HYATT_SRC, BALANCE_FROM_PAGE, STATUS]


def card(cid, ref=None, **more):
    return [{"op": "add_inventory", "id": cid, "kind": "card", "label": cid.title(), "person": "me"},
            {"op": "add_card", "id": cid, "person": "me", "nickname": cid.title(), **({"catalog_ref": ref} if ref else {}), **more}]


def says(subject, field, value):
    return {"op": "observe", "subject": subject, "field": field, "value": value, "source": {"kind": "person"},
            "as_of": "2026-12-09", "confidence": "confirmed"}


def nowhere(*programs):
    """The person has no account in these programs."""
    return [op for p in programs for op in (
        {"op": "add_inventory", "id": p, "kind": "program", "label": p, "person": "me"},
        {"op": "add_account", "id": p, "person": "me", "program": p, "nickname": p, "unit": "points"}, says(f"inventory:{p}", "not_used", True))]


def read_benefits(led, *cards):
    apply(led, [{"op": "add_source", "id": f"site-{c}", "kind": "bank_card", "name": c, "hosts": ["www.example.com"],
                 "accounts": [{"id": c, "label": c, "person": "me", "unit": "USD", "inventory": c}]} for c in cards])
    plan(led, *[{"source": f"site-{c}", "account": c, "section": "benefits", "read_id": f"b-{c}", "requested": ["2026-12-09"] * 2,
                 "covered": ["2026-12-09"] * 2, "state": "complete", "terminal": "all listed", "continuity": "all recorded",
                 "read_at": "2026-12-09T11:00:00Z", "rows": []} for c in cards])


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def archive(self, led, cid, start, end, rows=(("2026-03-02", "GROCERY", "-40.00"),)):
        c, src = next(c for c in led["cards"] if c["id"] == cid), self.root / "export"
        src.write_text("Date,Text,Amount\n" + "".join(",".join(r) + "\n" for r in rows))
        spec = {"kind": "csv", "issuer": "bank", "complete": True, "row_count": len(rows), "from": start, "to": end,
                "columns": {"date": "Date", "description": "Text", "amount": "Amount"}, "negative_is": "debit"}
        cs.import_file(self.root, c, src, spec, cs.import_file(self.root, c, src, spec)["preview"])

    def next(self, led):
        view = json.loads(json.dumps(led))
        return report.build(view, TODAY, cs.local_inputs(view, self.root / "ledger.json", []))["progress"]


class Steps(Folder):

    def test_a_card_is_not_read_until_its_transactions_are_saved(self):
        """The merged 0.4.0 called a card read after its benefits page, and one outside the catalog read from the start."""
        led = ledger(card("local", rewards="cashback", segment="personal", opened_on="2025-01-01"))
        self.assertEqual(self.next(led)["next"]["parts"], ["transactions"])
        self.archive(led, "local", "2025-01-01", "2025-06-30", [("2025-03-02", "GROCERY", "-40.00")])
        p = self.next(led)
        self.assertIn("saved only from 2025-01-01 to 2025-06-30", p["next"]["do"])
        self.archive(led, "local", "2025-07-01", NOW)
        p = self.next(led)
        self.assertEqual((p["items"][0]["parts"]["transactions"]["state"], p["next"]["step"]), ("read", "report"))

    def test_a_card_counts_from_the_day_it_was_opened(self):
        led = ledger(card("local", rewards="cashback", opened_on="2026-03-01"))
        self.archive(led, "local", "2026-03-01", NOW)
        self.assertEqual(self.next(led)["items"][0]["left"], [])

    def test_a_finance_app_is_not_a_copy_in_the_folder(self):
        led = ledger(card("gold", "amex-gold", finance_link={"app": "example-app", "account_id": "a1"}))
        self.assertEqual(pg.progress(led, CATALOG)["items"][0]["left"], ["credits", "transactions"])

    def test_a_chat_without_the_folder_does_not_claim_the_archive_is_missing(self):
        led = ledger(card("local"))
        self.assertEqual(pg.progress(led, CATALOG, archive_known=False)["items"][0]["left"], [])

    def test_status_is_read_where_the_program_has_tiers(self):
        led = ledger([HYATT_INV, HYATT_ACC])
        self.assertIn("status", pg.progress(led, CATALOG)["items"][0]["left"])
        apply(led, [says("account:hyatt", "qualifying_nights_2026", 12)])
        self.assertNotIn("status", pg.progress(led, CATALOG)["items"][0]["left"])
        other = {**HYATT_ACC, "id": "x", "program": "some-shop"}
        led = ledger([{**HYATT_INV, "id": "x"}, other])
        self.assertNotIn("status", pg.progress(led, CATALOG)["items"][0]["parts"])

    def test_a_program_the_cards_earn_in_is_named(self):
        led = ledger(card("gold", "amex-gold"))
        n = pg.progress(led, CATALOG)["next"]
        self.assertEqual((n["step"], n["programs"], n["waits_for"]), ("inventory", ["amex-membership-rewards", "hertz-gold"], None))
        self.assertNotIn("say", n)  # it is added, not asked about
        apply(led, [says("inventory:gold", "skip", ["rewards_program"]), *nowhere("hertz-gold")])
        self.assertEqual(pg.progress(led, CATALOG)["next"]["step"], "read")

    def test_a_cards_second_currency_is_named_too(self):
        self.assertEqual(pg.progress(ledger(card("p", "bilt-palladium")), CATALOG)["next"]["programs"], ["bilt-rewards", "bilt-cash"])

    def test_one_sign_in_reads_everything_behind_it(self):
        led = ledger(card("gold", "amex-gold") + card("platinum", "amex-business-platinum") + [
            {"op": "add_inventory", "id": "mr", "kind": "program", "label": "Membership Rewards", "person": "me"},
            {**HYATT_ACC, "id": "mr", "program": "amex-membership-rewards"}], [HYATT_INV, HYATT_ACC],
            nowhere("hertz-gold", "national-emerald", "hilton-honors", "marriott-bonvoy"))
        n = pg.progress(led, CATALOG)["next"]
        self.assertEqual(n["same_visit"], ["platinum", "mr"])
        self.assertEqual([(s["site"], s["items"]) for s in n["sign_ins"]],
                         [("Priority Pass", ["platinum"]), ("World of Hyatt", ["hyatt"]), ("American Express", ["gold", "platinum", "mr"])])

    def test_all_sign_ins_are_asked_for_at_once(self):
        led = ledger(card("gold", "amex-gold") + [
            {"op": "add_inventory", "id": "mr", "kind": "program", "label": "Membership Rewards", "person": "me"},
            {**HYATT_ACC, "id": "mr", "program": "amex-membership-rewards"}], HYATT, nowhere("hertz-gold"))
        n = pg.progress(led, CATALOG)["next"]
        self.assertIn("2 sites", n["say"])
        self.assertIn("World of Hyatt and American Express", n["say"])  # the bank is last: it signs people out first
        self.assertEqual([(s["host"], s["bank"]) for s in n["sign_ins"]],
                         [("www.hyatt.com", False), ("www.americanexpress.com", True)])
        self.assertEqual(sum(len(s["items"]) for s in n["sign_ins"]), len(pg.progress(led, CATALOG)["left"]))
        plan(led, activity_read(), awards_read())  # Hyatt is read: one sign-in is left, and Hyatt is not named again
        n = pg.progress(led, CATALOG)["next"]
        self.assertIn("One sign-in is left: American Express", n["say"])
        self.assertNotIn("Hyatt", n["say"])

    def test_every_step_says_who_acts(self):
        led = ledger()
        for batch in ([], HYATT):
            if batch:
                apply(led, batch)
            n = pg.progress(led, CATALOG)["next"]
            self.assertEqual(n["waits_for"], "person" if batch else None)  # an empty list is filled by looking, not asking
            self.assertEqual(bool(n.get("say")), bool(batch))
        plan(led, activity_read(), awards_read())
        n = pg.progress(led, CATALOG)["next"]
        self.assertEqual((n["step"], n["waits_for"]), ("report", None))
        self.assertIn("without asking", n["do"])


class LeftOut(Folder):

    def test_what_the_person_leaves_out_is_not_asked_again_and_is_named(self):
        led = ledger(HYATT)
        apply(led, [{**says("inventory:hyatt", "skip", ["history", "awards"]), "note": "not wanted"}])
        p = self.next(led)
        self.assertEqual(p["next"]["step"], "report")
        r = report.build(led, TODAY)
        self.assertIn("Left out:** World of Hyatt: history, awards (not wanted).", report.to_markdown(r))
        self.assertIn("Left out: World of Hyatt: history, awards (not wanted).", " ".join(report.not_read(r)))
        apply(led, [{**says("inventory:hyatt", "skip", []), "as_of": "2026-12-10"}])
        self.assertEqual(self.next(led)["next"]["step"], "read")

    def test_a_part_read_later_counts_as_read(self):
        led = ledger(HYATT, [says("inventory:hyatt", "skip", ["history", "awards"])])
        plan(led, activity_read(), awards_read())
        self.assertEqual(self.next(led)["items"][0]["parts"]["history"]["state"], "read")

    def test_only_known_parts_can_be_skipped(self):
        for value in ("history", ["everything"]):
            with self.assertRaises(fl.LedgerError):
                apply(ledger(HYATT), [says("inventory:hyatt", "skip", value)])

    def test_a_member_who_leaves_takes_the_skips_and_answers_along(self):
        led = ledger([{"op": "add_person", "id": "p2", "name": "Ann", "consent": {"given": True, "on": "2026-12-01"}}],
                     [{**c, "person": "p2"} for c in card("theirs")], card("mine"),
                     [says("inventory:theirs", "skip", ["transactions"]), says("question:lounge:2026:mine+theirs", "answer", "unknown"),
                      says("question:held:mine", "answer", "unknown")])
        gone = fl.redaction_plan(led, "p2")[1]["observations"]
        kept = [o["subject"] for o in led["observations"] if o["id"] not in gone]
        self.assertEqual(kept, ["question:held:mine"])


class Answers(Folder):

    def ready(self):
        led = ledger(HYATT, card("summit", "bofa-atmos-summit") + card("local"), [says("inventory:summit", "skip", ["rewards_program"])])
        spent = activity_read(rows=[{"date": "2026-10-05", "amount": -15000, "description": "Award booking", "status": "posted",
                                     "evidence": {"text": "Oct 5 -15,000", "where": "Activity", "method": "text"}}])
        plan(led, spent, awards_read())
        read_benefits(led, "summit")
        self.archive(led, "summit", "2025-01-01", NOW, [("2026-03-02", "GROCERY", "-40.00"), ("2026-02-01", "ANNUAL MEMBERSHIP FEE", "-395.00")])
        self.archive(led, "local", "2025-01-01", NOW)
        return led

    def test_the_report_waits_for_what_only_the_person_knows(self):
        led = self.ready()
        n = self.next(led)["next"]
        found, asked = set(), set()
        for _ in range(9):  # first everything is searched, without a word to the person
            if n["step"] != "look_up":
                break
            self.assertIsNone(n["waits_for"])
            self.assertNotIn("say", n)
            found |= {m["find"] for m in n["look_up"]}
            apply(led, self.fees(led) if n["look_up"][0]["find"] == "propose" else
                  [{**says(f"question:{m['id']}", "looked", ["email", "the site"]), "source": {"kind": "calculation"}} for m in n["look_up"]])
            n = self.next(led)["next"]
        self.assertTrue({"trip", "lounge", "segment", "propose"} <= found, found)
        self.assertEqual((n["step"], n["waits_for"]), ("answers", "person"))
        for _ in range(9):  # «I don't know» to everything: nothing is asked twice, and the way ends
            if n["step"] == "report":
                break
            self.assertEqual(len(n["questions"]), 1)  # one at a time, each with its context and choices
            self.assertTrue(n["questions"][0]["why"] and len(n["questions"][0]["options"]) > 1)
            asked |= {q["id"].split(":")[0] for q in n["questions"]}
            apply(led, [says(f"question:{q['id']}", "answer", "unknown") for q in n["questions"]])
            n = self.next(led)["next"]
        self.assertEqual(n["step"], "report")
        self.assertEqual(asked, {"trip"})  # visits, dates, fees and prices are never a question
        missing = report.build(led, TODAY)["page"]["missing"]
        self.assertTrue([m for m in missing if m["kind"] == "trip"])  # and the report still names it

    def fees(self, led):
        view = json.loads(json.dumps(led))  # the archive is linked to the cards in this copy only
        return pf.missing_fees(view, report.crd.load_txns(cs.local_inputs(view, self.root / "ledger.json", []))[1], TODAY)

    def test_months_a_site_no_longer_shows_are_searched_before_they_are_asked(self):
        led = ledger(HYATT)
        plan(led, activity_read(covered=["2025-12-09", "2026-12-09"]), awards_read())
        n = self.next(led)["next"]
        self.assertEqual((n["step"], [m["find"] for m in n["look_up"]]), ("look_up", ["older"]))
        apply(led, [{**says(f"question:{m['id']}", "looked", ["email"]), "source": {"kind": "calculation"}} for m in n["look_up"]])
        self.assertEqual(self.next(led)["next"]["step"], "report")  # named in the report; nobody is asked to remember a year

    def test_cash_back_comes_from_the_card_itself(self):
        led = ledger(card("local", rewards="cashback", segment="personal", opened_on="2025-01-01"),
                     card("travel", rewards="points", segment="personal", opened_on="2025-01-01"))
        self.archive(led, "local", "2025-01-01", NOW, [("2025-03-02", "GROCERY", "-40.00"), ("2025-03-20", "Statement Credit Adjustme", "60.50")])

        def seen():
            view = json.loads(json.dumps(led))
            return report.build(view, TODAY, cs.local_inputs(view, self.root / "ledger.json", []))["page"]
        ids = [m["id"] for m in seen()["missing"]]
        self.assertIn("cash_back:2025:travel", ids)
        self.assertNotIn("cash_back:2025:local", ids)
        apply(led, [says("card:travel", "redeemed_value_2025", 9.39), says("card:travel", "redeemed_value_2026", 0)])
        d = seen()
        self.assertEqual(sorted(x["amount"] for x in d["money"]["2025"]["cashback"]), [9.39, 60.5])
        self.assertFalse([m for m in d["missing"] if m["kind"] == "cash_back"])

    def test_paid_trips_are_read_even_when_every_trip_has_a_price(self):
        """A run once priced every award in economy while dozens of paid charges were still unread, and the report did not say so."""
        led = ledger(card("local", rewards="cashback", segment="personal", opened_on="2025-01-01"), HYATT,
                     [{"op": "add_redemption", "id": "far", "person": "me", "program": "world-of-hyatt", "booked_on": "2026-05-01", "points": 90000, "fees": 0,
                       "status": "booked", "currency": "USD", "kind": "flight", "description": "Far flight", "cabin": "business", "hours": 9, "overnight": True,
                       "normalized": 2000, "fallback": 600, "priced_cabin": "economy", "price_source": "estimate"}])
        self.archive(led, "local", "2025-01-01", NOW, [("2026-03-02", "EXAMPLE AIRLINES", "-900.00"), ("2026-03-05", "BKG*BOOKING.COM HOTEL", "-300.00")])
        look = says("question:paid:trips", "looked", ["email"])

        def page():
            view = json.loads(json.dumps(led))
            return report.build(view, TODAY, cs.local_inputs(view, self.root / "ledger.json", []))
        apply(led, [look])
        kinds = {m["id"]: m for m in page()["page"]["missing"]}
        self.assertEqual((kinds["paid:trips"]["find"], kinds["paid:trips"]["sites"]), ("paid", ["Booking.com"]))
        cabin = kinds["cabin:overnight:business"]
        self.assertIn("That is an assumption", cabin["text"])
        self.assertEqual(cabin["options"], ["Business", "Premium economy", "Economy"])
        for part in ("Far flight", "9 hours, overnight", "$2,000", "$600"):  # one real flight with its prices, not «which trips»
            self.assertIn(part, cabin["ask"])
        self.assertEqual([t["assumed"] for t in page()["page"]["trips"]], ["economy"])
        apply(led, [says("paid_trip:x", "booking", {"kind": "flight", "status": "taken", "name": "Example Airlines", "cabin": "economy", "hours": 9,
                                                    "overnight": True, "price": 900, "charges": ["2026-03-02 900.00", "2026-03-05 300.00"]})])
        kinds = {m["id"] for m in page()["page"]["missing"]}
        self.assertFalse(kinds & {"paid:trips", "cabin:overnight:business"}, kinds)

    def test_a_free_night_is_not_booked_on_the_day_the_award_was_given(self):
        led = ledger(HYATT, [{"op": "add_redemption", "id": "night", "person": "me", "program": "world-of-hyatt", "booked_on": "2025-10-18", "points": 0, "fees": 0,
                              "status": "booked", "kind": "hotel", "description": "Hotel Example", "certificates": 1, "nights": 1, "starts_on": "2026-02-03", "ends_on": "2026-02-04"}])
        rows = lambda text: {led["accounts"][0]["id"]: [{"date": "2025-10-18", "points": 0, "text": text, "type": None}]}
        with mock.patch.object(pf, "histories", lambda _: rows("Award Redemption · Hotel Example")), mock.patch.object(pf, "account_rows", lambda rs: rs):
            self.assertEqual([r["id"] for r in pf.certificate_dates(led)], ["night"])
            apply(led, [{"op": "amend", "target": "redemptions", "id": "night", "field": "booked_on", "value": "2026-02-03", "reason": "No booking email"},
                        {"op": "amend", "target": "redemptions", "id": "night", "field": "booked_approx", "value": True, "reason": "No booking email"}])
            self.assertEqual(pf.certificate_dates(led), [])
        self.assertEqual([t["year"] for t in report.build(led, TODAY)["page"]["trips"]], [2026])

    def test_a_large_payment_without_a_trip_becomes_one_question(self):
        def lost(i, name, charge):
            return says(f"paid_trip:{i}", "booking", {"kind": "hotel", "status": "not_found", "name": name, "charges": [charge], "note": "email, calendar"})
        led = ledger(HYATT, [lost("a", "Hotel Example", "2026-02-02 900.00"), lost("b", "Hotel Example", "2026-02-09 400.00"), lost("c", "Small Inn", "2026-03-03 90.00")])
        got = {m["id"]: m for m in report.build(led, TODAY)["page"]["missing"]}
        q = got["lost:hotel-example"]
        self.assertIn("$900.00 on Feb 2, 2026 and $400.00 on Feb 9, 2026", q["ask"])
        self.assertIn("Small Inn", got["paid:not-found"]["text"])
        self.assertNotIn("Hotel Example", got["paid:not-found"]["text"])
        self.assertIsNone(got["paid:not-found"]["ask"])

    def test_what_is_found_about_a_partner_is_shown_and_asks_for_the_rest(self):
        led = ledger(HYATT, [says("question:others:search", "looked", ["email"]),
                             {"op": "add_person", "id": "p2", "name": "Ann", "consent": {"given": False, "found_in": ["email"]}},
                             {"op": "add_redemption", "id": "hers", "person": "p2", "program": "world-of-hyatt", "booked_on": "2026-05-01", "points": 9000, "fees": 0, "status": "booked",
                              "currency": "USD", "kind": "hotel", "description": "Sample Bay", "purpose": "rest", "nights": 1, "normalized": 200, "fallback": 200},
                             {**says("found:p2/move", "trace", {"what": "points_moved", "program": "world-of-hyatt", "text": "5,000 points moved to Ann"}), "person": "p2"}])
        plan(led, activity_read(), awards_read())
        page = report.build(led, TODAY)["page"]
        self.assertEqual((page["incomplete"], [t["person"] for t in page["trips"]]), (["Player 2"], ["Player 2"]))
        n = self.next(led)["next"]
        self.assertEqual((n["step"], [q["id"] for q in n["questions"]]), ("answers", ["connect:p2"]))
        q = n["questions"][0]
        self.assertIn("5,000 points moved to Player 2", q["ask"])
        self.assertNotIn("Ann", q["ask"])
        self.assertIn("I don't know", q["options"])
        apply(led, [says("question:connect:p2", "answer", "Later")])
        self.assertEqual(self.next(led)["next"]["step"], "report")
        self.assertIn("connect:p2", [m["id"] for m in report.build(led, TODAY)["page"]["missing"]])  # still said to be incomplete

    def test_a_real_answer_ends_the_question(self):
        led = self.ready()
        apply(led, [says(f"benefit:summit/alaska-lounge-passes/{2026}", "actual_visits", 0),
                    {"op": "amend", "target": "cards", "id": "local", "field": "segment", "value": "business", "reason": "said so"},
                    {"op": "amend", "target": "cards", "id": "summit", "field": "held_from", "value": "2026-01-01", "reason": "said so"}])
        ids = [m["id"] for m in report.build(led, TODAY)["page"]["missing"]]
        self.assertFalse([i for i in ids if i.startswith(("lounge", "segment", "held"))], ids)

    def test_a_fee_on_the_card_is_proposed_once(self):
        led = self.ready()
        view = json.loads(json.dumps(led))
        txns = report.crd.load_txns(cs.local_inputs(view, self.root / "ledger.json", []))[1]
        ops = pf.missing_fees(view, txns, TODAY)
        self.assertEqual([(o["card"], o["amount"]) for o in ops], [("summit", 395.0)])
        apply(led, ops)
        self.assertEqual(pf.missing_fees({**view, "costs": led["costs"]}, txns, TODAY), [])

    def test_ids_are_unique_and_stay_the_same(self):
        led = self.ready()
        one, two = ([m["id"] for m in report.build(led, TODAY)["page"]["missing"]] for _ in range(2))
        self.assertEqual(one, two)
        self.assertEqual(len(one), len(set(one)))


class CommandLine(unittest.TestCase):

    def test_a_folder_without_a_ledger_leads_to_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(ROOT / "shared/lib/ledger.py"), "open", "--folder", tmp], capture_output=True, text=True)
            self.assertEqual(json.loads(r.stdout)["progress"]["next"]["step"], "setup", r.stdout + r.stderr)

    def test_the_skills_say_who_leads(self):
        for skill in ("points", "collect"):
            text = (ROOT / "plugins/finerd-points/skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## The goal is the finished report, and you lead", text)
            self.assertIn("**Save without asking.**", text)
            self.assertIn("**One round of sign-ins.**", text)

    def test_what_is_read_is_saved_without_a_question(self):
        files = [ROOT / "plugins/finerd-points/skills" / s / "SKILL.md" for s in ("points", "collect", "balances", "card-credits")]
        files += [ROOT / "shared/references" / f for f in ("writes.md", "first-run.md", "email-senders.md", "card-archive.md")]
        for f in files:
            text = " ".join(f.read_text(encoding="utf-8").split())
            for old in ("Is this right?", "Write on yes", "apply on yes", "ask for one yes", "You confirm the list",
                        "confirms the list", "after the person's yes", "only after they agree"):
                self.assertNotIn(old, text, f.name)
        writes = " ".join((ROOT / "shared/references/writes.md").read_text(encoding="utf-8").split())
        for kept in ("writes into another app", "removes a household member's data", "the person told you themselves"):
            self.assertIn(kept, writes)  # these still wait for a yes


class NeverUsed(unittest.TestCase):

    def test_a_program_never_used_is_in_no_part_of_the_report(self):
        led = ledger([*HYATT, {"op": "add_inventory", "id": "inn", "kind": "program", "label": "Inn Rewards", "person": "me", "found_by": "email"},
                     {"op": "add_account", "id": "inn", "person": "me", "program": "inn-rewards", "nickname": "Inn Rewards", "unit": "points"}])
        self.assertIn("Inn Rewards", report.to_markdown(report.build(led, TODAY)))
        apply(led, [says("inventory:inn", "not_used", True)])
        self.assertNotIn("Inn Rewards", report.to_markdown(report.build(led, TODAY)))
        apply(led, [{**says("inventory:inn", "not_used", False), "as_of": "2026-12-10"}])
        self.assertIn("Inn Rewards", report.to_markdown(report.build(led, TODAY)))

    def test_a_program_with_a_balance_cannot_be_hidden(self):
        led = ledger(HYATT)
        apply(led, [says("inventory:hyatt", "not_used", True)])
        self.assertIn("World of Hyatt", report.to_markdown(report.build(led, TODAY)))

    def test_what_the_site_does_not_have_is_not_called_the_persons_choice(self):
        led = ledger(HYATT)
        apply(led, [{**says("inventory:hyatt", "skip", ["history", "awards"]), "source": {"kind": "program_page"}, "note": "the site shows no history"}])
        self.assertIn("left out: the site shows no history", report.to_markdown(report.build(led, TODAY)))


class Statuses(Folder):
    """A tier held through all of next year is secured, tiers that come from elsewhere are looked for, and so is the day of each."""

    def tier(self, *obs, today=TODAY):
        led = ledger([{"op": "add_account", "id": "bilt", "person": "me", "program": "bilt-rewards", "nickname": "Bilt", "unit": "points"}],
                     [says("account:bilt", f, v) for f, v in obs])
        return sg.compute(led, CATALOG, today)

    def test_a_tier_valid_through_next_year_is_secured_without_the_numbers(self):
        for until, secured in (("2028-02-29", True), ("2027-12-31", True), ("2027-12", True), ("2027-12-30", False), ("2027-06", False), ("soon", False)):
            s = self.tier(("status_tier", "Platinum"), ("status_valid_until", until))
            self.assertEqual((len(s["wins"]), len(s["held"])), (1, 0) if secured else (0, 1), until)

    def test_points_without_a_fixed_year_do_not_secure_the_next_one(self):
        led = ledger([{"op": "add_account", "id": "e", "person": "me", "program": "europcar-privilege", "nickname": "E", "unit": "points"}],
                     [says("account:e", "status_tier", "Traveller"), says("account:e", "status_points", 1500)])
        s = sg.compute(led, CATALOG, TODAY)
        self.assertEqual((s["wins"], [g["tier"] for g in s["held"]]), ([], ["Traveller"]))

    def test_the_day_from_an_email_is_shown_as_by_that_day(self):
        g = self.tier(("status_tier", "Gold"), ("status_reached_by", "2025-03-04"), ("status_renewed_by", "2026-11-05"))["held"][0]
        self.assertEqual((g["since"], g["reached_by"], g["renewed_by"]), (None, "2025-03-04", "2026-11-05"))

    def test_the_day_of_an_earlier_tier_does_not_count_for_the_new_one(self):
        led = ledger([{"op": "add_account", "id": "bilt", "person": "me", "program": "bilt-rewards", "nickname": "Bilt", "unit": "points"}],
                     [{**says("account:bilt", f, v), "as_of": d} for f, v, d in (("status_tier", "Gold", "2026-05-01"), ("status_since", "2026-04-01", "2026-05-01"),
                                                                                ("status_tier", "Platinum", "2026-11-01"))])
        self.assertIsNone(sg.compute(led, CATALOG, TODAY)["held"][0]["since"])

    def test_a_tier_that_comes_with_a_held_card_says_so(self):
        acc = {"op": "add_account", "id": "hilton", "person": "me", "program": "hilton-honors", "nickname": "Hilton", "unit": "points"}
        led = ledger([acc], card("aspire", "amex-hilton-aspire"), [says("account:hilton", "status_tier", "Diamond")])
        self.assertEqual(sg.compute(led, CATALOG, TODAY)["held"][0]["basis"], "It comes with Aspire")

    def test_any_apostrophe_names_the_same_tier(self):
        for word in ("President's Circle", "President’s Circle", "Presidents Circle"):
            led = ledger([{"op": "add_account", "id": "h", "person": "me", "program": "hertz-gold", "nickname": "Hertz", "unit": "points"}], [says("account:h", "status_tier", word)])
            self.assertTrue(sg.compute(led, CATALOG, TODAY)["held"][0]["benefits"], word)

    def test_a_tier_without_a_day_is_searched_and_one_with_a_day_is_not(self):
        led = ledger(HYATT[:-1], [says("account:hyatt", "status_tier", "Explorist")])
        ask = lambda: [m for m in report.build(json.loads(json.dumps(led)), TODAY)["page"]["missing"] if m.get("find") == "reached"]  # noqa: E731
        self.assertEqual([m["id"] for m in ask()], ["reached:hyatt:explorist"])
        apply(led, [says("account:hyatt", "status_reached_by", "2026-02-03")])
        self.assertEqual(ask(), [])

    def test_a_card_and_a_tier_lead_to_the_programs_they_give_a_status_in(self):
        led = ledger(HYATT, card("gold", "amex-gold"),
                     [{"op": "add_inventory", "id": "bilt", "kind": "program", "label": "Bilt", "person": "me"},
                      {"op": "add_account", "id": "bilt", "person": "me", "program": "bilt-rewards", "nickname": "Bilt", "unit": "points"}, says("account:bilt", "status_tier", "Silver")])
        nxt = pg.progress(led, CATALOG, TODAY)["next"]
        self.assertTrue({"hertz-gold", "sixt-one"} <= set(nxt["programs"]), nxt)
        self.assertIn("only offers a status", nxt["do"])
        for p in ("hertz-gold", "sixt-one"):
            apply(led, [{"op": "add_inventory", "id": p, "kind": "program", "label": p, "person": "me"},
                        {"op": "add_account", "id": p, "person": "me", "program": p, "nickname": p, "unit": "points"}])
        items = {i["id"]: i for i in pg.progress(led, CATALOG, TODAY)["items"]}
        self.assertEqual(items["sixt-one"]["left"], ["balance", "status"])
        apply(led, [says("inventory:hertz-gold", "not_used", True)])
        self.assertNotIn("hertz-gold", pg.progress(led, CATALOG, TODAY)["next"].get("programs", []))  # no account there: not offered again
        self.assertNotIn("hertz-gold", self.next(led)["next"].get("programs", []))

    def test_a_rental_paid_with_a_card_leads_to_its_company(self):
        led = ledger(card("gold", "amex-gold"))
        led["cards"][0]["finance_link"] = {"account_id": "a1"}
        rent = {"date": "2026-06-07", "amount": 80, "currency": "USD", "direction": "debit", "kind": "purchase", "account_id": "a1", "description": "EUROPCAR LISBOA 1234"}
        self.assertEqual([x["program"] for x in lk.companies(led, CATALOG, [rent])], ["europcar-privilege"])
        self.assertEqual(lk.companies(led, CATALOG, [{**rent, "description": "HERTZIAN RADIO SHOP"}]), [])
        apply(led, [{"op": "add_account", "id": "e", "person": "me", "program": "europcar-privilege", "nickname": "E", "unit": "points"}])
        self.assertEqual(lk.companies(led, CATALOG, [rent]), [])

    def test_a_program_with_only_a_tier_is_read_for_its_status(self):
        led = ledger([{"op": "add_inventory", "id": "e", "kind": "program", "label": "Europcar", "person": "me"},
                      {"op": "add_account", "id": "e", "person": "me", "program": "europcar-privilege", "nickname": "E", "unit": "points"}])
        self.assertEqual(pg.progress(led, CATALOG, TODAY)["items"][0]["left"], ["status"])
        apply(led, [says("account:e", "status_tier", "Elite")])
        self.assertEqual(pg.progress(led, CATALOG, TODAY)["items"][0]["left"], [])


if __name__ == "__main__":
    unittest.main()


class PointSources(Folder):
    """A total is not a source: points whose source nobody read are never shown as spending."""
    MR = [{"op": "add_inventory", "id": "mr", "kind": "program", "label": "Membership Rewards", "person": "me"},
          {"op": "add_account", "id": "mr", "person": "me", "program": "amex-membership-rewards", "nickname": "Membership Rewards", "unit": "points"}]

    def total(self, field, value, note=None):
        return {**says("account:mr", field, value), "source": {"kind": "program_page", "name": "Amex"}, **({"note": note} if note else {})}

    def flow(self, led):
        return {(y, s): n for y, s, _, n in pf.flow(led, TODAY)["rows"]}

    def test_a_total_is_refused_as_spending(self):
        led = ledger(self.MR)
        for note in (None, "Total points earned in 2026", "Points earned", "Membership Rewards points 2026: 50,000", "Points earned so far"):
            with self.assertRaisesRegex(fl.LedgerError, "earned_2026_total", msg=str(note)):
                apply(led, [self.total("earned_2026_personal_spend", 50000, note)])
        with self.assertRaisesRegex(fl.LedgerError, "Sign-up bonus"):
            apply(led, [self.total("earned_2026_personal_spend", 50000, "Welcome bonus")])
        apply(led, [self.total("earned_2026_personal_spend", 30000, "Points from card purchases"), self.total("earned_2026_signup_bonus", 15000, "Welcome offer")])
        self.assertEqual(self.flow(led), {(2026, "personal_spend"): 30000, (2026, "signup_bonus"): 15000})

    def test_what_no_source_explains_is_named(self):
        led = ledger(self.MR, [self.total("earned_2026_total", 50000)])
        self.assertEqual(self.flow(led), {(2026, "unknown"): 50000})
        apply(led, [self.total("earned_2026_personal_spend", 30000, "Purchases")])
        self.assertEqual(self.flow(led), {(2026, "personal_spend"): 30000, (2026, "unknown"): 20000})
        self.assertEqual(pf.flow(led, TODAY)["without"], [{"account": "mr", "year": 2026}])
        missing = report.build(json.loads(json.dumps(led)), TODAY)["page"]["missing"]
        self.assertEqual([m["find"] for m in missing if m["id"] == "source:mr:2026"], ["sources"])  # looked up before the person is asked
        page = report_page.render(report.build(json.loads(json.dumps(led)), TODAY)["page"])
        self.assertIn("Source not read", page)

    def test_an_older_ledger_with_one_source_for_everything_is_not_believed(self):
        led = ledger(self.MR, [self.total("earned_2026_personal_spend", 50000, "Purchases")])
        for o in led["observations"]:
            o.pop("note", None)
        self.assertEqual(self.flow(led), {(2026, "unknown"): 50000})

    def test_a_total_that_stands_as_a_row_is_no_spending(self):
        for text in ("Total points earned on card 2026", "Points earned in 2026 with your card", "Card points year to date"):
            self.assertEqual(pf.classify(text, bank=True), "unknown", text)
        for text, source in (("Points earned on purchases", "personal_spend"), ("2X Points on All Transactions", "personal_spend"), ("Monthly welcome bonus", "signup_bonus")):
            self.assertEqual(pf.classify(text, bank=True), source, text)
        self.assertIsNone(pf.classify("Opening balance", bank=True))

    def test_a_new_card_without_a_welcome_bonus_is_looked_into(self):
        led = ledger(self.MR, card("amex-local", opened_on="2026-02-01"), [self.total("earned_2026_personal_spend", 30000, "Purchases")])
        found = lambda: [m["id"] for m in report.build(json.loads(json.dumps(led)), TODAY)["page"]["missing"] if m.get("find") == "welcome"]  # noqa: E731
        self.assertEqual(found(), ["welcome:amex-local"])
        apply(led, [self.total("earned_2026_signup_bonus", 12000, "Welcome bonus, monthly")])
        self.assertEqual(found(), [])

    def test_a_history_is_not_left_out_without_a_reason(self):
        led = ledger(self.MR)
        skip = {**says("inventory:mr", "skip", ["history"]), "source": {"kind": "calculation"}}
        with self.assertRaisesRegex(fl.LedgerError, "person's word"):
            apply(led, [skip])
        apply(led, [{**skip, "note": "the site shows no history"}])
        self.assertIn("history (the site shows no history)", pg.left_out_line(pg.progress(led, CATALOG, TODAY)))

    def test_values_in_dollars_say_so_in_a_report_of_another_currency(self):
        led = ledger(self.MR, [self.total("earned_2026_total", 50000), {**BALANCE_FROM_PAGE, "subject": "account:mr"}])
        for money, sign in (("USD", ">$"), ("CAD", ">US$")):
            led["_meta"]["setup"]["report_currency"] = money
            self.assertIn(f"<span>Total value</span><strong{sign}", report_page.render(report.build(json.loads(json.dumps(led)), TODAY)["page"]))
