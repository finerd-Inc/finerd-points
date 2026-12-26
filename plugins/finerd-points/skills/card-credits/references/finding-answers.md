# Finding the answers yourself

The step `look_up` lists what the report still lacks. Each entry has a `find`: the way to its answer, below. Go through all
of them before you write to the person. Order: what is saved already, then their email, then pages where they are signed
in, then the web. Sites that need a new sign-in are collected and asked for once, all together.

Record what you find with its source. Searched everywhere and found nothing:
`{"op":"observe","subject":"question:<id>","field":"looked","value":["email","Priority Pass visit history"],…}` with
the places you really looked at. The report then names the gap and the search is not repeated. Never put a question to the
person that has no `ask`: they do not remember lounge visits, card dates or what a hotel would have cost.

`python3 scripts/lookups.py --ledger <folder>/ledger.json` shows what the saved data says already: `charges` (hotel and
flight charges nobody has looked up), `stays` (paid nights the hotel programs list, with their price), `profile` (what the
person books), `prices`, `hidden_cards`, `gifts`, `phone_bills`, `held_since`.

## `paid`: trips paid with money
They show what this person buys when it is their own money, so all of them count, also the ones without any points. Finish them
before you price anything: the step stays open until `charges` is empty, even when every trip has a price already.
1. `stays` are ready to record: judge only the purpose. `points_flow.py propose` records low-cost airlines (Ryanair, Wizz Air, Vueling,
   easyJet and others): they sell economy, so the charge itself is the answer.
2. The rest of `charges`, the largest airline and travel portal charges first. For each, in this order:
   - the email around its date, at every address: the airline, the hotel, Booking.com, Airbnb, the bank's travel portal. Search for the
     purchase, the e-ticket, the receipt and the reminder before the trip. Take only the fields below; never open messages that are not a booking;
   - the calendar of every address: Gmail writes flights and stays there by itself, with route, times and hotel, also when the mail is hard to find;
   - a receipt attached to the email, when its text does not name the cabin. Ask before you download it;
   - the program histories: a hotel or an airline there names the seller, and often the city or the dates;
   - the bookings page: the bank's travel portal (Amex Travel, Chase Travel, Bilt Travel), the airline's own account, Booking.com, Airbnb. Open the
     portal's trips while you are signed in to that bank, and ask for all the other sign-ins once, together.
3. The cabin comes from the ticket. A fare that no better cabin could have (an 8-hour flight for 220) shows economy too: confidence `likely`, and say so in `note`.
4. Record each one. Searched everywhere and not found: `status` `not_found`, its `charges`, the seller as `name`, and in `note` the places you
   searched. The report names it, and it is not searched again.
```json
{"op":"observe","subject":"paid_trip:lisbon-2026-03","field":"booking","value":{"kind":"hotel","status":"taken",
 "name":"Hotel Example","place":"Lisbon","starts_on":"2026-03-03","ends_on":"2026-03-05","nights":2,"rooms":1,
 "price":310,"currency":"USD","stars":4,"purpose":"base","charges":["2026-02-11 310.00"]},
 "source":{"kind":"email","name":"Booking email"},"as_of":"2026-12-26","confidence":"confirmed"}
```
- `status`: `taken`, `ahead`, `cancelled`, `no_payment` (see `older`), `not_found`, `not_a_trip` (dinner, spa, parking, a refund). `for_guest` true: booked for somebody
  else; it says nothing about the person's own taste. No names of other travellers and no booking numbers.
- The payment lines of the confirmation: money from a wallet (Bilt Cash, Uber Cash, a travel bank) is a trip paid with rewards as well.
  Add it with `add_redemption`: that program, `points` 0, `wallet_credit` and `fallback` the amount taken off. A card's hotel credit is a used credit, not a trip.
- `price` is the whole stay or ticket with taxes, before credits. A stay that was refunded is `cancelled`.
- A flight has `route`, `cabin` (economy, extra_legroom, premium_economy, business, first), `hours`, `overnight`, `travellers`.
- `charges`: every charge it covers, `date amount` as `charges` prints them. They then leave the list.

**Purpose of a hotel** (`purpose`, also on every hotel trip on points; judge it from the dates, the place and the hotel):

| Value | When |
|---|---|
| `rest` | The hotel is part of the trip: a resort, a spa, a view, several nights to enjoy it |
| `base` | A city or a road trip: a good place to come back to |
| `sleep` | One night on the way: an airport, an early flight, a stopover |
| `long_stay` | Weeks in one place, a rented flat |

## `price`: what the person would have paid without points
First the fair price (`normalized`), then `fallback`. Both for the same number of people, rooms and nights, taxes included.
- **Fair price of a hotel:** the same hotel and room, the same dates. Dates that are past: 52 weeks later, so that weekdays and season
  match, and look whether a fair, a match or a holiday lifts one of the two years.
- **Fair price of a flight:** half of the cheapest return ticket in the same cabin with no more stops and about the same travel
  time. A single ticket is often priced far above half a return, and nobody pays that who has a choice. Results marked with two cabins
  are not the same cabin.
