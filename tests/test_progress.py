"""The way to the full report: what is read, what is left, the next step (0.2.4).
python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shared" / "lib"))
import balances  # noqa: E402
import fpcollect as fc  # noqa: E402
import fpfacts as ff  # noqa: E402
import fpledger as fl  # noqa: E402
import ledger as cli  # noqa: E402
import progress as pg  # noqa: E402
import report_page  # noqa: E402
import report  # noqa: E402

CATALOG = ff.load_catalog(ROOT / "shared" / "facts")
HYATT_INV = {"op": "add_inventory", "id": "hyatt", "kind": "program", "label": "World of Hyatt", "person": "me"}
HYATT_ACC = {"op": "add_account", "id": "hyatt", "person": "me", "program": "world-of-hyatt",
             "nickname": "World of Hyatt", "unit": "points"}
HYATT_SRC = {"op": "add_source", "id": "hyatt-site", "kind": "program", "name": "World of Hyatt",
             "hosts": ["www.hyatt.com"],
             "accounts": [{"id": "woh", "label": "World of Hyatt", "person": "me", "unit": "points",
                           "inventory": "hyatt"}]}
BALANCE_FROM_PAGE = {"op": "observe", "subject": "account:hyatt", "field": "balance", "value": 52310,
                     "unit": "points", "source": {"kind": "program_page", "name": "Hyatt Account Overview"},
                     "as_of": "2026-12-09", "confidence": "confirmed"}
STATUS = {"op": "observe", "subject": "account:hyatt", "field": "status_tier", "value": "Member",
          "source": {"kind": "program_page", "name": "Hyatt"}, "as_of": "2026-12-09", "confidence": "confirmed"}


def apply(led, batch):
    fl.apply_batch(led, batch, fl.preview_batch(led, batch)[0])
    return led


def ledger(*batches, history_from="2025-01-01"):
    led = fl.new_ledger("Rad", storage="folder")
    if history_from:
        apply(led, [{"op": "set_setup", "key": "history_from", "value": history_from}])
    else:  # a ledger from 0.2.3 or earlier, made before the default date
        del led["_meta"]["setup"]["history_from"]
    for b in batches:
        apply(led, b)
    return led


def activity_read(state="complete", covered=("2025-01-01", "2026-12-09"), rows=None, source="hyatt-site",
                  account="woh"):
    rd = {"source": source, "account": account, "section": "activity", "read_id": f"{source}-act-{state}",
          "requested": ["2025-01-01", "2026-12-09"], "covered": list(covered) if covered else None, "state": state,
          "read_at": "2026-12-09T10:00:00Z", "unit": "points",
          "rows": rows if rows is not None else [
              {"date": "2026-10-05", "amount": 5000, "description": "Stay", "status": "posted",
               "evidence": {"text": "Oct 5 Stay +5,000", "where": "Activity", "method": "text"}}]}
    if state == "complete":
        rd.update(terminal="earliest row is before the requested start", continuity="running balance chains")
    elif state == "partial":
        rd["stop_reason"] = "the site shows only 12 months"
    return rd


def awards_read(source="hyatt-site", account="woh"):
    return {"source": source, "account": account, "section": "certificates", "read_id": f"{source}-awards",
            "requested": ["2026-12-09", "2026-12-09"], "covered": ["2026-12-09", "2026-12-09"],
            "state": "complete", "terminal": "My Awards lists 2 awards", "continuity": "2 shown, 2 recorded",
            "read_at": "2026-12-09T10:05:00Z", "rows": []}


def plan(led, *reads):
    batch, _ = fc.plan_reads(led, list(reads))
    return apply(led, batch)


CERTS = [{"op": "add_certificate", "id": "hy-fn-1", "account": "hyatt", "type": "Free night (Cat 1-4)",
          "expires_on": "2027-03-01"},
         {"op": "add_certificate", "id": "hy-su-1", "account": "hyatt", "type": "Suite upgrade",
          "expires_on": "2027-02-01"}]


class WayToTheReport(unittest.TestCase):

    def test_a_new_ledger_has_the_default_history_date(self):
        led = fl.new_ledger("Rad", storage="folder")
        self.assertEqual(led["_meta"]["setup"]["history_from"], pg.default_history_from())
        self.assertEqual(pg.default_history_from(pg._dt.date(2026, 12, 11)), "2025-01-01")
        from zoneinfo import ZoneInfo
        for tz in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):  # a day apart: the person's own year counts
            year = pg._dt.datetime.now(ZoneInfo(tz)).year
            self.assertEqual(fl.default_history_from(timezone=tz), f"{year - 1}-01-01")

    def test_an_old_ledger_without_the_date_gets_the_default_first(self):
        p = pg.progress(ledger([HYATT_INV, HYATT_ACC], history_from=None), CATALOG, today=pg._dt.date(2026, 12, 11))
        self.assertEqual(p["next"]["step"], "history_from")
        self.assertIn('"value":"2025-01-01"', p["next"]["do"])

    def test_empty_inventory_is_filled_by_looking_first_not_by_asking(self):
        n = pg.progress(ledger(), CATALOG)["next"]
        self.assertEqual((n["step"], n["waits_for"]), ("inventory", None))
        self.assertNotIn("say", n)
        self.assertIn("email-senders.md", n["do"])
        self.assertIn("not in a finance app", n["do"])
        self.assertIn("Which loyalty programs", n["ask_instead"])

    def test_a_bank_known_from_email_leads_to_its_page_until_its_cards_are_listed(self):
        cat = ff.load_catalog()
        led = ledger([{"op": "add_inventory", "id": "bofa", "kind": "bank", "label": "Bank of America", "person": "me",
                       "found_by": "email"}])
        n = pg.progress(led, cat)["next"]
        self.assertEqual((n["step"], n["item"], n["parts"], n["site"]), ("read", "bofa", ["cards"], "www.bankofamerica.com"))
        shown = {"op": "observe", "subject": "inventory:bofa", "field": "cards", "value": [],
                 "source": {"kind": "issuer_page"}, "as_of": "2026-12-26", "confidence": "confirmed"}
        with self.assertRaises(fl.LedgerError):
            apply(led, [{**shown, "value": "none"}])
        apply(led, [shown])
        self.assertEqual(pg.progress(led, cat)["left"], [])
        # Its sign-in is shared with the bank's own points program, and an unknown bank asks the person for its address.
        led = ledger([{"op": "add_inventory", "id": "chase", "kind": "bank", "label": "Chase", "person": "me"},
                      {"op": "add_inventory", "id": "ur", "kind": "program", "label": "Chase UR", "person": "me"},
                      {"op": "add_account", "id": "ur", "person": "me", "program": "chase-ultimate-rewards", "nickname": "UR",
                       "unit": "points"},
                      {"op": "add_inventory", "id": "wells", "kind": "bank", "label": "Wells Fargo", "person": "me"}])
        n = pg.progress(led, cat)["next"]
        self.assertEqual((n["site"], n["same_visit"]), ("www.chase.com", ["ur"]))
        self.assertIsNone(pg._site(led["inventory"][2], None, None, cat))

    def test_the_next_sign_in_names_the_site_to_open(self):
        import fpfacts as ff
        cat = ff.load_catalog()
        n = pg.progress(ledger([HYATT_INV, HYATT_ACC]), cat)["next"]
        self.assertEqual(n["site"], "www.hyatt.com")
        self.assertIn("https://www.hyatt.com", n["do"])
        for ref, host in (("amex-gold", "www.americanexpress.com"), ("chase-ihg-premier", "www.chase.com"),
                          ("bofa-atmos-summit", "www.bankofamerica.com"), ("bilt-palladium", "www.bilt.com")):
            self.assertEqual(pg._site({"kind": "card"}, {"catalog_ref": ref}, None, cat), host)
        self.assertIsNone(pg._site({"kind": "card"}, {}, None, cat))

    def test_a_balance_from_a_page_is_not_a_read_of_the_program(self):
        """The 9 Dec ChatGPT ledger: Hyatt's balance and status only; history and awards were never read."""
        p = pg.progress(ledger([HYATT_INV, HYATT_ACC, BALANCE_FROM_PAGE]), CATALOG)
        hy = p["items"][0]
        self.assertEqual(hy["parts"]["balance"]["state"], "read")
        self.assertEqual(hy["left"], ["history", "awards", "status"])
        self.assertEqual((p["next"]["step"], p["next"]["item"], p["next"]["parts"]), ("read", "hyatt",
                                                                                      ["history", "awards", "status"]))
        self.assertEqual(pg.not_read_line(p), "World of Hyatt: history, awards, status")

    def test_balance_history_and_awards_read_lead_to_the_report(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC, BALANCE_FROM_PAGE, STATUS])
        plan(led, activity_read(), awards_read())
        apply(led, CERTS)
        p = pg.progress(led, CATALOG)
        self.assertEqual(p["items"][0]["left"], [])
        self.assertEqual(p["items"][0]["parts"]["awards"], {"state": "read", "count": 2,
                                                            "read_at": "2026-12-09T10:05:00Z"})
        self.assertEqual(p["next"]["step"], "report")
        self.assertEqual((p["read"], p["total"]), (1, 1))

    def test_history_must_reach_back_to_the_chosen_date(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC], history_from="2024-01-01")
        plan(led, activity_read())
        self.assertEqual(pg.progress(led, CATALOG)["items"][0]["parts"]["history"]["state"], "partly")

    def test_a_site_that_shows_only_part_is_named_but_does_not_block_the_report(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC, BALANCE_FROM_PAGE, STATUS])
        plan(led, activity_read(covered=("2025-12-09", "2026-12-09")), awards_read())
        p = pg.progress(led, CATALOG)
        self.assertEqual(p["items"][0]["parts"]["history"]["why"], "complete only from 2025-12-09 to 2026-12-09")
        self.assertEqual(p["next"]["step"], "report")
        self.assertIn("World of Hyatt (history)", p["next"]["do"])
        self.assertIn("(programs: World of Hyatt; cards: none)", p["next"]["do"])

    def test_a_history_left_after_two_pages_is_still_to_read(self):
        """A run in ChatGPT read two pages, saved them as partial, and was led to the report."""
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC, BALANCE_FROM_PAGE, STATUS])
        first = activity_read(state="partial", covered=None)
        first["stop_reason"] = "Only the first two pages of activity were read"
        plan(led, first, awards_read())
        p = pg.progress(led, CATALOG)
        self.assertEqual((p["next"]["step"], p["next"]["parts"]), ("read", ["history"]))
        self.assertIn("Only the first two pages", p["next"]["do"])
        self.assertIn("back to 2025-01-01", p["next"]["do"])
        self.assertEqual(pg.not_read_line(p), "World of Hyatt: history (read only in part)")
        again = activity_read()
        again["read_at"] = "2026-12-09T11:00:00Z"
        plan(led, again)
        self.assertEqual(pg.progress(led, CATALOG)["next"]["step"], "report")
        self.assertEqual(len(led["records"]), 1)

    def test_a_history_never_asked_back_to_the_date_is_still_to_read(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC, BALANCE_FROM_PAGE, STATUS])
        rd = activity_read(covered=("2026-10-01", "2026-12-09"))
        rd["requested"] = ["2026-10-01", "2026-12-09"]
        plan(led, rd, awards_read())
        self.assertEqual(pg.progress(led, CATALOG)["next"]["parts"], ["history"])

    def _history_after(self, *reads, sources=(HYATT_SRC,)):
        led = ledger([HYATT_INV, HYATT_ACC, *sources, BALANCE_FROM_PAGE, STATUS])
        for n, (over, at) in enumerate(reads):
            rd = activity_read(covered=None, rows=[])
            rd.update(over, read_at=f"{at}T10:00:00Z", read_id=f"r{n}")
            plan(led, rd)
        return pg.progress(led, CATALOG)["items"][0]["parts"]["history"]

    def test_a_site_that_ended_earlier_is_not_read_again_after_a_narrow_read(self):
        h = self._history_after(
            ({"requested": ["2026-01-01", "2026-12-01"], "covered": ["2026-01-01", "2026-12-01"]}, "2026-12-01"),
            ({"covered": ["2026-02-01", "2026-12-09"]}, "2026-12-09"))
        self.assertEqual((h["state"], h.get("unfinished")), ("partly", None))

    def test_a_refresh_that_stopped_early_is_finished_first(self):
        site_end = ({"requested": ["2025-01-01", "2026-12-01"], "covered": ["2025-12-01", "2026-12-01"]},
                    "2026-12-01")
        stopped = ({"state": "partial", "stop_reason": "the browser was taken"}, "2026-12-05")
        self.assertTrue(self._history_after(site_end, stopped).get("unfinished"))
        refreshed = ({"requested": ["2026-10-10", "2026-12-09"], "covered": ["2026-10-10", "2026-12-09"]},
                     "2026-12-09")
        self.assertIsNone(self._history_after(site_end, stopped, refreshed).get("unfinished"))

    def test_a_full_read_does_not_hide_a_refresh_that_stopped_early(self):
        h = self._history_after(({"covered": ["2025-01-01", "2026-12-09"]}, "2026-12-09"),
                                ({"state": "partial", "stop_reason": "the browser was taken"}, "2026-12-10"))
        self.assertTrue(h.get("unfinished"))
        self.assertIn("the read of 2026-12-10: the browser was taken", h["why"])

    def test_a_read_completed_under_the_same_time_is_the_latest(self):
        h = self._history_after(({"state": "partial", "stop_reason": "two pages read"}, "2026-12-09"),
                                ({"covered": ["2025-01-01", "2026-12-09"]}, "2026-12-09"))
        self.assertEqual(h["state"], "read")

    def test_an_end_without_a_proven_interval_is_still_an_end(self):
        old = ({"requested": ["2025-01-01", "2025-06-30"], "covered": ["2025-01-01", "2025-06-30"]}, "2025-06-30")
        end = ({"state": "ends_unreconciled", "stop_reason": "rows do not sum to the balance"}, "2026-12-09")
        self.assertEqual(self._history_after(old, end).get("unfinished"), None)

    def test_an_aggregator_does_not_stand_in_for_the_site(self):
        aw = {"op": "add_source", "id": "aw", "kind": "aggregator", "name": "AwardWallet", "hosts": ["awardwallet.com"],
              "accounts": [{"id": "aw-hy", "label": "Hyatt", "person": "me", "unit": "points", "inventory": "hyatt"}]}
        led = ledger([HYATT_INV, HYATT_ACC, aw])
        plan(led, activity_read(source="aw", account="aw-hy"))
        self.assertIn("history", pg.progress(led, CATALOG)["items"][0]["left"])

    def test_a_read_that_names_no_inventory_item_does_not_count(self):
        src = json.loads(json.dumps(HYATT_SRC))
        del src["accounts"][0]["inventory"]
        led = ledger([HYATT_INV, HYATT_ACC, src])
        plan(led, activity_read())
        self.assertIn("history", pg.progress(led, CATALOG)["items"][0]["left"])

    def test_card_credits_from_the_issuer_page(self):
        gold = [{"op": "add_inventory", "id": "gold", "kind": "card", "label": "Amex Gold", "person": "me"},
                {"op": "add_card", "id": "gold", "person": "me", "nickname": "Amex Gold", "catalog_ref": "amex-gold"},
                {"op": "add_inventory", "id": "local", "kind": "card", "label": "Local card", "person": "me"},
                {"op": "add_card", "id": "local", "person": "me", "nickname": "Local card"}]
        led = ledger(gold)
        p = pg.progress(led, CATALOG)
        self.assertEqual([(i["id"], i["left"]) for i in p["items"]], [("gold", ["credits", "transactions"]), ("local", ["transactions"])])
        self.assertEqual(p["next"]["programs"], ["amex-membership-rewards", "hertz-gold"])  # its points and its status are not on the list
        apply(led, [{"op": "observe", "subject": "benefit:gold/dining-credit/2026-12", "field": "used_amount",
                     "value": 10, "source": {"kind": "issuer_page"}, "as_of": "2026-12-09",
                     "confidence": "confirmed"}])
        p = pg.progress(led, CATALOG)
        self.assertEqual(p["items"][0]["parts"]["credits"], {"state": "not_read", "count": 1})  # one credit only
        amex = {"op": "add_source", "id": "amex", "kind": "bank_card", "name": "American Express",
                "hosts": ["global.americanexpress.com"],
                "accounts": [{"id": "gold", "label": "Gold", "person": "me", "unit": "USD", "inventory": "gold"}]}
        apply(led, [amex])
        plan(led, {"source": "amex", "account": "gold", "section": "benefits", "read_id": "amex-benefits",
                   "requested": ["2026-12-09", "2026-12-09"], "covered": ["2026-12-09", "2026-12-09"],
                   "state": "complete", "terminal": "Benefits lists 4 credits", "continuity": "4 shown, 4 recorded",
                   "read_at": "2026-12-09T11:00:00Z", "rows": []})
        p = pg.progress(led, CATALOG)
        self.assertEqual(p["items"][0]["parts"]["credits"]["via"], "issuer_page")
        self.assertEqual([i["left"] for i in p["items"]], [["transactions"], ["transactions"]])

    def test_report_opens_with_what_is_not_read(self):
        led = ledger([HYATT_INV, HYATT_ACC, BALANCE_FROM_PAGE])
        import datetime as dt
        r = report.build(led, dt.date(2026, 12, 11), facts_dir=ROOT / "shared" / "facts")
        md = report.to_markdown(r)
        self.assertIn("**Not read yet:** World of Hyatt: history, awards, status. The numbers below may be incomplete.", md)
        self.assertLess(md.index("Not read yet"), md.index("## Balances"))
        self.assertIn("| World of Hyatt | as of 2026-12-09 | not read | not read | not read |  |  |", md)
        page = report_page.render(r["page"], report.not_read(r))
        self.assertIn("Not read yet: World of Hyatt: history, awards, status. The numbers may be incomplete.", page)


