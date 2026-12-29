"""Two people, two computers: the file one sends holds points and benefits only, and adding it counts nothing twice.
Everybody and everything here is made up. python3 -m unittest discover -s tests"""
import contextlib
import datetime as dt
import html
import io
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_progress import CATALOG, HYATT_ACC, HYATT_INV, activity_read, apply, awards_read, ledger, plan  # noqa: E402
from test_way_to_report import HYATT, Folder, card, says  # noqa: E402
import cardstore as cs  # noqa: E402
import fpledger as fl  # noqa: E402
import partner  # noqa: E402
import points_flow as pf  # noqa: E402
import progress as pg  # noqa: E402
import report  # noqa: E402
import report_page  # noqa: E402

TODAY = dt.date(2026, 12, 9)
SHOPS = [("2025-01-04", "CORNER GROCERY 8841", "-61.17"), ("2026-02-11", "SMITH DENTAL OFFICE", "-412.35"), ("2026-03-02", "HOTEL ZEBRA LISBON", "-733.90"),
         ("2026-03-09", "RESY CREDIT", "50.00"), ("2026-05-20", "EXAMPLE PHARMACY", "-18.44"), ("2026-06-01", "ANNUAL MEMBERSHIP FEE", "-325.00")]


def trip(tid, person="me", **more):
    return {"op": "add_redemption", "id": tid, "person": person, "program": "world-of-hyatt", "booked_on": "2026-04-02", "points": 30000, "fees": 0, "status": "booked", "currency": "USD",
            "kind": "hotel", "description": "Sample Bay", "purpose": "rest", "nights": 2, "starts_on": "2026-07-01", "ends_on": "2026-07-03", "normalized": 640, "fallback": 500,
            "price_source": "looked_up", **more}


def bought(cid, person, amount=420.0, date="2026-05-05", **more):
    return {"op": "add_cost", "id": cid, "date": date, "kind": "points_purchase", "amount": amount, "currency": "USD", "program": "world-of-hyatt", "person": person, **more}


FOUND = {"op": "add_person", "id": "p2", "name": "Bea", "consent": {"given": False, "found_in": ["email"]}}