- **Without points:** `points_flow.py propose` fills it in wherever the trip is at the level the person pays for. For the others
  `price.level` says what to look for:
  - a hotel: the middle price of the hotels near the same place with those stars and that guest score, for the same nights. Use the person's level,
    never their old amount: 300 a night buys something else in another city or month;
  - a flight: the cabin named in `price.cabin`, priced as above. It is the cabin they pay for on such flights. A cabin they had only with
    points is no proof that they would pay for it: then it is the best cabin they ever paid for, else economy. Record that
    cabin as `priced_cabin`. With `price.assumed` no flight like this one paid with money was found: the report calls the cabin an assumption by itself.
    Flights found later can show another cabin; then the trip comes back here to be priced again. The price of the seat they flew stays in `normalized`.
- What a paid trip cost is no limit to what they would pay, and one cheap night does not make a taste. With few paid trips the report calls the price an estimate.
- Google Hotels and Google Flights show both without a sign-in. Read the currency on the page; it can differ from the one you asked for.
- Record `price_source` (`looked_up` for the real dates, else `estimate`) and a short `price_note`: where, which dates, which hotel or airline.
  Never take a price from an earlier report.
- Only a price the person names themself is `person`. Do not ask for it; they can change every price on the report page.

## `lounge`: lounge visits
1. Priority Pass, signed in: the visit history lists date, lounge and guests. A person can have one membership per card; the
   mail that announced it, or its address, says which card it belongs to. Read each.
2. Other lounges: the bank's own lounge page or app, the airline's list of used passes, card charges for guests.
3. Email: a visit receipt or a confirmation. A survey about the membership does not prove a visit.
4. Record per card and year `actual_visits` and `confirmed_guest_visits` (`record-shapes.md`); 0 only when a history was read to its end.
   A guest is confirmed by the history, or `inferred_guest_visits` when the ticket of that day was for two.

## `cash_back`: rewards taken as money
Record per card and year `card:<id>` `redeemed_value_<year>`: what was redeemed, not what was earned; 0 when the page says 0.
- Bank of America: the rewards page → Credit card rewards → Summary → Filter by → Previous year shows every card at once.
- Chase: the saved transactions; a redemption on a cash-back card is booked as `Statement Credit Adjustment` and is counted by itself.
- Another bank: its yearly rewards summary, else the credits in the transactions.

## `hidden_card`: a card no sign-in has shown
Points arrive every month from a card that is not in the ledger. The bank has it under another sign-in: a second profile, often
the business one. The email shows a second address the bank writes to. Put it in the one sign-in message («Chase, with your
other sign-in»). Then read the card like any other. When the person cannot open it, record the search as `looked`.

## `gift` and other trips that a history does not show
- A free night given away: the hotel's booking emails after that day, also at the person's other addresses. Record the stay as a trip with
  `for_guest`, `certificates` and `points` 0.
- Money from a wallet (Bilt Cash, Uber Cash, a travel bank) that paid for a trip: `wallet_credit`, from the booking email or the wallet's activity.

## `older`: months a site no longer shows
Some programs show only the last 12 months. For the time before, in this order:
1. The program's emails of those months: account summaries, points receipts, booking and stay emails, also at the person's other addresses.
2. The other side: transfers to this program in a bank's history, points bought from a seller, taxes of an award on a card.
3. Older statements of the bank or program, where the site has them as files; an export or a balance service the person already uses.
4. The city: a flight, a train or many card charges in a place, with no hotel on record for those nights, point to a stay on points.
   Ride receipts of those days (Bolt, Uber, Cabify, a taxi app) name the hotel: it is where the last ride to the airport starts. A
   lounge visit gives the travel day. The calendar can name it too, when it is connected.
   The hotel is known but not who paid: record it as `paid_trip:<id>` with `status` `no_payment`, `name`, `starts_on`, `ends_on`.
   The report then asks only whose points they were.
A trip found this way is recorded like any other, `confidence` by what shows it. What you searched goes into `looked`; only then the
one question about these months is asked.

## `stay`: a stay without a payment
Search the point histories of every person in the ledger for those nights, then the hotel's and the program's emails, then the banks'
transfers to the program just before. Found: record the trip with `add_redemption`; the entry disappears by itself. Not found: `looked`,
and the report asks.

## `credit`: credits not known to be used
1. The issuer's benefits page: used and left per period.
2. The card's own transactions over the whole period: a credit that never posted is 0.
3. The wallet it goes to: Uber (wallet.uber.com, Uber Cash activity), United (Wallet, TravelBank, activity; its reminder
   «TravelBank cash expiring» shows what was still unused that day), Bilt (Wallet, Bilt Cash activity).
4. The hotel's bill, for a credit used at the hotel.
Record `used_amount`.

## The rest
| `find` | Where |
|---|---|
| `propose` | `points_flow.py propose` has the operations ready: preview, apply, say it in one sentence |
| `trip` | Booking email of that day (program's senders), then the program's bookings page, past trips. A booking that was changed or given back is no trip: settle the question |
| `purchase` | The seller's email of that day names program, points and account. Then the history of every person in the ledger. If the points went to somebody who is not in the ledger, only the person knows: this one is asked |
| `phone` | The transactions show the phone bill. For a card without transactions: its statements |
| `held` | The card's account page («Member since»), the oldest statement, the approval email, the first annual fee |
| `segment` | The card's name on its site or statement |
