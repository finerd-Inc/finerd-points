"""Synthetic migration and refresh regression tests."""
import json
from pathlib import Path
import tempfile
import unittest
from test_collect import base_ledger, row, read, fc, fl
import fpstore as st
import loyalty as lt


def account(aid, program="world-of-hyatt"):
    return dict(id=aid, person="me", program=program, nickname=aid, unit="points")


def observe(led, field, value, aid="inv-hyatt", when="2026-02-01", note=""):
    led["observations"].append(dict(subject="account:" + aid, field=field, value=value,
                                    source={"kind": "program_page"}, as_of=when, note=note,
                                    confidence="confirmed", id="obs-" + str(len(led["observations"]))))


class LoyaltyTests(unittest.TestCase):
    def setUp(self):
        self.led = base_ledger()
        self.led["accounts"] = [account("inv-hyatt"), account("other", "united-mileageplus")]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def verify(self):
        before = json.loads(json.dumps(self.led))
        core = lt.stage(self.root, self.led)
        self.assertEqual(self.led, before)
        loaded = lt.hydrate(self.root, core)
        self.assertEqual(loaded, dict(self.led, loyalty_history=core[lt.KEY]))
        self.assertEqual(fc.counted_records(loaded), fc.counted_records(self.led))
        self.assertEqual(lt.split(loaded)[0], core)
        return core, lt.load_docs(self.root, core)

    def test_duplicates_and_new_metrics(self):
        r = row("2026-01-02", 50, "Reward Bonus")
        r["metrics"] = {"qualifying_nights": 3}
        read(self.led, [r, r], ["2026-01-01", "2026-01-31"])
        for i, record in enumerate(self.led["records"]):
            observe(self.led, "bonus_2026_01_02_50_" + str(i+1), "Source " + str(i), note=record["id"] + " | bonus")
        core, docs = self.verify()
        self.assertFalse(core["records"] or core["observations"])
        rows = docs["inv-hyatt"]["transactions"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([x["metrics"]["bonus_source"] for x in rows], ["Source 0", "Source 1"])
        self.assertEqual(rows[1]["metrics"]["qualifying_nights"], 3)
        loaded = lt.hydrate(self.root, core)
        _, summary = read(loaded, [r, r], ["2026-01-01", "2026-01-31"])
        self.assertEqual(summary["new"], 0)

    def test_ambiguity_is_not_linked(self):
        r = row("2026-01-02", 50, "Reward Bonus")
        read(self.led, [r, r], ["2026-01-01", "2026-01-31"])
        observe(self.led, "bonus_2026_01_02_50", "Ambiguous")
        core, docs = self.verify()
        self.assertEqual(len(core["observations"]), 1)
        self.assertEqual(len(docs["inv-hyatt"]["transactions"]), 2)

    def test_activities_history_and_void(self):
        for k, v in (("miles", 0), ("pqp", 30), ("pqf", 1)):
            observe(self.led, k + "_20260101_ua123", v, "other", note="UA123 JFK-LAX")
        observe(self.led, "balance", 17)
        observe(self.led, "balance", 20, when="2026-03-01")
        observe(self.led, "balance", 25, when="2026-03-01")
        observe(self.led, "points_net_2026_01", 100)
        observe(self.led, "debit_notice_20260101", -50)
        self.led["corrections"].append(dict(id="cor-a", target="obs-7", action="void"))
        core, docs = self.verify()
        self.assertEqual(fl.current(self.led, "account:inv-hyatt", "balance"),
                         fl.current(core, "account:inv-hyatt", "balance"))
        flight, = docs["other"]["transactions"]
        self.assertEqual(flight["route"], "JFK-LAX")
        self.assertEqual(flight["metrics"], {"miles": 0, "pqp": 30, "pqf": 1})
        for section in ("summaries", "snapshots", "excluded"):
            self.assertEqual(len(docs["inv-hyatt"][section]), 1)

    def test_missing_or_damaged_history_fails_closed(self):
        core, docs = self.verify()
        path = dict(lt.files(self.root, core))["other"]
        path.write_text("{}")
        with self.assertRaises(fl.LedgerError):
            lt.hydrate(self.root, core)
        with self.assertRaises(fl.LedgerError):
            lt.stage(self.root, self.led)
        path.unlink()
        with self.assertRaises(fl.LedgerError):
            lt.hydrate(self.root, core)

    def test_immutable_versions(self):
        core, docs = self.verify()
        observe(self.led, "booking_20260101_1", -100)
        observe(self.led, "booking_20260101_2", -100)
        after, updated = self.verify()
        self.assertEqual(len(updated["inv-hyatt"]["transactions"]), 2)
        self.assertEqual(lt.load_docs(self.root, core), docs)
        self.assertEqual(core[lt.KEY]["other"], after[lt.KEY]["other"])
        self.assertNotEqual(core[lt.KEY]["inv-hyatt"], after[lt.KEY]["inv-hyatt"])

    def test_publish_reload_and_backup(self):
        st.install(self.root)
        self.led[lt.KEY] = {}
        observe(self.led, "transfer_in_20260101", 123)
        self.assertEqual(st.create(self.root, self.led)["result"], "committed")
        led, h, v = st.read(self.root)
        self.assertEqual(led, self.led)
        observe(led, "transfer_out_20260102", 200)
        self.assertEqual(st.publish(self.root, led, h, v)["result"], "committed")
        self.assertEqual(st.read(self.root)[0], led)
        self.assertEqual(st.newest_good_backup(self.root)[0], self.led)
        self.assertEqual(st.check(self.root)["chain"], "ok 2")

    def test_ids_with_colon_or_slash(self):
        self.led["accounts"][0]["id"], self.led["accounts"][1]["id"] = "acct:hyatt", "acct/hyatt"
        self.led["sources"], self.led["records"] = [], []
        core, docs = self.verify()
        self.assertEqual(len({p for _, p in lt.files(self.root, core)}), 2)

    def test_removed_person_leaves_old_copies_with_damaged_history(self):
        st.install(self.root)
        self.led["people"].append(dict(id="ana", name="Ana", role="member", consent={"given": True}))
        self.led["accounts"].append(dict(account("ana:hyatt"), person="ana"))
        self.led[lt.KEY] = {}
        self.assertEqual(st.create(self.root, self.led)["result"], "committed")
        led, h, v = st.read(self.root)
        observe(led, "transfer_in_20260101", 5, "ana:hyatt")
        self.assertEqual(st.publish(self.root, led, h, v)["result"], "committed")
        backup = next((self.root / "backups").glob("ledger.v1-*.json"))
        old = json.loads(backup.read_text())
        old[lt.KEY]["other"]["sha256"] = "0" * 64
        backup.write_text(json.dumps(old))
        now = st.read(self.root)[0]
        fl.apply_redaction(now, "ana")
        st.scrub_person(self.root, "ana", now)
        self.assertNotIn("ana:hyatt", backup.read_text())
        self.assertFalse(list(self.root.glob("transactions/loyalty/ana*")))

    def test_unsafe_account_rejected(self):
        self.led["accounts"][1]["id"] = "../escape"
        with self.assertRaises(fl.LedgerError):
            lt.stage(self.root, self.led)
