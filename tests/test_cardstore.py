"""Synthetic card fixtures only. No browser, real account or personal file required."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LIB = Path(__file__).resolve().parents[1] / "shared" / "lib"
sys.path.insert(0, str(LIB))
import cardstore as cs
import credits
import fpledger as fl
import fpstore

HEADER = "Date,Description,Amount\n"
CHARGE = "2026-01-03,Google *Fi,-12.56\n"


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source"
        self.card = dict(id="gold", nickname="Gold", person="me")
        self.led = fl.new_ledger("Example")
        self.led["cards"].append(self.card)
        self.ledger = self.root / "ledger.json"
        self.ledger.write_text(json.dumps(self.led))
        self.spec = dict(kind="csv", issuer="example", complete=True, row_count=1,
                         columns=dict(date="Date", description="Description", amount="Amount"),
                         negative_is="debit", **{"from": "2026-01-01", "to": "2026-01-31"})

    def add(self, raw=HEADER + CHARGE, **kw):
        self.src.write_text(raw)
        spec = dict(self.spec, **kw)
        result = cs.import_file(self.root, self.card, self.src, spec)
        return cs.import_file(self.root, self.card, self.src, spec, result["preview"])

    def data(self):
        return cs.read(self.root, self.card)

    def test_preview_stale_inputs_and_duplicate(self):
        self.src.write_text(HEADER + CHARGE)
        token = cs.import_file(self.root, self.card, self.src, self.spec)["preview"]
        self.assertFalse((self.root / "transactions").exists())
        self.src.write_text(HEADER + CHARGE.replace("Fi", "Other"))
        with self.assertRaises(ValueError):
            cs.import_file(self.root, self.card, self.src, self.spec, token)
        self.add()
        self.assertEqual(self.add()["new_rows"], 0)
        self.assertEqual(len(self.data()["documents"]), 1)
        self.assertEqual(len(self.data()["transactions"]), 1)
        with self.assertRaises(ValueError):
            cs.import_file(self.root, self.card, self.src, self.spec, token)

    def test_the_same_file_read_again_adds_the_full_seller_name(self):
        """Bilt shortens a flight and a hotel at the same site to one name; the raw column tells them apart."""
        raw = "Date,Description,Amount,Raw\n2026-01-03,Example Travel,-12.56,EXAMPLE*TRAVEL FLIGHT\n"
        self.add(raw)
        self.assertIsNone(self.data()["transactions"][0]["merchant"])
        again = self.add(raw, columns=dict(date="Date", description="Description", amount="Amount", merchant="Raw"))
        d = self.data()
        self.assertEqual((again["new_rows"], len(d["documents"]), len(d["transactions"])), (0, 1, 1))
        self.assertEqual(d["transactions"][0]["merchant"], "EXAMPLE*TRAVEL FLIGHT")

    def test_an_authorized_users_payments_are_not_the_persons(self):
        cols = dict(date="Date", description="Description", amount="Amount")
        raw = "Date,Description,Amount,Name on Card\n2026-01-03,Example Air,-12.56,Ann Example\n2026-01-04,Example Air,-20.00,Bo Example\n2026-01-05,Fee,-5.00,\n"
        with self.assertRaisesRegex(ValueError, "Name on Card"):
            self.add(raw, row_count=3)
        with self.assertRaisesRegex(ValueError, "Bo Example"):
            self.add(raw, row_count=3, columns={**cols, "cardholder": "Name on Card"}, own=["Ann Example"])
        self.add(raw, row_count=3, columns={**cols, "cardholder": "Name on Card"}, own=["Ann Example"], others=["Bo Example"])
        self.assertEqual([t.get("paid_by") for t in self.data()["transactions"]], ["owner", "other", None])
        self.assertNotIn("Bo Example", json.dumps(self.data()))

    def test_overlap_across_years_and_multiplicity(self):
        self.add(HEADER + CHARGE * 2, row_count=2)
        self.add(HEADER + CHARGE * 2 + "2026-02-01,Annual fee,-80\n", row_count=3, to="2026-02-28")
        d = self.data()
        self.assertEqual(len(d["transactions"]), 3)
        self.assertEqual([len(x["evidence"]) for x in d["transactions"]], [2, 2, 1])
        self.assertFalse(d["review"])
        self.assertEqual(d["transactions"][-1]["kind"], "fee")
        p = cs.plan(self.root, d, "2025-12-01", "2026-03-31")
        self.assertEqual(p["refresh_activity"], [["2025-12-01", "2025-12-31"], ["2026-01-31", "2026-03-31"]])

    def test_statement_reconcile_and_repair(self):
        self.add()
        pdf = "%PDF-1.4 synthetic bytes"
        self.add(pdf, kind="statement", archive_only=True)
        args = dict(kind="statement", opening=0, closing=12.56,
                    rows=[dict(date="2026-01-03", amount=-12.56, description="Google Fi")])
        with self.assertRaises(ValueError):
            self.add(pdf, **dict(args, closing=3))
        self.assertEqual(len(self.data()["transactions"]), 1)
        f = self.root / self.add(pdf, **args)["file"]
        self.assertEqual(f.read_text(), pdf)
        d = self.data()
        self.assertEqual(len(d["transactions"][0]["evidence"]), 2)
        def plan():
            return cs.plan(self.root, d, "2026-01-01", "2026-03-31", ["2026-01-31", "2026-02-28"])
        self.assertEqual(plan()["missing_statements"], ["2026-02-28"])
        f.write_text("changed")
        self.assertEqual(len(plan()["missing_statements"]), 2)
        with self.assertRaises(ValueError):
            self.add(pdf, **args)
        self.assertEqual(f.read_text(), "changed")

    def test_activity_pending_and_partial(self):
        data = dict(account="gold", unit="USD", state="partial",
                    rows=[dict(date="2026-01-02", description="Google Fi", amount=-12.56, status="pending")])
        with self.assertRaises(ValueError):
            self.add(json.dumps(data), kind="activity")
        self.add(json.dumps(data), kind="activity", complete=False)
        self.assertFalse(self.data()["ranges"])
        self.add()
        self.assertEqual(len(self.data()["transactions"]), 1)
        self.assertFalse(self.data()["transactions"][0]["pending"])

    def test_uncertain_match(self):
        self.add()
        self.add(HEADER + CHARGE.replace("Google *Fi", "Other"))
        self.assertTrue(self.data()["review"])
        self.assertFalse(self.data()["accounts"][0]["complete"])

    def test_credit_coverage_gap_and_local_search(self):
        self.add()
        self.add(HEADER + CHARGE.replace("01-03", "03-03"), **{"from": "2026-03-01", "to": "2026-03-31"})
        paths = cs.local_inputs(self.led, self.ledger, [])
        accounts, tx = credits.load_txns(paths)
        acc = accounts[self.card["finance_link"]["account_id"]]
        self.assertEqual(len(tx), 2)
        for month, expected in [(1, "full"), (2, "none"), (3, "full")]:
            day = dt.date(2026, month, 5)
            self.assertEqual(credits.coverage_state(acc, day, day), expected)
        result = subprocess.check_output([sys.executable, str(LIB / "cardstore.py"), "--folder",
                                          str(self.root), "search", "Google Fi"])
        self.assertEqual(len(json.loads(result)), 2)
        self.assertNotIn("finance_link", json.loads(self.ledger.read_text())["cards"][0])

    def test_paying_the_bill_is_no_refund_however_the_bank_words_it(self):
        kinds = {}
        for text in ("ONLINE/MOBILE RECURRING FROM CHK 0000", "PAYMENT - THANK YOU", "Autopay Payment", "TENNIS SHOP", "RETURN FROM SHOP"):
            kinds[text] = cs.normalize({"date": "2026-05-02", "description": text, "amount": "900.00"}, "gold", "USD", "f:1")["kind"]
        self.assertEqual(list(kinds.values()), ["payment", "payment", "payment", "refund", "refund"])
        old = {**cs.normalize({"date": "2026-05-02", "description": "RECURRING FROM CHK 0000", "amount": "900.00"}, "gold", "USD", "f:1"), "kind": "refund"}
        p = self.root / "old.json"
        p.write_text(json.dumps({"contract": "finerd-points/transactions@1", "accounts": [], "transactions": [old]}))
        self.assertEqual(credits.load_txns([p])[1][0]["kind"], "payment")  # an archive saved before is read right too

    def test_separate_cards(self):
        self.add()
        self.card = dict(self.card, id="gold-2")
        self.add()
        self.assertEqual(len(list(self.root.glob("transactions/me/*.json"))), 2)
        self.assertEqual(len(list(self.root.glob("archive/me/example/*/exports/*.csv"))), 2)

    def test_invalid_inputs(self):
        for args in [dict(row_count=2), dict(issuer="../escape"), dict(to="2025-12-31"),
                     dict(columns=dict(amount="Wrong", date="Date", description="Description"))]:
            with self.assertRaises(ValueError):
                self.add(**args)
        (self.root / "archive").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.add()

    def test_existing_folder_compatible(self):
        self.add()
        self.src.unlink()
        self.assertEqual(fpstore.check_folder(self.root)[0], self.root.resolve())


    def test_decision_is_previewed_and_persistent(self):
        self.add()
        self.add(HEADER + CHARGE.replace("Google *Fi", "Other"))
        item = cs.resolve(self.root, self.card, 0, "different", None)
        self.assertEqual(len(self.data()["review"]), 1)
        cs.resolve(self.root, self.card, 0, "different", item["preview"])
        self.assertEqual(len(self.data()["transactions"]), 2)
        self.add(HEADER, row_count=0, to="2026-01-30")
        self.assertEqual(len(self.data()["review"]), 2)
        keep = cs.resolve(self.root, self.card, 0, "keep", None)
        cs.resolve(self.root, self.card, 0, "keep", keep["preview"])
        self.assertEqual(len(self.data()["review"]), 1)

    def test_split_amounts_and_pending(self):
        self.add("Day,Name,Debit,Credit,State\n01/03/2026,Example,10,,Pending\n01/04/2026,Return,,2,Posted\n",
                 date_format="%m/%d/%Y", row_count=2, columns=dict(date="Day", description="Name",
                                                                  debit="Debit", credit="Credit", status="State"))
        debit, credit = self.data()["transactions"]
        self.assertTrue(debit["pending"])
        self.assertEqual((credit["direction"], credit["kind"]), ("credit", "refund"))

    def test_monthly_archive_refresh(self):
        self.add()
        self.add("%PDF-1.4 fixture", kind="statement", archive_only=True)
        p = cs.plan(self.root, self.data(), "2026-01-01", "2026-05-01", ["2026-01-31", "2026-02-28"])
        self.assertEqual(p["refresh_csv"], [["2026-02-01", "2026-05-01"]])
        self.assertEqual(p["missing_statements"], ["2026-02-28"])
        self.assertEqual(len(p["parse_locally"]), 1)

    def test_file_only_and_local_cli(self):
        self.add()
        for tool, args in [("credits", []), ("spend", ["--year", "2026"])]:
            cmd = [sys.executable, str(LIB / (tool + ".py")), "--ledger", str(self.ledger)] + args
            out = json.loads(subprocess.check_output(cmd))
            if tool == "spend":
                self.assertEqual(out["personal"]["spend"], 12.56)
        paths = cs.local_inputs(self.led, self.root / "other" / "ledger.json", [cs.location(self.root, self.card)])
        self.assertEqual(len(paths), 1)
        self.assertEqual(self.card["finance_link"]["account_id"], "card:gold")

    def test_pdf_text_parser(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        page = SimpleNamespace(extract_text=lambda: "Statement\n2026-01-03 Google Fi -12.56\n")
        with patch.dict(sys.modules, pypdf=SimpleNamespace(PdfReader=lambda _: SimpleNamespace(pages=[page]))):
            self.add("%PDF-1.4 synthetic", kind="statement", checked_layout=True, opening="0", closing="12.56")
        self.assertEqual(self.data()["transactions"][0]["amount"], 12.56)
        self.assertTrue(self.data()["transactions"][0]["evidence"][0].endswith(":1:2"))


    def test_real_pdf_when_available(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        except ImportError:
            self.skipTest("Optional pypdf unavailable")
        pdf = PdfWriter()
        page = pdf.add_blank_page(width=400, height=500)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 12 300 Td (2026-01-03 Google Fi -12.56) Tj ET")
        page[NameObject("/Contents")] = stream
        with self.src.open("wb") as file:
            pdf.write(file)
        spec = dict(self.spec, kind="statement", checked_layout=True, opening="0", closing="12.56")
        token = cs.import_file(self.root, self.card, self.src, spec)["preview"]
        result = cs.import_file(self.root, self.card, self.src, spec, token)
        self.assertEqual(self.src.read_bytes(), (self.root / result["file"]).read_bytes())
        self.add()
        self.assertEqual(len(self.data()["transactions"]), 1)
        self.assertEqual(len(self.data()["transactions"][0]["evidence"]), 2)

    def daily(self, days, dated=True):
        rows = "".join(f"2026-01-{d:02d}," + (f"2026-01-{d + 1:02d}," if dated else "") + "Subway,-2.90\n" for d in days)
        cols = dict(self.spec["columns"], **({"posted_date": "Posted"} if dated else {}))
        return dict(raw=("Date,Posted," if dated else "Date,") + "Description,Amount\n" + rows,
                    columns=cols, row_count=len(days))

    def test_same_fare_on_neighbouring_days_is_never_added_twice(self):
        import itertools
        days = [5, 6, 7, 8]
        orders = list(itertools.permutations(days))
        for first, dated in [(days, True), (days[::-1], True), ([7, 5, 8, 6], True), (days, False)]:
            for second in orders:
                self.card = dict(self.card, id=f"c{'-'.join(map(str, [*first, dated, *second]))}".lower())
                self.add(**self.daily(first, dated))
                result = self.add(**self.daily(second), to="2026-02-01")
                self.assertEqual((result["new_rows"], result["review"]), (0, 0), (first, dated, second))
        one_more = self.add(**self.daily([5, 6, 7, 8, 8]), to="2026-02-02")
        self.assertEqual(one_more["new_rows"], 1)

    def test_every_valid_ledger_id_has_its_own_file(self):
        found = set()
        for cid in ("chase.gold", "card:gold", "card/gold", "card_gold"):
            self.card = dict(self.card, id=cid)
            self.add()
            found.add(cs.location(self.root, self.card).name)
        self.assertEqual(len(found), 4)
        loyalty_person = cs.location(self.root, dict(self.card, person="loyalty"))
        self.assertNotIn(self.root / "transactions" / "loyalty", loyalty_person.parents)

    def test_damaged_archive_is_refused_in_words(self):
        self.add()
        cs.location(self.root, self.card).write_text("{")
        for tool, args in [("report", []), ("credits", []), ("spend", ["--year", "2026"])]:
            run = subprocess.run([sys.executable, str(LIB / (tool + ".py")), "--ledger", str(self.ledger)] + args,
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("damaged", json.loads(run.stdout)["refused"])

    def test_archive_does_not_undo_what_was_read(self):
        import progress
        self.add()
        self.led["_meta"]["setup"]["history_from"] = "2026-01-01"
        def state(link, imported):
            d = self.data()
            d["documents"][0]["imported_at"] = imported
            cs.location(self.root, self.card).write_text(json.dumps(d))
            self.card["finance_link"] = link
            cs.local_inputs(self.led, self.ledger, [])
            return progress._credits(self.led, self.card, [], [], dt.date(2026, 12, 1))
        self.assertEqual(state(None, "2026-02-02T00:00:00Z"), {"state": "read", "via": "card_activity"})
        self.assertEqual(state(None, "2026-03-02T00:00:00Z")["state"], "partly")
        self.assertEqual(state(dict(app="example-app", account_id="x"), "2026-03-02T00:00:00Z"),
                         state(None, "2026-03-02T00:00:00Z"))  # a finance app link saves nothing, so it adds nothing