class TwoPeople(Folder):

    def bea(self, *more):
        """Player 2's own ledger, on Player 2's own computer: Bea travels with Adam and pays with a gold card."""
        led = ledger(HYATT, card("gold", "amex-gold", opened_on="2024-06-01", last4="4417"), [
            {"op": "add_person", "id": "adam", "name": "Adam", "consent": {"given": False, "found_in": ["email"]}},
            {"op": "add_certificate", "id": "night", "account": "hyatt", "type": "Free night (Cat 1-4)", "expires_on": "2027-03-01", "note": "from card 4417"},
            {"op": "add_certificate", "id": "old", "account": "hyatt", "type": "Free night (Cat 1-4)", "expires_on": "2026-03-01"},
            trip("bay", description="Sample Bay with Adam", note="Paid the bar with card 4417", price_note="Seen next to HOTEL ZEBRA"),
            trip("city", booked_on="2026-08-01", points=0, certificates=1, nights=1, description="HOTEL ZEBRA LISBON", starts_on="2026-09-01", ends_on="2026-09-02"),
            trip("adams", person="adam", points=11111),
            bought("buy", "me"), {"op": "add_cost", "id": "fee", "date": "2026-06-01", "kind": "annual_fee", "amount": 325.0, "currency": "USD", "card": "gold", "person": "me",
                                  "description": "ANNUAL MEMBERSHIP FEE"},
            {"op": "add_cost", "id": "app", "date": "2026-06-02", "kind": "tool", "amount": 9.99, "currency": "USD", "description": "AWARD SEARCH APP"},
            says("account:hyatt", "qualifying_nights_2026", 14), says("account:hyatt", "card_note", "member since the wedding"),
            says("benefit:gold/dunkin-credit/2026-05", "missed_purchase", "CORNER GROCERY 8841"),
            {**says("paid_trip:z", "booking", {"kind": "hotel", "status": "taken", "name": "Hotel Zebra", "price": 733.9, "charges": ["2026-03-02 733.90"]})}], *more)
        led["_meta"]["setup"]["home"] = "ignored"
        self.archive(led, "gold", "2025-01-01", dt.date.today().isoformat(), SHOPS)
        return led

    def file(self, led, today=TODAY, unread=(), spending=None):
        view = json.loads(json.dumps(led))
        view, accounts, txns = report.inputs(view, cs.local_inputs(view, self.root / "ledger.json", []))
        self.txns = txns
        return partner.export(view, CATALOG, accounts, txns, today, unread, spending)

    def add(self, led, doc, txns=(), **more):
        ops, summary = partner.merge(led, doc, today=TODAY, txns=txns, **more)
        if ops:
            apply(led, ops)
        return ops, summary

    def test_both_players_points_are_one_row_and_an_unread_balance_is_named(self):
        doc = self.file(self.bea())
        led = ledger(HYATT, [{"op": "add_inventory", "id": "ihg", "kind": "program", "label": "IHG", "person": "me"},
                             {"op": "add_account", "id": "ihg", "person": "me", "program": "ihg-one-rewards", "nickname": "IHG", "unit": "points"}])
        self.add(led, doc, name="Bea")
        page = report.build(json.loads(json.dumps(led)), TODAY)["page"]
        self.assertEqual({(r["program"], r["person"]): r["amount"] for r in page["balances"]["rows"]}, {("world-of-hyatt", None): 104620})
        self.assertEqual([(p["person"], p["amount"]) for p in page["balances"]["rows"][0]["parts"]], [(None, 52310), ("Player 2", 52310)])
        self.assertEqual({(r["program"], r["person"]) for r in page["balances"]["unread"]}, {("ihg-one-rewards", None), ("amex-membership-rewards", "Player 2")})  # Bea's card earns there
        whole = report_page.Page(page)
        shown = whole.wallet(0)
        self.assertEqual((shown.count('title="Player 2">P2'), shown.count("not read</div>"), shown.count("whose points")), (1, 2, 1))
        split = next(i["html"] for i in whole.infos if "whose points" in i["title"])
        self.assertEqual((split.count("52,310"), "<td>Player 1</td>" in split, "<td>Player 2</td>" in split), (2, True, True))
        for view in whole.periods():  # one line for a row: what explains it stands behind the question mark
            for text in (shown, whole.cards(view, 0)):
                self.assertNotRegex(text, r'(?s)<th scope="row">(?:(?!</th>).)*<small|class="pwName">(?:(?!</div>).)*<small')
        read = next(i["html"] for i in whole.infos if i["title"].startswith("How balances"))
        self.assertEqual(read.count("World of Hyatt"), 2)  # each player's date
        only = ledger(HYATT)
        apply(only, [{"op": "void", "target": o["id"], "reason": "test"} for o in only["observations"] if o["subject"] == "account:hyatt" and o["field"] == "balance"])
        self.add(only, doc, name="Bea")
        held = report.build(only, TODAY)["page"]["balances"]
        self.assertEqual([(r["amount"], r["person"]) for r in held["rows"]], [(52310, "Player 2")])  # hers alone keeps the mark
        self.assertIn({"program": "world-of-hyatt", "person": "Player 1"}, held["unread"])

    def test_the_chart_counts_both_players_and_names_what_nobody_read(self):
        led = self.adam()
        self.add(led, self.file(self.bea()))
        page = report.build(json.loads(json.dumps(led)), TODAY)["page"]
        self.assertIn([2026, "amex-membership-rewards", "Player 2"], page["flowMissing"])  # Bea's gold card earns there, and the file has no such program
        self.assertNotIn([2026, "world-of-hyatt", None], page["flowMissing"])
        hers = next(a["id"] for a in led["accounts"] if a["person"] == "p2" and a["program"] == "world-of-hyatt")
        before = {(y, s, p): n for y, s, p, n in page["flow"]}
        apply(led, [{**says(f"account:{hers}", "earned_2026_personal_spend", 40000), "note": "Card spending"}, {**says(f"account:{hers}", "earned_2026_purchased", 7000), "note": "Points bought"}])
        page = report.build(json.loads(json.dumps(led)), TODAY)["page"]
        after = {(y, s, p): n for y, s, p, n in page["flow"]}
        self.assertEqual({k[1]: n - before.get(k, 0) for k, n in after.items() if n != before.get(k, 0)}, {"personal_spend": 40000, "purchased": 7000})  # one row for a program
        whole = report_page.Page(page)
        self.assertIn('class="ask"', whole.flow(2026, 0))
        said = next(i["html"] for i in whole.infos if i["title"] == "What this chart counts")
        self.assertRegex(said, r'Not in this chart</h4><p>.*Amex MR <abbr class="who" title="Player 2">P2')
        self.assertFalse([m for m in page["missing"] if m["kind"] in ("flow", "sources") and "Player 2" in m["text"]])

    def test_the_file_holds_no_transaction_shop_name_or_number(self):
        led = self.bea()
        doc = self.file(led)
        self.assertEqual(len(self.txns), len(SHOPS))
        page = partner.page(doc)
        for secret in [t["description"] for t in self.txns] + ["GROCERY", "DENTAL", "PHARMACY", "ZEBRA", "Zebra", "61.17", "412.35", "733.9", "18.44", "4417", "8841", "Adam", "Bea", "Rad",
                                                               "wedding", "11,111", "11111", "AWARD SEARCH", "9.99", led["ledger_id"]] + [t["id"] for t in self.txns]:
            self.assertNotIn(secret, page)
        spend = sum(t["amount"] for t in self.txns if t["kind"] == "purchase")
        numbers = {v for s in partner.SECTIONS for r in doc[s] for v in r.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        self.assertNotIn(round(spend, 2), numbers)
        self.assertEqual(numbers & {t["amount"] for t in self.txns}, {50.0, 325.0})  # the credit used and the annual fee
        self.assertFalse([k for k in json.dumps(doc) .split('"') if k in ("note", "price_note", "last4", "transactions", "charges", "finance_link", "merchant")])

    def test_what_is_in_the_file(self):
        doc = self.file(self.bea(), unread=["World of Hyatt: awards"])
        self.assertEqual([p["program"] for p in doc["programs"]], ["world-of-hyatt"])
        self.assertEqual({b["what"]: b["value"] for b in doc["balances"]}, {"balance": 52310, "qualifying_nights_2026": 14, "status_tier": "Member"})
        self.assertEqual([(a["type"], a["expires_on"]) for a in doc["awards"]], [("Free night (Cat 1-4)", "2027-03-01")])
        self.assertEqual([(t["points"], t["fallback"], t["description"]) for t in doc["trips"]], [(30000, 500, "Sample Bay with …"), (0, 500, "Hotel with World of Hyatt")])
        self.assertEqual([(c["amount"], c["date"]) for c in doc["bought_points"] + doc["annual_fees"]], [(420.0, "2026-05-05"), (325.0, "2026-06-01")])
        used = [(b["benefit"], b["period"], b["value"]) for b in doc["benefits"] if b["what"] == "used_amount" and b["value"]]
        self.assertEqual(used, [("resy-credit", "2026-H1", 50.0)])

    def test_the_page_is_the_file_and_shows_every_value(self):
        doc = self.file(self.bea())
        text = partner.page(doc)
        path = self.root / "sent.html"
        path.write_text(text, encoding="utf-8")
        self.assertEqual(partner.read(path), doc)
        tables = text.split("<details>")[0]
        for s in partner.SECTIONS:
            for r in doc[s]:
                for k, v in r.items():
                    if k not in ("ref", "account", "card") and not isinstance(v, bool):
                        self.assertIn(f"<td>{v:,}</td>" if isinstance(v, (int, float)) and k != "year" else f"<td>{v}</td>" if k == "year" else f"<td>{html.escape(v.replace('_', ' ') if k == 'what' else v)}</td>", tables)
        self.assertNotIn("<script", text)

    def test_the_rough_total_of_spending_is_in_the_file_only_after_a_yes(self):
        hers = self.bea()
        total = 412.35 + 733.9 + 18.44  # the purchases of 2026 in SHOPS, without the fee and the credit
        yes, no = self.file(hers, spending=True), self.file(hers, spending=False)
        said = {x["year"]: x for x in yes["spending"]}
        self.assertEqual((said[2026]["amount"], said[2026]["segment"], said[2026]["currency"]), (round(total / 100) * 100, "personal", "USD"))
        self.assertEqual((no["spending"], no["spending_shared"], self.file(hers)["spending"]), ([], False, []))
        self.assertIn("Left out, as you chose.", partner.page(no))
        sneaked = {**no, "spending": yes["spending"]}
        self.assertRaises(fl.LedgerError, partner.check, sneaked)

        def built(doc):
            led = self.adam()
            self.add(led, doc)
            self.assertEqual(self.add(led, doc)[0], [])  # the same file again
            page = report.build(led, TODAY)["page"]
            return page, report_page.Page(page), next(m["text"] for m in page["missing"] if m["kind"] == "file")
        page, shown, text = built(yes)
        self.assertEqual(shown.result(2026)["personal"], said[2026]["amount"])
        self.assertIn('All cards <abbr class="who" title="Player 2">P2', shown.results(2026))
        self.assertNotIn("opportunity cost", text)
        page, shown, text = built(no)
        self.assertEqual(shown.result(2026)["personal"], 0)
        self.assertIn("chose not to share", text)
        self.assertIn("Player 2: spending is not included", shown.results(2026))
        old = {k: v for k, v in no.items() if k not in partner.LATER}
        self.assertIn("It has no total of Player 2's spending", built(old)[2])

    def test_the_question_comes_before_the_file(self):
        led, out = self.bea(), self.root / "sent.html"
        (self.root / "ledger.json").write_text(json.dumps(led), encoding="utf-8")

        def run(*more):
            with contextlib.redirect_stdout(io.StringIO()) as said:
                partner.main(["export", "--folder", str(self.root), "--out", str(out), "--today", TODAY.isoformat(), *more])
            return json.loads(said.getvalue())
        self.assertEqual((len(run()["ask"]["options"]), out.exists()), (2, False))
        self.assertTrue(run("--spending", "yes")["in_the_file"]["spending"])
        self.assertFalse(run("--spending", "no")["in_the_file"]["spending"])

    def test_points_earned_by_source_travel_and_a_newer_file_replaces_them(self):
        hers = self.bea([{**says("account:hyatt", "earned_2026_personal_spend", 41000), "note": "Card spending"}, {**says("account:hyatt", "earned_2026_transfer_bonus", 3000), "note": "Transfer bonus"},
                         says("account:hyatt", "earned_2026_total", 45000)])
        doc = self.file(hers)
        self.assertEqual({x["source"]: x["points"] for x in doc["earned"] if x["year"] == 2026}, {"personal_spend": 41000, "transfer_bonus": 3000, "unknown": 1000})
        led = ledger(HYATT, [FOUND])
        before = {tuple(x[:3]): x[3] for x in report.build(json.loads(json.dumps(led)), TODAY)["page"]["flow"]}

        def more():
            now = {tuple(x[:3]): x[3] for x in report.build(json.loads(json.dumps(led)), TODAY)["page"]["flow"]}
            return {k[1]: n - before.get(k, 0) for k, n in now.items() if k[0] == 2026 and n != before.get(k, 0)}
        self.add(led, doc)
        self.assertEqual(more(), {"personal_spend": 41000, "transfer_bonus": 3000, "unknown": 1000})
        newer = {**doc, "made_on": "2026-12-10", "earned": [{**x, "points": 50000} for x in doc["earned"] if x["source"] == "personal_spend"]}
        self.add(led, newer)
        self.assertEqual(more(), {"personal_spend": 50000})
        for bad in ({"source": "shopping"}, {"year": 12}, {"account": "nobody"}):
            self.assertRaises(fl.LedgerError, partner.check, {**doc, "earned": [{**doc["earned"][0], **bad}]})

    def test_a_file_without_the_history_does_not_undo_what_the_program_page_said(self):
        """Known here from the program's page: a welcome bonus and flights. The file, from card statements alone, has the spending and the bonus without a name."""
        doc = self.file(self.bea())
        ref = doc["programs"][0]["ref"]

        def merged(state, *earned):
            led = ledger(HYATT, [FOUND])
            self.add(led, {**doc, "made_on": "2026-12-01", "earned": []})
            hers = next(a["id"] for a in led["accounts"] if a["person"] == "p2")
            apply(led, [{**says(f"account:{hers}", f"earned_2026_{s}", n), "note": note, "source": {"kind": "program_page", "name": "Activity"}, "as_of": "2026-12-02"}
                        for s, n, note in (("signup_bonus", 60000, "New card bonus"), ("stays", 3000, "Flights flown"), ("personal_spend", 9000, "Card spending"))])
            self.add(led, {**doc, "histories": [{"account": ref, "state": state}], "earned": [{"account": ref, "year": 2026, "source": s, "points": n} for s, n in earned]})
            return {s: n for s, n in pf.yearly_totals(led)[(hers, 2026)].items() if n}
        known = {"signup_bonus": 60000, "stays": 3000, "personal_spend": 9000}
        self.assertEqual(merged("not_read", ("personal_spend", 9000), ("unknown", 60000)), known)  # the unnamed points are the bonus, not new ones
        self.assertEqual(merged("not_read", ("personal_spend", 9000), ("annual_grant", 500)), {**known, "annual_grant": 500})
        self.assertEqual(merged("not_read", ("unknown", 80000)), {**known, "unknown": 8000})
        self.assertEqual(merged("read", ("personal_spend", 9100), ("signup_bonus", 60000)), {"personal_spend": 9100, "signup_bonus": 60000})

    def test_a_file_with_anything_more_is_refused(self):
        good = self.file(self.bea())
        for change in (lambda d: d.update(transactions=[{"date": "2026-01-01"}]), lambda d: d["trips"][0].update(note="x"), lambda d: d["cards"][0].update(last4="4417"),
                       lambda d: d.update(format="other"), lambda d: d["annual_fees"][0].update(card="nobody"), lambda d: d["trips"][0].update(points="many"),
                       lambda d: d["trips"][0].update(description="x" * 500)):
            bad = json.loads(json.dumps(good))
            change(bad)
            self.assertRaises(fl.LedgerError, partner.check, bad)

    def adam(self, *more):
        """Player 1's ledger, which already knows a part of Player 2's trips, purchases and transfers."""
        led = ledger(HYATT, [FOUND, says("question:others:search", "looked", ["email"]),
                             trip("seen", person="p2", booked_on="2026-04-20", description="Sample Bay", fallback=None, normalized=None, price_source=None, starts_on=None, ends_on=None, nights=None),
                             trip("own", booked_on="2025-01-10", points=9000, starts_on="2025-02-01", ends_on="2025-02-02", nights=1),
                             bought("theirs", "p2", date="2026-05-06"),
                             {**says("found:p2/move", "trace", {"what": "points_moved", "program": "world-of-hyatt", "points": 5000, "text": "5,000 points moved to Bea"}), "person": "p2"}], *more)
        plan(led, activity_read(), awards_read())
        return led

    def test_nothing_is_counted_twice(self):
        led, doc = self.adam(), self.file(self.bea())
        _, summary = self.add(led, doc)
        page = report.build(led, TODAY)["page"]
        theirs = [t for t in page["trips"] if t["person"] == "Player 2"]
        self.assertEqual(sorted((t["id"] == "seen", t["cash"]) for t in theirs), [(False, 500), (True, 500)])  # completed with its price, not added
        self.assertEqual([x["amount"] for x in page["money"]["2026"]["bought"]], [420.0])
        self.assertEqual([r for r in page["flow"] if r[2] != "world-of-hyatt" or r[3] > 5000], [])  # the points moved to them are nobody's new points
        self.assertEqual(sum(page["money"]["2026"]["fees"].values()), 325.0)
        self.assertEqual((len(summary["already_here"]), page["incomplete"], page["players"]), (2, [], 2))
        self.assertFalse([m for m in page["missing"] if m["kind"] in ("connect", "twice", "purchase")])

    def test_the_same_file_again_changes_nothing_and_a_newer_one_only_what_changed(self):
        led, hers = self.adam(), self.bea()
        self.add(led, self.file(hers))
        self.assertEqual(self.add(led, self.file(hers))[0], [])
        apply(hers, [{"op": "amend", "target": "redemptions", "id": "city", "field": "status", "value": "cancelled", "reason": "cancelled"}, says("certificate:night", "state", "used"),
                     {**says("account:hyatt", "balance", 60000), "as_of": "2026-12-10"}])
        later = dt.date(2026, 12, 10)
        ops, _ = self.add(led, self.file(hers, later))
        self.assertEqual(sorted((o["op"], o.get("field")) for o in ops), [("amend", "status"), ("observe", "balance"), ("observe", "state"), ("observe", "taken")])
        self.assertEqual(self.add(led, self.file(hers, later))[0], [])
        with self.assertRaisesRegex(fl.LedgerError, "older"):
            self.add(led, self.file(hers))

    def test_a_ledger_begun_again_does_not_double_the_first_file(self):
        led = self.adam()
        self.add(led, self.file(self.bea()))
        count = {k: len(led[k]) for k in ("accounts", "cards", "redemptions", "costs", "certificates")}
        again = self.file(self.bea())
        self.assertFalse({t["ref"] for t in again["trips"]} & {t["id"][3:] for t in led["redemptions"]})
        self.add(led, again)
        self.assertEqual({k: len(led[k]) for k in count}, count)

    def test_the_credits_come_out_the_same_on_both_sides(self):
        hers, led = self.bea(), self.adam()
        self.add(led, self.file(hers))
        view = json.loads(json.dumps(hers))
        own = report.build(view, TODAY, cs.local_inputs(view, self.root / "ledger.json", []))["page"]["records"]
        got = report.build(led, TODAY)["page"]["records"]
        line = lambda rs: sorted((r["year"], r["name"], r["face"], r["used"], r["open"], r["lost"]) for r in rs if not r.get("also") and not r["unsure"])  # noqa: E731
        self.assertEqual(line(got), line(own))

    def test_points_player_1_paid_for_become_one_cost(self):
        hers = self.bea()
        doc = self.file(hers)
        doc["bought_points"] = [{"ref": "r1", "program": "world-of-hyatt", "date": "2026-10-10", "points": 20000}]  # arrived there, and nobody there knows the price
        led = self.adam(card("local", rewards="cashback", segment="personal", opened_on="2025-01-01"))
        self.archive(led, "local", "2025-01-01", dt.date.today().isoformat(), [("2026-10-11", "POINTS.COM HYATT", "-480.00")])
        view = json.loads(json.dumps(led))
        txns = report.inputs(view, cs.local_inputs(view, self.root / "ledger.json", []))[2]
        ops, _ = partner.merge(view, doc, today=TODAY, txns=txns)
        apply(led, ops)
        cost = [o for o in ops if o["op"] == "add_cost" and o["kind"] == "points_purchase"]
        self.assertEqual([(c["amount"], c["card"], c["person"]) for c in cost], [(480.0, "local", "p2")])
        led2 = self.adam()
        self.assertEqual(self.add(led2, doc)[1]["price_unknown"], ["20,000 points bought on 2026-10-10"])  # without the charge it is said, not guessed

    def test_one_trip_in_both_accounts_is_one_question(self):
        led = self.adam([trip("mine")])
        self.add(led, self.file(self.bea()))
        page = report.build(led, TODAY)["page"]
        q = [m for m in page["missing"] if m["kind"] == "twice"]
        self.assertEqual((len(q), q[0]["options"]), (1, ["One booking", "Two bookings"]))
        for answer, trips in (("Two bookings", 2), ("One booking", 1)):
            apply(led, [says(f"question:{q[0]['id']}", "answer", answer)])
            page = report.build(led, TODAY)["page"]
            self.assertEqual((sum(t["points"] == 30000 and t["name"] == "Sample Bay" for t in page["trips"]), [m for m in page["missing"] if m["kind"] == "twice"]), (trips, []))

    def test_player_1_is_never_sent_into_player_2s_accounts(self):
        led = self.adam()
        self.add(led, self.file(self.bea(), unread=["Sample Air: history"]))
        self.assertEqual([i["id"] for i in pg.progress(led, CATALOG)["items"]], ["hyatt"])
        built = report.build(led, TODAY)
        gold = next(c["id"] for c in led["cards"])
        self.assertFalse([m["id"] for m in built["page"]["missing"] if gold in m["id"]])
        self.assertEqual(built["progress"]["next"]["step"], "report")
        said = next(m["text"] for m in built["page"]["missing"] if m["kind"] == "file")
        self.assertIn("no card transactions", said)
        self.assertIn("Sample Air", said)

    def test_what_is_known_here_and_not_in_the_file_is_named(self):
        """A real file came with no trips and «everything read», while the receiver's own data showed three of them."""
        adam = ledger(HYATT, [FOUND, trip("known", person="p2", booked_on="2026-10-02", points=70000, description="Sample Cliffs", starts_on="2027-02-01", ends_on="2027-02-04"),
                              trip("early", person="p2", booked_on="2024-10-02", points=5000, starts_on="2024-11-01", ends_on="2024-11-02"), bought("topup", "p2", 310.0, "2026-11-02", description="Points for Bea"),
                              {**says("found:p2/air", "trace", {"what": "account", "text": "Sample Air family account", "program": "sample-air"}), "person": "p2"}])
        doc = self.file(self.bea())
        _, summary = self.add(adam, doc)
        self.assertEqual(summary["known_here_not_in_the_file"], ["Sample Cliffs (2027-02-01)", "Sample Air family account", "Points for … (2026-11-02)".replace("…", "Bea")])
        text = next(m["text"] for m in report.build(adam, TODAY, cs.local_inputs(adam, self.root / "none.json", []))["page"]["missing"] if m["kind"] == "file")
        self.assertIn("Sample Cliffs (2027-02-01)", text)
        self.assertIn("ask Player 2 for a newer one", text)
        self.assertNotIn("Bea", text)
        self.assertEqual(partner.merge(adam, doc, today=TODAY)[0], [])

    def test_a_skipped_part_is_named_in_the_file(self):
        led = ledger(HYATT, [says("inventory:hyatt", "skip", ["history", "awards"])])
        (self.root / "ledger.json").write_text(json.dumps(led), encoding="utf-8")
        out = self.root / "f.html"
        with contextlib.redirect_stdout(io.StringIO()) as said:
            partner.main(["export", "--folder", str(self.root), "--out", str(out), "--today", TODAY.isoformat()])
        self.assertTrue(any("history, awards (skipped)" in x for x in partner.read(out)["not_read"]), partner.read(out)["not_read"])
        self.assertIn("history, awards (skipped)", json.loads(said.getvalue())["skipped"][0])

    def test_the_file_says_how_far_a_history_was_read_and_which_points_left(self):
        """A real file held a bank's balance only; nobody could tell whether its history had been read."""
        led = self.bea()
        rows = [{"date": d, "amount": n, "description": t, "status": "posted", "evidence": {"text": f"{d} {t} {n}", "where": "Activity", "method": "text"}}
                for d, n, t in (("2026-03-02", 900, "Stay at HOTEL ZEBRA LISBON"), ("2026-04-02", -30000, "Award booking Sample Bay"), ("2026-06-03", -8000, "Award booking SECRET INN"),
                                ("2026-06-04", -5000, "Points transferred to Sample Air"))]
        plan(led, activity_read(rows=rows))
        doc = self.file(led)
        self.assertEqual([(h["state"], h["from"], h["to"]) for h in doc["histories"]], [("read", "2025-01-01", "2026-12-09")])
        self.assertEqual([(x["date"], x["points"], x["kind"]) for x in doc["points_out"]], [("2026-04-02", 30000, "booking"), ("2026-06-03", 8000, "booking"), ("2026-06-04", 5000, "transfer")])
        self.assertFalse([w for w in ("ZEBRA", "SECRET", "Sample Air") if w in partner.page(doc)])
        self.assertEqual([(x["year"], x["source"], x["points"]) for x in doc["earned"]], [(2026, "stays", 900)])  # a yearly number and its source, no row
        _, summary = self.add(ledger(HYATT, [FOUND]), doc)
        self.assertEqual(summary["known_here_not_in_the_file"], ["8,000 world-of-hyatt points spent on 2026-06-03"])

    def test_a_file_of_the_first_version_is_still_read(self):
        doc = self.file(self.bea())
        old = {k: v for k, v in doc.items() if k not in partner.LATER}
        self.assertEqual(partner.check(old), old)
        self.assertTrue(self.add(ledger(HYATT, [FOUND]), old)[1]["history_not_stated"])
        self.assertNotIn("history_not_stated", partner.merge(ledger(HYATT, [FOUND]), doc, today=TODAY)[1])

    def test_a_closed_card_travels_with_the_file(self):
        bea, adam = self.bea(), ledger(HYATT, [FOUND])
        self.assertNotIn("closed", self.file(bea)["cards"][0])
        apply(bea, [says("card:gold", "closed", True)])
        doc = self.file(bea)
        self.assertEqual((doc["cards"][0]["closed"], doc["cards"][0].get("closed_on")), (True, None))  # the day is not known, so none is written
        self.add(adam, doc)
        page = report.build(adam, TODAY, cs.local_inputs(adam, self.root / "none.json", []))["page"]
        theirs = [r for r in page["records"] if r["card"].startswith("p2-")]
        self.assertTrue(next(c for c in page["cards"] if c["id"].startswith("p2-"))["closed"])
        self.assertEqual((sum(r["open"] for r in theirs), sum(r["used"] for r in theirs)), (0, 50))
        self.assertFalse([m for m in page["missing"] if m["kind"] == "closed"])

    def test_a_partners_fee_that_did_not_come_asks_whether_the_card_is_closed(self):
        adam, bea = ledger(HYATT, [FOUND]), self.bea()
        doc = {**self.file(bea), "annual_fees": [{"ref": "rfee", "card": self.file(bea)["cards"][0]["ref"], "date": "2025-11-01", "amount": 325, "currency": "USD"}]}
        self.add(adam, doc)
        asked = [m for m in report.build(adam, TODAY, cs.local_inputs(adam, self.root / "none.json", []))["page"]["missing"] if m["kind"] == "closed"]
        self.assertEqual(len(asked), 1)
        self.assertIn("Is this Player 2's card closed?", asked[0]["ask"])

    def test_a_person_collected_here_or_the_own_file_is_refused(self):
        hers = self.bea()
        doc = self.file(hers)
        self.assertRaisesRegex(fl.LedgerError, "same ledger", partner.merge, hers, doc)
        led = self.adam()
        apply(led, [{"op": "connect_person", "person": "p2", "on": "2026-12-09"}])
        self.assertRaisesRegex(fl.LedgerError, "already collected", partner.merge, led, doc)
        self.assertRaisesRegex(fl.LedgerError, "--name", partner.merge, ledger([HYATT_INV, HYATT_ACC]), doc)
        self.assertEqual(self.add(ledger([HYATT_INV, HYATT_ACC]), doc, name="Bea")[0][0]["consent"]["by"], "file")

    def test_who_leaves_takes_the_file_along(self):
        led = self.adam()
        self.add(led, self.file(self.bea()))
        gone = fl.redact_person(led, "p2", fl.redaction_plan(led, "p2")[0])
        self.assertIsNotNone(gone)
        self.assertFalse([x for k in ("cards", "accounts", "redemptions", "observations", "people") for x in led[k] if x.get("person") == "p2" or x["id"] == "p2"])


if __name__ == "__main__":
    unittest.main()
