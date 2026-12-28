"""What the person would have paid is found in what they paid before, and nobody is asked about it. Made-up data.
python3 -m unittest discover -s tests"""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_progress import HYATT_ACC, HYATT_INV, HYATT_SRC, activity_read, apply, ledger, plan  # noqa: E402
import fpledger as fl  # noqa: E402
import lookups as lk  # noqa: E402
import report  # noqa: E402
import report_page  # noqa: E402

TODAY = dt.date(2026, 12, 9)


def paid(ident, **b):
    b = {"kind": "hotel", "status": "taken", "name": f"Hotel {ident}", "nights": 1, "rooms": 1, "currency": "USD", **({"purpose_why": "An early flight the next morning"} if b.get("purpose") == "sleep" else {}), **b}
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
        self.assertFalse([k for h in hotels.values() for k in h if "night" in k])  # no amount of money is a level
        self.assertEqual((hotels["sleep"]["stars"], hotels["rest"]["stars"]), (4, 5))

    def night(self, ident, own, prices, **more):
        return trip(ident, nights=1, normalized=own, price_source="estimate", price_from={"site": "Google Hotels", "local": {"place": ident, "stars": [4], "prices": prices}}, **more)

    def priced(self, led):
        out = lk.prices(led, TODAY)
        apply(led, out["operations"])
        return {t["trip"]: t["do"] for t in out["trips"]}, {r["id"]: r.get("fallback") for r in led["redemptions"]}

    def test_the_level_is_local_in_a_cheap_and_in_an_expensive_city(self):
        cheap, dear = [20, 25, 30, 35, 40], [200, 250, 300, 350, 400]  # the same class of hotel, ten times the price
        led = ledger(HOTELS, [self.night(i, own, prices, purpose="sleep") for i, own, prices in
                              (("cheap-good", 28, cheap), ("cheap-grand", 90, cheap), ("dear-good", 280, dear), ("dear-grand", 900, dear))])
        self.assertEqual(self.priced(led), ({"cheap-good": "same", "cheap-grand": "level", "dear-good": "same", "dear-grand": "level"},
                                            {"cheap-good": 28, "cheap-grand": 30, "dear-good": 280, "dear-grand": 300}))

    def test_where_their_choices_stood_is_carried_over_and_not_what_they_paid(self):
        prices, city = [100, 200, 300, 400, 500], dict(purpose="base", stars=5)
        paid_for = [paid(f"c{i}", price=p, local_rank=r, **city) for i, (p, r) in enumerate(((60, .7), (700, .75), (90, .8)))]
        led = ledger(paid_for, [self.night("grand", 900, prices, purpose="base")])
        self.assertEqual(self.priced(led)[1], {"grand": 400})
        page = report.build(copy.deepcopy(led), TODAY)["page"]
        self.assertIn("because this was a city or a road trip: the price that is higher than at 75% of 5 four-star hotels in grand on those dates. That is where the hotels you pay for "
                      "on such trips stand.", report_page.Page(page).price_text(page["trips"][0]))
        led = ledger(paid_for[:2], [self.night("grand", 900, prices, purpose="base")])  # two stays show no level yet
        self.assertEqual(self.priced(led)[1], {"grand": 300})
        self.assertEqual(lk.reason(led, led["redemptions"][0])["from"], "usual")
        led = ledger(paid_for, [self.night("near", 410, [100, 200, 300, 330, 350, 400, 420, 500], purpose="base"), self.night("alone", 900, [100, 200], purpose="base")])
        self.assertEqual(self.priced(led)[1], {"near": 410, "alone": 900})  # hardly above the level; too few to compare with

    def test_a_hotel_that_was_the_reason_keeps_its_price_and_the_others_need_the_local_ones(self):
        led = ledger(HOTELS, [trip("spa", purpose="rest", nights=2, normalized=7000), trip("airport", purpose="sleep", nights=1, normalized=39)])
        self.assertEqual(self.priced(led), ({"spa": "same", "airport": "local"}, {"spa": 7000, "airport": None}))

    def test_two_free_nights_on_one_date_are_two_rooms(self):
        led = ledger([self.night("two", 700, [100, 110, 120, 130, 140], purpose="sleep", certificates=2, points=0)])
        self.assertEqual(self.priced(led)[1], {"two": 240})

    def test_a_day_far_above_its_neighbours_is_not_the_price(self):
        days = {(dt.date(2027, 3, 1) + dt.timedelta(days=i)).isoformat(): 100 + i for i in range(28)}
        fair = {**days, "2027-03-15": 520, "2027-03-16": 560, "2027-03-17": 500}
        day, price, high = lk.typical_night(fair, "2027-03-16")
        self.assertEqual((price < 130, high), (True, ["2027-03-15", "2027-03-16", "2027-03-17"]))
        self.assertLess(dt.date.fromisoformat(day).isocalendar()[2], 7.5)
        self.assertIsNone(lk.typical_night({"2027-03-16": 560}, "2027-03-16"))
        seen = {"site": "Google Hotels", "from": "2027-03-16", "to": "2027-03-17", "amount": 560, "currency": "USD", "around": fair}
        with self.assertRaisesRegex(fl.LedgerError, "far above the days around it"):
            ledger([trip("inn", price_from=seen)])
        one = trip("inn", nights=1, starts_on="2026-03-17", ends_on="2026-03-18", price_source="estimate", price_from={"site": "Google Hotels", "from": "2027-03-16"})
        self.assertEqual([r["id"] for r in lk.one_date(ledger([one]))], ["inn"])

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
        self.assertEqual([(b["starts_on"], b["nights"], b["price"]) for b in got], [("2026-10-04", 3, None)])  # the hotel's bill: dinners are in it
        early = lk.stays(led, [charge("2026-09-20", 900.0, "SAMPLE BAY RESORT HOTEL"), *txns], TODAY)
        self.assertEqual([(b["price"], b["price_from"]) for b in early], [(900.0, "prepaid")])

    def test_what_was_paid_at_the_hotel_is_not_the_price_of_the_room(self):
        stay = dict(purpose="rest", nights=2, starts_on="2026-03-01", ends_on="2026-03-03", price=800, charges=["2026-03-03 800.00", "2026-03-03 40.00"])
        self.assertNotIn("rest", lk.profile(ledger([paid("bay", **stay)]))["hotels"])
        self.assertNotIn("rest", lk.profile(ledger([paid("two", **{**stay, "charges": ["2026-03-01 380.00", "2026-03-01 420.00"]})]))["hotels"])  # two rooms, or two cards
        led = ledger([paid("bay", **stay)])
        self.assertEqual([b["id"] for b in lk.without_room_price(led)], ["bay"])  # its bill is looked for
        apply(led, [{**paid("bay", **{**stay, "price": 500, "price_from": "bill"}), "confidence": "likely"}])
        self.assertEqual((lk.profile(led)["hotels"]["rest"]["stays"], lk.without_room_price(led)), (1, []))
        self.assertIn("rest", lk.profile(ledger([paid("early", **{**stay, "charges": ["2026-01-05 800.00"]})]))["hotels"])  # paid in advance

    def test_one_night_alone_is_no_stopover(self):
        self.assertIsNone(lk.purpose({"nights": 1}))
        with self.assertRaisesRegex(fl.LedgerError, "one night alone proves nothing"):
            ledger([paid("falls", purpose="sleep", purpose_why=None, price=300)])
        self.assertEqual(lk.profile(ledger([paid("falls", price=300)]))["hotels"], {})  # not clear what it was for: not compared
        old = ledger([paid("falls", purpose="sleep", price=300)])
        del old["observations"][0]["value"]["purpose_why"]  # recorded before the reason was asked for
        self.assertEqual(lk.profile(old)["hotels"], {})

    def test_a_converted_price_names_the_rate_its_day_and_its_source(self):
        with self.assertRaisesRegex(fl.LedgerError, "fx_on"):
            ledger([paid("x", price=100, currency="EUR", fx_rate=1.1)])
        seen = {"site": "Google Hotels", "seen_on": "2026-12-01", "amount": 100, "currency": "EUR", "fx_rate": 1.1, "fx_source": "ECB"}
        for day, ok in (("2026-11-30", True), ("2026-08-01", False), ("2026-12-02", False)):
            if ok:
                ledger([trip("inn", price_from={**seen, "fx_on": day})])
            else:
                with self.assertRaisesRegex(fl.LedgerError, "rate of the day the price was seen"):
                    ledger([trip("inn", price_from={**seen, "fx_on": day})])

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

    def test_an_authorized_users_trips_are_not_the_persons(self):
        led = ledger()
        txns = [{**charge("2026-02-01", 80.5, "RYANAIR LTD"), "paid_by": "other"}, {**charge("2026-02-02", 90.0, "RYANAIR LTD", "t2"), "paid_by": "owner"}]
        self.assertEqual([c["amount"] for c in lk.charges(led, txns, TODAY)], [90.0])
        apply(led, [paid("a", kind="flight", cabin="economy", hours=2, price=80.5, name="Ryanair", charges=["2026-02-01 80.50"]),
                    paid("b", kind="flight", status="other_account", name="Example Air", charges=["2026-02-01 80.50"], note="own page")])
        self.assertEqual(lk.profile(led)["flights"]["short"]["flights"], 1)
        apply(led, lk.by_others(led, txns, TODAY))
        self.assertEqual(lk.profile(led)["flights"], {})
        self.assertEqual({b["status"] for b in lk.bookings(led)}, {"taken"})
        self.assertEqual(lk.by_others(led, txns, TODAY), [])

    def test_who_pays_with_a_card_is_found_out_before_its_flights_are_the_persons(self):
        led = ledger([{"op": "add_inventory", "id": "a", "kind": "card", "label": "A", "person": "me"}, {"op": "add_card", "id": "a", "person": "me", "nickname": "A", "segment": "personal"}])
        txns = [{**charge("2026-02-01", 80.5, "RYANAIR LTD"), "account_id": "card:a"}]
        self.assertEqual(lk.payer_unknown(led, txns), ["a"])
        self.assertEqual(lk.payer_unknown(led, [{**txns[0], "paid_by": "owner"}]), [])
        self.assertEqual(len(lk.low_cost(led, txns, TODAY)), 1)

        def says(value):
            apply(led, [{"op": "observe", "subject": "card:a", "field": "other_users", "value": value, "source": {"kind": "person"}, "as_of": TODAY.isoformat(), "confidence": "confirmed"}])
        import report_data as rd
        q = [m for m in rd.not_on_the_cards_page(led, {"cards": {}}, rd.Names(led, {"cards": {}, "programs": {}}), txns, TODAY, []) if m["kind"] == "who_pays"]
        self.assertIn("you gave the card to", q[0]["ask"])  # a relative can have the card without being an authorized user
        apply(led, lk.low_cost(led, txns, TODAY))
        self.assertEqual(lk.by_others(led, txns, TODAY), [])
        says(False)
        self.assertEqual(lk.by_others(led, txns, TODAY), [])  # corrected later the same day: the last answer counts
        says(True)
        late = lk.by_others(led, txns, TODAY)  # known only after the flight was recorded
        self.assertEqual([o["value"]["status"] for o in late], ["not_found"])
        done = copy.deepcopy(led)
        apply(done, late)
        self.assertEqual((lk.profile(done)["flights"], lk.by_others(done, txns, TODAY)), ({}, []))
        led["observations"] = [o for o in led["observations"] if not o["subject"].startswith("paid_trip:")]
        self.assertEqual((lk.payer_unknown(led, txns), lk.low_cost(led, txns, TODAY)), ([], []))
        self.assertEqual([c["shared"] for c in lk.charges(led, txns, TODAY)], [True])
        self.assertEqual(len(lk.low_cost(led, [{**txns[0], "paid_by": "owner"}], TODAY)), 1)

    def test_an_authorized_users_spending_still_counts_for_the_card(self):
        """The points are the account owner's, whoever pays: only the trips are left out."""
        import spend
        led = ledger([{"op": "add_inventory", "id": "shared", "kind": "card", "label": "Shared", "person": "me"},
                      {"op": "add_card", "id": "shared", "person": "me", "nickname": "Shared", "segment": "personal",
                       "finance_link": {"app": "cardstore", "account_id": "card:shared"}}])
        accounts = {"card:shared": {"account_id": "card:shared", "name": "shared", "scope": "all", "complete": True, "coverage": {"from": "2026-01-01", "to": "2026-12-31"}}}
        def total(who):
            txns = [{**charge("2026-02-01", 300.0, "EXAMPLE AIRLINES"), "account_id": "card:shared", "pending": False, "category": None, "paid_by": who}]
            return spend.summarize(led, {"cards": {}}, accounts, txns, 2026, TODAY)["personal"]["spend"], len(lk.charges(led, txns, TODAY))
        self.assertEqual([total("other"), total("owner"), total(None)], [(300.0, 0), (300.0, 1), (300.0, 1)])

    def test_travel_on_a_business_card_may_be_an_employees(self):
        led = ledger([{"op": "add_inventory", "id": "work", "kind": "card", "label": "Work", "person": "me"},
                      {"op": "add_card", "id": "work", "person": "me", "nickname": "Work", "segment": "business"}])
        txns = [{**charge("2026-02-01", 80.5, "RYANAIR LTD"), "account_id": "card:work"}, charge("2026-02-02", 90.0, "RYANAIR LTD", "t2")]
        self.assertEqual([o["value"]["price"] for o in lk.low_cost(led, txns, TODAY)], [90.0])
        self.assertEqual([c["business"] for c in lk.charges(led, txns, TODAY)], [True, False])
        self.assertTrue(lk.on_business(led, txns, ["2026-02-01 80.50"]))
        self.assertFalse(lk.on_business(led, txns, ["2026-02-01 80.50", "2026-02-02 90.00"]))
        import report_data as rd
        apply(led, [paid("hotel", status="not_found", name="Hotel Example", charges=["2026-02-01 1200.00"], note="email, calendar")])
        bill = {**charge("2026-02-01", 1200.0, "HOTEL EXAMPLE"), "account_id": "card:work"}
        self.assertTrue(lk.on_business(led, [bill], ["2026-02-01 1200.00"]))
        self.assertEqual(lk.profile(led)["hotels"], {})

    def test_a_cabin_without_a_paid_flight_is_an_assumption_until_one_is_found(self):
        led = ledger([trip("far", **self.FLIGHT, fallback=600, priced_cabin="economy")])
        self.assertEqual(lk.assumed(led), {"far": ("economy", "none")})
        self.assertEqual(lk.prices(led, TODAY)["trips"], [])
        apply(led, [paid("day", kind="flight", cabin="economy", hours=10, overnight=False, price=440)])
        self.assertEqual(lk.assumed(led), {"far": ("economy", "none")})  # a day in economy says nothing about a night
        apply(led, [paid("night", kind="flight", cabin="economy", hours=10, overnight=True, price=440)])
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