class ReviewCases(unittest.TestCase):
    """Cases from the Codex review of 0.2.4."""

    def test_a_history_that_stopped_long_before_the_read_is_only_partly_read(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC])
        plan(led, activity_read(covered=("2025-01-01", "2025-01-31"), rows=[]))
        h = pg.progress(led, CATALOG)["items"][0]["parts"]["history"]
        self.assertEqual((h["state"], h["why"]), ("partly", "complete only from 2025-01-01 to 2025-01-31"))

    def test_awards_recorded_without_reading_the_awards_page_are_not_a_read(self):
        p = pg.progress(ledger([HYATT_INV, HYATT_ACC], CERTS), CATALOG)
        self.assertEqual(p["items"][0]["parts"]["awards"], {"state": "not_read", "count": 2})

    def test_an_allowance_alone_is_not_a_read_of_credits(self):
        led = ledger([{"op": "add_inventory", "id": "gold", "kind": "card", "label": "Amex Gold", "person": "me"},
                      {"op": "add_card", "id": "gold", "person": "me", "nickname": "Gold", "catalog_ref": "amex-gold"},
                      {"op": "observe", "subject": "benefit:gold/dining-credit/2026-12", "field": "allowance",
                       "value": 10, "source": {"kind": "issuer_page"}, "as_of": "2026-12-09",
                       "confidence": "confirmed"}])
        self.assertEqual(pg.progress(led, CATALOG)["items"][0]["left"], ["credits", "transactions"])

    def test_an_old_source_is_linked_once_and_then_counts(self):
        src = json.loads(json.dumps(HYATT_SRC))
        del src["accounts"][0]["inventory"]
        led = ledger([HYATT_INV, HYATT_ACC, src])
        plan(led, activity_read())
        self.assertIn("history", pg.progress(led, CATALOG)["items"][0]["left"])
        link = {"op": "link_inventory", "source": "hyatt-site", "account": "woh", "inventory": "hyatt"}
        apply(led, [link])
        self.assertNotIn("history", pg.progress(led, CATALOG)["items"][0]["left"])
        with self.assertRaises(fl.LedgerError):
            apply(led, [link])

    def test_a_partners_account_does_not_count_for_the_owners_program(self):
        partner = {"op": "add_person", "id": "p2", "name": "Anna", "consent": {"given": True, "on": "2026-12-01"}}
        src = json.loads(json.dumps(HYATT_SRC))
        src["accounts"][0]["person"] = "p2"
        led = ledger([partner, HYATT_INV, HYATT_ACC])
        with self.assertRaises(fl.LedgerError):
            apply(led, [src])

    def test_a_failed_later_read_is_not_hidden_by_an_old_complete_one(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC])
        old = activity_read(covered=("2025-01-01", "2025-01-31"), rows=[])
        old["read_at"] = "2025-02-01T10:00:00Z"
        new = activity_read(state="unavailable", covered=None, rows=[])
        new["read_id"], new["stop_reason"] = "late", "sign-in expired"
        plan(led, old)
        self.assertEqual(pg.progress(led, CATALOG)["items"][0]["parts"]["history"]["state"], "read")
        plan(led, new)
        h = pg.progress(led, CATALOG)["items"][0]["parts"]["history"]
        self.assertEqual(h["state"], "partly")
        self.assertIn("sign-in expired", h["why"])

    def test_a_partners_account_linked_by_an_older_version_does_not_count(self):
        partner = {"op": "add_person", "id": "p2", "name": "Anna", "consent": {"given": True, "on": "2026-12-01"}}
        led = ledger([partner, HYATT_INV, HYATT_ACC, json.loads(json.dumps(HYATT_SRC))])
        plan(led, activity_read())
        led["sources"][0]["accounts"][0]["person"] = "p2"  # as 0.2.3 could have written it
        p = pg.progress(led, CATALOG)
        self.assertIn("history", p["items"][0]["left"])
        self.assertIn("belongs to p2 but is linked to World of Hyatt", p["conflicts"][0])

    def test_a_partners_card_site_added_in_one_batch_is_refused(self):
        partner = {"op": "add_person", "id": "p2", "name": "Anna", "consent": {"given": True, "on": "2026-12-01"}}
        led = ledger([partner])
        batch = [{"op": "add_inventory", "id": "gold", "kind": "card", "label": "Amex Gold", "person": "me"},
                 {"op": "add_card", "id": "gold", "person": "me", "nickname": "Gold", "catalog_ref": "amex-gold"},
                 {"op": "add_source", "id": "amex", "kind": "bank_card", "name": "American Express",
                  "hosts": ["global.americanexpress.com"],
                  "accounts": [{"id": "a", "label": "Gold", "person": "p2", "unit": "USD", "inventory": "gold"}]}]
        with self.assertRaises(fl.LedgerError):
            apply(led, batch)

    def test_two_links_of_one_account_in_one_batch_are_refused(self):
        src = json.loads(json.dumps(HYATT_SRC))
        del src["accounts"][0]["inventory"]
        led = ledger([HYATT_INV, HYATT_ACC, src])
        link = {"op": "link_inventory", "source": "hyatt-site", "account": "woh", "inventory": "hyatt"}
        with self.assertRaises(fl.LedgerError):
            apply(led, [link, dict(link)])

    def test_a_failed_later_card_read_is_not_hidden(self):
        gold = [{"op": "add_inventory", "id": "gold", "kind": "card", "label": "Amex Gold", "person": "me"},
                {"op": "add_card", "id": "gold", "person": "me", "nickname": "Gold", "catalog_ref": "amex-gold"},
                {"op": "add_source", "id": "amex", "kind": "bank_card", "name": "American Express",
                 "hosts": ["global.americanexpress.com"],
                 "accounts": [{"id": "g", "label": "Gold", "person": "me", "unit": "USD", "inventory": "gold"}]}]
        led = ledger(gold)
        old = activity_read(source="amex", account="g", covered=("2025-01-01", "2025-01-31"), rows=[])
        old["read_at"] = "2025-02-01T10:00:00Z"
        plan(led, old)
        self.assertEqual(pg.progress(led, CATALOG)["items"][0]["parts"]["credits"]["state"], "read")
        new = activity_read(state="unavailable", covered=None, rows=[], source="amex", account="g")
        new["read_id"], new["stop_reason"] = "late", "sign-in expired"
        plan(led, new)
        c = pg.progress(led, CATALOG)["items"][0]["parts"]["credits"]
        self.assertEqual((c["state"], c["why"]), ("partly", "sign-in expired"))

    def test_history_from_must_be_a_date(self):
        with self.assertRaises(fl.LedgerError):
            ledger([{"op": "set_setup", "key": "history_from", "value": 2024}], history_from=None)


