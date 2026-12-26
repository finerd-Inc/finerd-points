"""What the person would have paid is found in what they paid before, and nobody is asked about it. Made-up data.
python3 -m unittest discover -s tests"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_progress import HYATT_ACC, HYATT_INV, HYATT_SRC, activity_read, apply, ledger, plan  # noqa: E402
import fpledger as fl  # noqa: E402
import lookups as lk  # noqa: E402

TODAY = dt.date(2026, 12, 9)


def paid(ident, **b):
    b = {"kind": "hotel", "status": "taken", "name": f"Hotel {ident}", "nights": 1, "rooms": 1, "currency": "USD", **b}
    return {"op": "observe", "subject": f"paid_trip:{ident}", "field": "booking", "value": b, "source": {"kind": "email", "name": "Booking email"},
            "as_of": "2026-12-01", "confidence": "confirmed"}


def trip(ident, **more):
    return {"op": "add_redemption", "id": ident, "person": "me", "program": "world-of-hyatt", "booked_on": "2026-05-01", "points": 20000, "fees": 0,
            "status": "booked", "currency": "USD", "kind": "hotel", "description": ident, **more}


def charge(date, amount, merchant, ident="t1"):
    return {"id": ident, "date": date, "amount": amount, "currency": "USD", "kind": "purchase", "direction": "debit", "merchant": merchant,
            "description": merchant, "account_id": "card"}


def row(date, amount, text):
    return {"date": date, "amount": amount, "description": text, "status": "posted", "evidence": {"text": f"{date} {amount}", "where": "Activity", "method": "text"}}


HOTELS = [paid("sleep", purpose="sleep", price=180, starts_on="2026-02-01", ends_on="2026-02-02", stars=4),
          paid("rest", purpose="rest", price=1200, nights=3, starts_on="2026-03-01", ends_on="2026-03-04", stars=5)]


class Prices(unittest.TestCase):

    def test_the_level_depends_on_the_purpose(self):
        hotels = lk.profile(ledger(HOTELS))["hotels"]
        self.assertEqual((hotels["sleep"]["night_most"], hotels["rest"]["night_most"]), (180, 400))
        self.assertEqual((hotels["sleep"]["stars"], hotels["rest"]["stars"]), (4, 5))

    def test_a_hotel_at_their_level_is_worth_its_own_price_and_another_is_looked_up(self):
        led = ledger(HOTELS, [trip("spa", purpose="rest", nights=2, normalized=700), trip("airport", purpose="sleep", nights=1, normalized=390)])
        out = lk.prices(led, TODAY)
        self.assertEqual({t["trip"]: t["do"] for t in out["trips"]}, {"spa": "same", "airport": "look_up"})
        self.assertEqual(next(t for t in out["trips"] if t["trip"] == "airport")["level"]["stars"], 4)
        apply(led, out["operations"])
        self.assertEqual({r["id"]: r.get("fallback") for r in led["redemptions"]}, {"spa": 700, "airport": None})

    def test_two_free_nights_on_one_date_are_two_rooms(self):
        led = ledger(HOTELS, [trip("two", purpose="sleep", nights=1, certificates=2, points=0, normalized=340)])
        self.assertEqual(lk.prices(led, TODAY)["trips"][0]["do"], "same")

    def test_what_is_missing_first_is_named(self):
        led = ledger(HOTELS, [trip("a"), trip("b", purpose="rest", nights=1)])
        self.assertEqual({t["trip"]: t["do"] for t in lk.prices(led, TODAY)["trips"]}, {"a": "purpose", "b": "normalized"})

    def test_a_price_the_person_gave_is_left_alone(self):
        led = ledger(HOTELS, [trip("spa", purpose="rest", nights=2, normalized=700, price_source="person")])
        self.assertEqual(lk.prices(led, TODAY), {"trips": [], "operations": []})

    def test_guests_and_cancelled_bookings_say_nothing_about_taste(self):
        led = ledger([paid("friend", purpose="sleep", price=900, for_guest=True), paid("off", purpose="sleep", price=900, status="cancelled")])
        self.assertEqual(lk.profile(led)["hotels"], {})

    def test_a_cabin_bought_only_with_points_is_not_what_they_would_pay_for(self):
        flight = dict(kind="flight", cabin="business", hours=9, overnight=True, normalized=2000)
        short = paid("hop", kind="flight", cabin="extra_legroom", hours=2, overnight=False, price=90)
        seat = lambda *more: [(t["do"], t["cabin"]) for t in lk.prices(ledger([trip("one", **flight), trip("two", **flight)], list(more)), TODAY)["trips"]]  # noqa: E731
        self.assertEqual(seat(paid("bed", purpose="sleep", price=90)), [("look_up", "economy")] * 2)
        self.assertEqual(seat(short), [("look_up", "extra_legroom")] * 2)
        self.assertEqual(seat(short, paid("far", kind="flight", cabin="business", hours=10, overnight=True, price=1900)), [("same", "business")] * 2)


class PaidTrips(unittest.TestCase):

    def test_a_recorded_booking_takes_its_charge_off_the_list(self):
        txns = [charge("2026-02-01", 180.0, "HOTEL EXAMPLE"), charge("2026-02-01", 9.0, "HOTEL EXAMPLE", "t2"), charge("2026-02-03", 60.0, "GROCERY", "t3")]
        led = ledger()
        self.assertEqual([c["amount"] for c in lk.charges(led, txns, TODAY)], [180.0])
        apply(led, [paid("x", price=180, purpose="sleep", charges=["2026-02-01 180.00"])])
        self.assertEqual(lk.charges(led, txns, TODAY), [])

    def test_a_wrong_booking_is_refused(self):
        for wrong in ({"purpose": "fun"}, {"status": "maybe"}, {"guest_name": "Ann"}):
            with self.assertRaises(fl.LedgerError):
                apply(ledger(), [paid("x", **wrong)])

    def history(self, *rows):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC])
        plan(led, activity_read(rows=list(rows)))
        return led

    def test_a_paid_stay_in_the_hotel_history_needs_no_email(self):
        led = self.history(row("2026-10-07", 2500, "Stay · Sample Bay Resort · Oct 4 to 2026-10-07"))
        txns = [charge("2026-10-07", 900.0, "SAMPLE BAY RESORT"), charge("2026-10-06", 55.0, "SAMPLE BAY RESORT", "t2")]
        got = lk.stays(led, txns, TODAY)
        self.assertEqual([(b["starts_on"], b["nights"], b["price"]) for b in got], [("2026-10-04", 3, 900.0)])

    def test_a_free_night_given_away_is_noticed(self):
        led = self.history(row("2026-10-05", 0, "Gift · Free night Cat 1-4 · Award Gifted"), row("2026-10-04", 0, "Guest of Honor Gifting Credit"))
        self.assertEqual([(g["date"], g["nights"]) for g in lk.gifts(led)], [("2026-10-05", 1)])


class PaidFlights(unittest.TestCase):
    FLIGHT = dict(kind="flight", cabin="business", hours=9, overnight=True, normalized=2000)

    def test_a_low_cost_airline_needs_no_email(self):
        led, txns = ledger(), [charge("2026-02-01", 80.5, "RYANAIR LTD"), charge("2026-02-02", 900.0, "EXAMPLE AIRLINES", "t2")]
        apply(led, lk.low_cost(led, txns, TODAY))
        self.assertEqual([c["amount"] for c in lk.charges(led, txns, TODAY)], [900.0])
        self.assertEqual(lk.profile(led)["flights"]["short"]["cabin"], "economy")

    def test_a_cabin_without_a_paid_flight_is_an_assumption_until_one_is_found(self):
        led = ledger([trip("far", **self.FLIGHT, fallback=600, priced_cabin="economy")])
        self.assertEqual(lk.assumed(led), {"far": "economy"})
        self.assertEqual(lk.prices(led, TODAY)["trips"], [])
        apply(led, [paid("long", kind="flight", cabin="economy", hours=8, overnight=False, price=440)])
        self.assertEqual((lk.assumed(led), lk.prices(led, TODAY)["trips"]), ({}, []))

    def test_a_better_cabin_found_later_brings_the_price_back(self):
        led = ledger([paid("long", kind="flight", cabin="business", hours=8, overnight=True, price=2400)],
                     [trip("far", **self.FLIGHT, fallback=600, priced_cabin="economy")])
        out = lk.prices(led, TODAY)
        self.assertEqual([(t["do"], t["cabin"]) for t in out["trips"]], [("same", "business")])
        apply(led, out["operations"])
        self.assertEqual([(r["fallback"], r["priced_cabin"]) for r in led["redemptions"]], [(2000, "business")])
        self.assertEqual(lk.prices(led, TODAY)["trips"], [])

    def test_a_charge_searched_in_vain_is_settled_only_with_the_places(self):
        self.assertIn("places", lk.check_booking({"status": "not_found", "charges": ["2026-02-02 900.00"]}))
        led, txns = ledger(), [charge("2026-02-02", 900.0, "EXAMPLE AIRLINES")]
        apply(led, [paid("lost", kind="flight", name="Example Airlines", status="not_found", charges=["2026-02-02 900.00"], note="email, calendar, airline account")])
        self.assertEqual((lk.charges(led, txns, TODAY), len(lk.not_found(led)), lk.profile(led)["flights"]), ([], 1, {}))

    def test_what_is_found_later_completes_a_stay(self):
        led = ledger([paid("a", purpose="sleep")])
        apply(led, [{**paid("a", purpose="sleep", price=150), "confidence": "likely"}])
        self.assertEqual([b.get("price") for b in lk.bookings(led)], [150])


class Sellers(unittest.TestCase):
    def test_a_booking_site_that_names_what_it_sold(self):
        self.assertEqual([lk.kind_of({"description": d}) for d in ("BKG*BOOKING.COM FLIGHT", "Hotel at Booking.com", "Hilton Honors by Point", "Hilton Honors by Points", "HILTON PARIS")],
                         ["flight", "hotel", None, None, "hotel"])

    def test_the_question_names_the_program_the_seller_named(self):
        import report_data as rd
        names = rd.Names(ledger(), {"valuations": {"programs": {"hilton-honors": {"name": "Hilton Honors"}}}})
        t = {"description": "Hilton Hotels", "merchant": "Hilton Honors by Point", "amount": 640.0, "date": "2026-03-01"}
        q = rd._seller_question(t, ledger(), names)
        self.assertTrue(q.startswith("Hilton Honors points were bought for $640.00"), q)
        self.assertIn("Which program", rd._seller_question({**t, "merchant": "POINTS.COM"}, ledger(), names))


class ShortHistories(unittest.TestCase):

    def test_a_stay_without_a_payment_is_asked_about_until_the_points_are_found(self):
        stay = paid("city", status="no_payment", name="Hotel City", starts_on="2025-09-10", ends_on="2025-09-13")
        led = ledger([stay])
        self.assertEqual([b["name"] for b in lk.unexplained(led)], ["Hotel City"])
        self.assertEqual(lk.profile(led).get("hotels", []) or [], [])
        apply(led, [trip("hotel-city", starts_on="2025-09-10", ends_on="2025-09-13")])
        self.assertEqual(lk.unexplained(led), [])
        self.assertIn("no_payment is a hotel stay", lk.check_booking({"kind": "hotel", "status": "no_payment", "name": "Hotel City"}))

    def test_a_site_with_twelve_months_leaves_a_gap_that_is_searched(self):
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC])
        plan(led, activity_read(covered=["2025-12-09", "2026-12-09"]))
        self.assertEqual([h["shown_from"] for h in lk.short_histories(led)], ["2025-12-09"])
        led = ledger([HYATT_INV, HYATT_ACC, HYATT_SRC])
        plan(led, activity_read())
        self.assertEqual(lk.short_histories(led), [])


class Texts(unittest.TestCase):

    def test_every_way_to_an_answer_is_described(self):
        import progress as pg
        text = (Path(__file__).resolve().parent.parent / "shared/references/finding-answers.md").read_text(encoding="utf-8")
        self.assertEqual([k for k in pg.FIND if f"`{k}`" not in text], [])


if __name__ == "__main__":
    unittest.main()