def award(ident, cabin, hours, overnight, **more):
    return trip(ident, kind="flight", cabin=cabin, hours=hours, overnight=overnight, **{"normalized": 2000, "description": f"{ident} · {cabin}", **more})


class CabinPattern(unittest.TestCase):
    """Economy by day up to eight hours, premium economy a little above, a bed for the night or much longer."""
    AWARDS = [award("day9", "premium_economy", 9, False), award("day14", "business", 14, False), award("night7", "business", 7.5, True), award("night14", "business", 14, True),
              award("friend", "business", 24, True, for_guest=True), award("day7", "business", 7, False)]
    MONEY = [paid("day8", kind="flight", cabin="economy", hours=8.1, overnight=False, price=440), paid("seat", kind="flight", cabin="extra_legroom", hours=6.2, overnight=False, price=570)]
    HOTEL = [paid("spa", purpose="rest", price=900, nights=2, stars=4)]

    def cabins(self, *money):
        led = ledger(self.AWARDS, list(money))
        return {r["id"]: lk.cabin_without_points(led, r) for r in led["redemptions"]}

    def test_length_and_night_decide_the_cabin(self):
        got = self.cabins(*self.MONEY, *self.HOTEL)
        self.assertEqual(got["day7"], ("economy", "paid"))
        self.assertEqual(got["day9"], ("premium_economy", "points"))
        self.assertEqual({got[k] for k in ("day14", "night7", "night14", "friend")}, {("business", "points")})

    def test_without_spending_on_comfort_a_seat_on_points_is_a_treat(self):
        got = self.cabins(self.MONEY[0])
        self.assertEqual({v for k, v in got.items() if k != "day7"}, {("economy", "none")})

    def test_one_answer_holds_for_all_flights_of_the_kind(self):
        led = ledger(self.AWARDS, self.MONEY, self.HOTEL)
        apply(led, [{"op": "observe", "subject": "question:cabin:overnight:business", "field": "answer", "value": "Premium economy", "source": {"kind": "person"},
                     "as_of": "2026-12-09", "confidence": "confirmed"}])
        got = {r["id"]: lk.cabin_without_points(led, r) for r in led["redemptions"]}
        self.assertEqual({got[k] for k in ("night7", "night14", "friend")}, {("premium_economy", "said")})
        self.assertEqual(got["day14"], ("business", "points"))
        self.assertNotIn("night7", lk.assumed(led))