class Balances(unittest.TestCase):

    def test_a_program_site_is_not_an_input_of_balances(self):
        led = ledger([HYATT_INV, HYATT_ACC])
        with self.assertRaises(SystemExit) as e:
            balances.propose(led, {"contract": "finerd-points/balances@1", "source": {"app": "page"},
                                   "balances": [{"program": "World of Hyatt", "amount": 1, "unit": "points",
                                                 "as_of": "2026-12-09", "kind": "program_page"}]})
        self.assertIn("collect", str(e.exception))


class Writer(unittest.TestCase):

    def test_the_app_is_found_from_its_own_variables(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CODEX_"))}
        with mock.patch.dict(os.environ, clean, clear=True):
            self.assertEqual(cli.detect_writer(), "other")
        with mock.patch.dict(os.environ, {**clean, "CODEX_SANDBOX": "seatbelt"}, clear=True):
            self.assertEqual(cli.detect_writer(), "chatgpt")
        with mock.patch.dict(os.environ, {**clean, "CLAUDECODE": "1"}, clear=True):
            self.assertEqual(cli.detect_writer(), "claude-code")


class CommandLine(unittest.TestCase):

    def _cli(self, *args, env=None):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CODEX_"))}
        e.update(env or {})
        p = subprocess.run([sys.executable, str(ROOT / "shared" / "lib" / "ledger.py"), *args], capture_output=True,
                           text=True, env=e)
        return p.returncode, (json.loads(p.stdout) if p.stdout.strip().startswith("{") else p.stdout)

    def _apply(self, folder, batch, work):
        bf = work / f"b{len(list(work.iterdir()))}.json"
        bf.write_text(json.dumps(batch))
        code, prev = self._cli("preview", "--folder", folder, "--batch", str(bf), "--json")
        self.assertEqual(code, 0, prev)
        code, res = self._cli("apply", "--folder", folder, "--batch", str(bf), "--confirm", prev["hash"],
                              env={"CODEX_SANDBOX": "seatbelt"})
        self.assertEqual(code, 0, res)
        return res

    def test_setup_sets_the_default_date_and_every_write_names_the_next_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = str(Path(tmp) / "finerd points")
            work = Path(tmp) / "w"
            work.mkdir()
            code, res = self._cli("setup", "--folder", folder, "--name", "Rad", env={"CODEX_SANDBOX": "seatbelt"})
            self.assertEqual(code, 0, res)
            self.assertEqual(res["setup_record"]["history_from"], pg.default_history_from())
            res = self._apply(folder, [HYATT_INV, HYATT_ACC], work)
            self.assertEqual(res["progress"]["next"]["parts"], ["balance", "history", "awards", "status"])
            rf = work / "read.json"
            src = json.loads(json.dumps(HYATT_SRC))
            del src["accounts"][0]["inventory"]
            rd = activity_read()
            rd["source_op"] = src
            rf.write_text(json.dumps({**rd, "state": "partial", "covered": None, "stop_reason": "two pages read"}))
            code, res = self._cli("plan-read", "--folder", folder, "--read", str(rf), "--out", str(work / "o.json"))
            self.assertEqual(code, 0, res)
            self.assertIn("Go on reading now", res["unfinished"])
            rf.write_text(json.dumps(rd))
            code, res = self._cli("plan-read", "--folder", folder, "--read", str(rf), "--out", str(work / "o.json"))
            self.assertEqual(code, 0, res)
            self.assertIn("hyatt", res["warning"])
            code, prog = self._cli("progress", "--folder", folder)
            self.assertEqual((code, prog["next"]["item"]), (0, "hyatt"))
            led = json.loads((Path(folder) / "ledger.json").read_text())
            self.assertEqual({c["writer"] for c in led["commits"]}, {"chatgpt"})


if __name__ == "__main__":
    unittest.main()