class PriceSentences(unittest.TestCase):
    """The line under a trip's prices is whole sentences: from where, for which dates, and what decided the fallback price."""
    SEEN = {"site": "Google Hotels", "seen_on": "2026-12-01", "from": "2027-02-03", "to": "2027-02-04", "amount": 160, "currency": "EUR", "fx_rate": 1.1, "fx_on": "2026-11-30", "fx_source": "ECB"}

    def text(self, led):
        page = report.build(copy.deepcopy(led), TODAY)["page"]
        return report_page.Page(page).price_text(page["trips"][0]), report_page.render(page)

    def test_the_same_hotel_says_from_where_when_and_why(self):
        lost = {**paid("lost"), "value": {"status": "not_a_trip", "charges": ["2026-02-02 90"]}}  # it has no kind
        led = ledger(HOTELS, [lost], [trip("inn", purpose="sleep", nights=1, normalized=176, fallback=176, starts_on="2026-02-04", ends_on="2026-02-05", price_source="estimate",
                                   price_from={**self.SEEN, "local": {"place": "Lisbon", "stars": [4], "prices": [150, 155, 160, 170, 180]}})])
        self.assertEqual(self.text(led)[0], "The prices are estimates. The normalized price is from Google Hotels, looked up on Dec 1, 2026, for Feb 3 to 4, 2027. It was €160 a night, at $1.10 for €1 (ECB, Nov 30, 2026). "
                         "Prices for past dates are not shown, so it is the same weekday a year later. "
                         "The fallback price is the same: for a night on the way it is not above your level among 5 four-star hotels in Lisbon on those dates.")

    def test_a_cheaper_hotel_is_named_with_its_city_only_when_it_was_used(self):
        led = ledger(HOTELS, [trip("inn", purpose="sleep", nights=1, normalized=400, fallback=150, price_source="looked_up", starts_on="2027-02-03", ends_on="2027-02-04",
                                   price_from={**self.SEEN, "amount": 364, "instead": {"of": "Plain Hotel", "place": "Lisbon"}})])
        self.assertIn("for your dates.", self.text(led)[0])
        self.assertIn("The fallback price is lower: Plain Hotel in Lisbon, $150 a night.", self.text(led)[0])

    def test_a_lower_price_and_a_busy_date_are_explained(self):
        around = {**{f"2027-02-{d:02d}": 200 for d in range(1, 13)}, "2027-02-03": 600}
        led = ledger(HOTELS, [trip("inn", purpose="sleep", nights=1, normalized=220, fallback=110, starts_on="2026-02-04", ends_on="2026-02-05", price_source="estimate",
                                   price_from={**self.SEEN, "from": "2027-02-04", "to": "2027-02-05", "amount": 200, "around": around, "local": {"place": "Lisbon", "stars": [4], "prices": [80, 90, 100, 120, 130]}})])
        text = self.text(led)[0]
        self.assertIn("this is the typical price of 12 days around the same date a year later. On Feb 3, 2027 it was €600, far above the other days.", text)
        self.assertIn("The fallback price is lower, $110 a night, because this was a night on the way: the middle price of 5 four-star hotels in Lisbon on those dates.", text)

    def test_a_flight_names_the_ticket_and_the_cabin(self):
        led = ledger([paid("f", kind="flight", cabin="economy", hours=2, overnight=False, price=90, starts_on="2026-01-02", route="AAA–BBB")],
                     [trip("aaa-bbb", kind="flight", cabin="economy", hours=2, overnight=False, normalized=80, fallback=80, priced_cabin="economy", price_source="estimate",
                           price_from={"site": "Google Flights", "of": "Sample Air", "from": "2027-05-01", "to": "2027-05-08"})])
        self.assertIn("The normalized price is half of the cheapest economy return ticket with Sample Air, from Google Flights for May 1 to 8, 2027.", self.text(led)[0])
        self.assertIn("The fallback price is for economy, which you pay for on short flights.", self.text(led)[0])

    def test_an_older_note_reads_as_sentences(self):
        for old, new in (("The price of the same hotel: you have paid up to 180 a night for a night on the way (2 paid stays). Google Hotels, same weekday next year; cheaper: Plain Hotel",
                          "The price is from Google Hotels, for the same weekday a year later."),
                         ("Google Hotels, same dates; cheaper: Plain Hotel nearby", "The price is from Google Hotels, for your dates."), ("Total in the booking email", "Total in the booking email."), (None, "")):
            self.assertEqual(lk.plain_note(old), new)
        led = ledger([trip("inn", purpose="sleep", nights=1, normalized=176, fallback=176, price_source="estimate", price_note="Seen on a website")])
        self.assertIn("Seen on a website. The fallback price is the same.", self.text(led)[0])

    def test_an_unknown_booking_date_is_said_once(self):
        led = ledger([trip("inn", nights=1, starts_on="2026-02-04", ends_on="2026-02-05", booked_approx=True)])
        page = self.text(led)[1]
        self.assertIn("Booking date not on record, counted in May 2026", page)
        self.assertNotIn("Booked May 2026", page)

    def test_the_nights_are_named_once(self):
        page = self.text(ledger([trip("inn", description="Inn · 2 nights", nights=2)]))[1]
        self.assertNotIn("2 nights · 2 nights", page)

    def test_the_parts_of_a_price_are_checked(self):
        for bad in ({"seen_on": "2026-12-01"}, {"site": "x", "from": "3 May"}, {"site": "x", "amount": 5}, {"site": "x", "seen_on": "2026-12-01", "from": "2026-08-01"}, {"site": "x", "cheaper": "y"}, {"site": "x", "instead": {"place": "Rome"}}):
            with self.assertRaises(fl.LedgerError, msg=str(bad)):
                ledger([trip("inn", price_from=bad)])


class SomebodyElse(unittest.TestCase):
    P2 = {"op": "add_person", "id": "p2", "name": "Ann", "consent": {"given": False, "found_in": ["email"]}}

    def trace(self, person="p2", **more):
        return {"op": "observe", "subject": "found:p2/move", "field": "trace", "person": person, "as_of": "2026-12-01", "confidence": "confirmed", "source": {"kind": "email"},
                "value": {"what": "points_moved", "program": "world-of-hyatt", "text": "5,000 points moved to Ann", **more}}

    def test_found_but_not_connected_opens_no_account(self):
        account = {"op": "add_account", "id": "theirs", "person": "p2", "program": "world-of-hyatt", "nickname": "Hyatt", "unit": "points"}
        led = ledger([self.P2, self.trace(), {**trip("x"), "person": "p2"}])
        self.assertEqual([p["id"] for p in lk.not_connected(led)], ["p2"])
        self.assertEqual(len(lk.traces(led, "p2")), 1)
        for op in (account, {"op": "add_card", "id": "c", "person": "p2", "nickname": "Card"},
                   {"op": "add_inventory", "id": "i", "kind": "program", "label": "Hyatt", "person": "p2"}):
            with self.assertRaises(fl.LedgerError):
                apply(led, [op])
        with self.assertRaises(fl.LedgerError):
            apply(ledger(), [self.P2, account])
        apply(led, [{"op": "connect_person", "person": "p2", "on": "2026-12-09"}, account])
        self.assertEqual(lk.not_connected(led), [])

    def test_a_person_needs_consent_or_a_place_where_they_were_found(self):
        for consent in ({"given": False}, {"given": False, "found_in": []}, {}):
            with self.assertRaises(fl.LedgerError):
                apply(ledger(), [{**self.P2, "consent": consent}])

    def test_a_wrong_trace_is_refused(self):
        led = ledger([self.P2])
        for op in (self.trace(person="me"), self.trace(what="gossip"), self.trace(text=""), self.trace(member_number="1")):
            with self.assertRaises(fl.LedgerError):
                apply(led, [op])

    def test_nights_between_flights_without_a_hotel_are_noticed(self):
        fly = lambda i, route, day, **k: paid(i, kind="flight", cabin="economy", route=route, starts_on=day, hours=4, overnight=False, **k)  # noqa: E731
        led = ledger([fly("a", "BCN–MLE", "2026-03-01"), fly("b", "MLE–DOH–BCN", "2026-03-06"), fly("c", "BCN–LIS", "2026-03-10"), fly("d", "LIS–BCN", "2026-03-12"),
                      paid("lis", purpose="base", starts_on="2026-03-10", ends_on="2026-03-12", nights=2, price=300)])
        self.assertEqual([(g["place"], g["from"], g["nights"]) for g in lk.nights_without_a_stay(led)], [("MLE", "2026-03-01", 5)])

    def test_a_booking_in_another_account_is_settled_only_with_the_page_that_was_read(self):
        self.assertIn("other_account", lk.check_booking({"kind": "hotel", "status": "other_account", "charges": ["2026-02-02 900.00"]}))


class Texts(unittest.TestCase):

    def test_every_way_to_an_answer_is_described(self):
        import progress as pg
        text = (Path(__file__).resolve().parent.parent / "shared/references/finding-answers.md").read_text(encoding="utf-8")
        self.assertEqual([k for k in pg.FIND if f"`{k}`" not in text], [])


if __name__ == "__main__":
    unittest.main()
