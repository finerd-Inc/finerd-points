# Finding the answers yourself

The step `look_up` lists what the report still lacks. Each entry has a `find`: the way to its answer, below. Go through all
of them before you write to the person. A charge you cannot explain is a lead, not a leftover: a large hotel or airline payment without a trip
means a booking account, a trip or a person the report does not know yet. Follow it to its end. Order: what is saved already, then their email, then pages where they are signed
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
1. `stays` come from the hotel histories: judge the purpose, and find the price of the room where it is empty (`bill` below). `points_flow.py propose` records low-cost airlines (Ryanair, Wizz Air, Vueling,
   easyJet and others): they sell economy, so the charge itself is the answer.
   Those on a business card (`business` true in `charges`) or a shared one (`shared` true) stay in the list: they may be somebody else's.
2. The rest of `charges`, the largest airline and travel portal charges first. For each, in this order:
   - the email around its date, at every address: the airline, the hotel, Booking.com, Airbnb, the bank's travel portal. Search for the
     purchase, the e-ticket, the receipt and the reminder before the trip. Take only the fields below; never open messages that are not a booking;
   - the calendar of every address: Gmail writes flights and stays there by itself, with route, times and hotel, also when the mail is hard to find;
   - a receipt attached to the email, when its text does not name the cabin. Ask before you download it;
   - the program histories: a hotel or an airline there names the seller, and often the city or the dates;
   - the bookings page: the bank's travel portal (Amex Travel, Chase Travel, Bilt Travel), the airline's own account, Booking.com, Airbnb. Open the
     portal's trips while you are signed in to that bank, and ask for all the other sign-ins once, together. Each sign-in at a bank shows only its own bookings: read
     the past and the cancelled trips under every one. The total on the receipt includes what is still due at the hotel. A trips list that does not load
     after a second try shows nothing: leave the charge open, it is not proof of somebody else's account.
3. The cabin comes from the ticket. A fare that no better cabin could have (an 8-hour flight for 220) shows economy too: confidence `likely`, and say so in `note`.
   - paid with the person's card, and the seller's own bookings page of the person (signed in, past and cancelled trips too) does not show it: it was
     booked in somebody else's account. `status` `other_account`, its `charges`, the seller as `name`, in `note` whose page you read. See `others`.
   - a prepaid hotel charge from a bank's travel site and nights without a hotel (`stay` entries) are often the same trip. Compare the dates, look for a charge at a
     hotel in that city on the last day, for mail from that hotel on the day of the prepayment, and open the ride receipts of the arrival and departure days: their addresses are
     the hotel's. Both charges then belong to one stay.
   - a business card paid, and no trip, stay or calendar entry of the person fits: it may be for an employee or a guest of the company. A hotel in the city where
     the person spent money at home on those days is a strong sign. Without proof record `not_found`; it then does not count as the person's own taste, and a large
     one is asked about with «For an employee or the business» first.
4. Record each one. Searched everywhere and not found: `status` `not_found`, its `charges`, the seller as `name`, and in `note` the places you
   searched. The report names it, and it is not searched again.
```json
{"op":"observe","subject":"paid_trip:lisbon-2026-03","field":"booking","value":{"kind":"hotel","status":"taken",
 "name":"Hotel Example","place":"Lisbon","starts_on":"2026-03-03","ends_on":"2026-03-05","nights":2,"rooms":1,
 "price":310,"currency":"USD","stars":4,"purpose":"base","price_from":"booking","charges":["2026-02-11 310.00"]},
 "source":{"kind":"email","name":"Booking email"},"as_of":"2026-12-26","confidence":"confirmed"}
```
- `status`: `taken`, `ahead`, `cancelled`, `no_payment` (see `older`), `not_found`, `other_account`, `not_a_trip` (dinner, spa, parking, a refund). `for_guest` true: booked for somebody
  else; it says nothing about the person's own taste. No names of other travellers and no booking numbers.
- The payment lines of the confirmation: money from a wallet (Bilt Cash, Uber Cash, a travel bank) is a trip paid with rewards as well.
  Add it with `add_redemption`: that program, `points` 0, `wallet_credit` and `fallback` the amount taken off. A card's hotel credit is a used credit, not a trip.
- `price` is the whole stay or ticket with taxes, before credits. For a hotel it is the **room and its taxes only**, and `price_from` says what shows it: `bill`
  (the hotel's bill: the program's past stays or the email), `booking` (the nightly rate in the confirmation, plus the taxes and service charge it names), `prepaid`
  (paid before the first night). What the card paid at the hotel also holds dinners, parking and a spa, and sometimes a second room for somebody else: record
  the stay without a price then, with its `charges`. It is not used for comparison, and `next` asks for the bill (`bill`).
- An amount in another currency needs `fx_rate`, `fx_on` (the day of the rate) and `fx_source`: the ECB rate of the day the price was paid or seen, never the
  rate of another charge.
- A stay that was refunded is `cancelled`.
- A flight has `route` (airport codes: `BCN–DOH–SYD`), `starts_on`, `cabin` (economy, extra_legroom, premium_economy, business, first), `hours`, `overnight`, `travellers`.
- `charges`: every charge it covers, `date amount` as `charges` prints them. They then leave the list.

**Purpose of a hotel** (`purpose`, also on every hotel trip on points; judge it from the dates, the place and the hotel):

| Value | When |
|---|---|
| `rest` | The hotel is part of the trip: a resort, a spa, a view, several nights to enjoy it |
| `base` | A city or a road trip: a good place to come back to |
| `sleep` | One night on the way: an airport, an early flight, a stopover. One night alone proves nothing: look at the days before and after, and record in `purpose_why` where they came from and where they went on to. A sight, a view or a beach is `rest`, a city or a stop of a road trip is `base` |
| `long_stay` | Weeks in one place, a rented flat |

Not clear from the place, the route and the rest of the trip: leave the purpose of a paid stay out. It then stays out of the comparison.

## `price`: what the person would have paid without points
First the fair price (`normalized`), then `fallback`. Both for the same number of people, rooms and nights, taxes included.
- **Fair price of a hotel:** the same hotel and room, the same dates. Dates that are past: never one single later date, a fair or a match may have made it. Start 52
  weeks later, open the date picker of the hotel in Google Hotels: it shows the price of every night of a month. Save them all as `around` in
  `price_from` and take the typical day: `python3 scripts/lookups.py --typical '{"around":{"2027-03-10":180,…},"wanted":"2027-03-10","nights":1}'` gives the day
  and its price; days far above the rest are left out. `from`, `to` and `amount` are of that day. The same days a year apart can both be busy
  (a yearly fair): look for the price really asked at the time first, in the booking email.
- **Fair price of a flight:** half of the cheapest return ticket in the same cabin with no more stops and about the same travel
  time. Dates that are past: seven departures around the same date a year later, a week and two weeks before and after and the days next to it, with the same length of stay; `around` and `--typical` as for a hotel. A single ticket is often priced far above half a return, and nobody pays that who has a choice. Results marked with two cabins
  are not the same cabin.
- **Without points:** `points_flow.py propose` fills it in wherever the trip is at the level the person pays for. For the others
  `price.level` says what to look for:
  - a hotel (`do` is `local`): the kind of hotel the person pays for, at the prices of that place. **An amount never travels:** the same good hotel for one night costs ten
    times more in one city than in another. `level` has the stars (four for a night on the way, else what their own stays show) and the `rank`: where
    their choice stood among the local hotels. Read the hotels of that class near the place for the same nights as the typical day, guest score 4 or more, first page, and save
    one night of each as `price_from.local`: `{"place":"downtown Porto","stars":[4],"prices":[95,110,128,…]}`, all you find, in the same currency; with fewer than five nothing is concluded and the hotel keeps its own price. The script then
    takes the hotel's own price when it is at that level or below, else the local price at that level. A stay whose hotel was the reason to go (`rest`) keeps its own price;
  - for each paid stay save `stars`, and `local_rank`: the share of the hotels of that class there, on the same dates, that cost less (0 to 1). With three or more the
    rank of the person's choices is used, with fewer the middle, and the report says so;
  - a flight: the cabin named in `price.cabin`, priced as above. Record it as `priced_cabin`; the price of the seat they flew stays in `normalized`.
    The script finds the cabin, so fill in `hours` and `overnight` of every flight, paid or on points. How long a flight is and whether it takes the night
    decide what people pay for, so it looks only at flights as demanding as this one (`price.basis`): `said`, their own answer; `paid`, flights they
    paid for that are as long or longer, for a night flight only night flights; `points`, no such flight was paid, but they take this cabin on every
    flight of this kind and also spend on comfort with their own money (better seats, four and five-star hotels); `none`, neither: the best cabin they
    ever paid for, else economy. The report calls the last two an assumption and asks about one real flight of each kind. A new
    flight or an answer can change the cabin; then the trip comes back here to be priced again.
- What a paid trip cost is no limit to what they would pay and no budget for another place, and one cheap night does not make a taste. With few paid trips the report calls the price an estimate.
- Google Hotels and Google Flights show both without a sign-in. Read the currency on the page; it can differ from the one you asked for.
- Record `price_source` (`looked_up` for the real dates, else `estimate`) and `price_from`, the facts behind the price; the report writes the sentences itself,
  also what decided the fallback price. `{"site":"Google Hotels","seen_on":"2026-11-02","from":"2027-03-10","to":"2027-03-12","amount":180,"currency":"EUR","fx_rate":1.1,"fx_on":"2026-10-30","fx_source":"ECB"}`:
  `amount` is what the site showed for one night or one person. `of`: the airline, or the hotel when it is not the one they stayed in, with `why` as one full
  sentence. `instead`: only when a lower `fallback` does not come from `local`, what it is the price of (`of`: a hotel, or «the middle price of a four-star hotel»), its `place` (the city),
  and its dates and amount. A hotel you only looked at is not recorded. The rate is the ECB's of the day the price was seen, or the last one before it.
  Never take a price from an earlier report.
- Only a price the person names themself is `person`. Do not ask for it; they can change every price on the report page.

## `bill`: the price of the room
1. The program's past stays: open the hotel's bill there. Add the lines of the room and its taxes; leave out restaurant, parking, spa and minibar. Ask before you download it.
2. The booking email («Reservation details», «confirmation»): the nightly rate times the nights, plus the taxes and service charge it names.
3. Two charges of about the same size on one day can be two rooms: the booking emails say how many, and for whom.
Record the booking again with `price` and `price_from`. Nothing found: `looked`; the stay stays without a price.

## `one_date`: a price from one later date
Read the days around it as under `price`, save `around`, take the typical day, and price the trip again with `normalized` and `price_from`.

## `others`: somebody else's points and cards
Two people who travel together often pay for each other. What the person's own data shows about the other one belongs in the report, although it is only a part:
the part is the reason to ask for the rest. Look in the person's own email, calendar, cards and histories only; never open the other one's
account, also not when a browser is still signed in to it. Look for:
- emails that name another member: «wants to pool points with you», «points transfer», «family sharing», «thanks, <other name>», a receipt whose method of
  payment is another member's miles or a card that is not in the inventory;
- points bought with the person's card that never came into their own history;
- bookings paid with their card that their own bookings page does not show (`other_account`);
- a stay or flight in a history without points going out, and `stay` entries: nights between two flights without a hotel.
When it is one of the household, add them once: `{"op":"add_person","id":"p2","name":"<first name>","consent":{"given":false,"found_in":["email"]}}`. Then record:
- a trip whose points or fees are known: `add_redemption` with `person` `p2`, like any other trip;
- points bought for them: `add_cost` `points_purchase` with `person` `p2` and the program;
- everything else as a trace: `{"op":"observe","subject":"found:p2/hilton-transfer-2026-03","field":"trace","person":"p2","value":{"what":"points_moved","date":"2026-03-04",
  "program":"hilton-honors","points":50000,"text":"50,000 Hilton Honors points moved to them on March 4, 2026"},…}` (`what`: trip, points_moved, points_bought, charge, account).
  Say in `text` only what the source shows. No member, card or booking numbers.
The report shows them as Player 2, says at the top that it is incomplete, and `next` asks to connect them. Nothing found: `looked` for `others:search` with the places.
Friends and colleagues are not added: `for_guest`, without a name.

## `who_pays`: whose hand the card is in
Look on every sign-in of that bank, in the order of `card-archive.md` («Find out for every card»), then record per card
`{"op":"observe","subject":"card:<id>","field":"other_users","value":true|false,…}` with the page, file or email as source, or the person's words. True without a name in the
file: low-cost flights of that card are no longer taken as the person's own, and its charges come with `shared` true and are looked up one by one.
A card given to a relative is `true` as well: the person may still use it themselves, on their phone for example, so its trips are looked up and not dropped.
Nothing certain: `looked`, and the one question for all these cards is asked. The answer is recorded per card too. Spending and points stay with the card.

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

## `closed`: a yearly fee that did not come
A card's yearly fee was due and its transactions reach two weeks past that day without it. Look before you ask: the bank's list of cards, the last statements
(a balance paid off, a fee charged and given back), emails about closing the account or changing it to another card. A partner's card that came by file is asked
about at once. A closed card: observe `card:<id>` `closed` true; when a page or an email gives the day, amend `closed_on` instead. Never guess the day. The report
then offers none of its credits, no next fee and no goals, and keeps what was used. Still open: find the fee, or answer `question:closed:<id>:<year>` with why there was none.

## `hidden_card`: a card no sign-in has shown
Points arrive every month from a card that is not in the ledger. The bank has it under another sign-in: a second profile, often
the business one. The email shows a second address the bank writes to. Put it in the one sign-in message («Chase, with your
other sign-in»). Then read the card like any other. When the person cannot open it, record the search as `looked`.

## `booked`: the booking date of a free night
A stay paid only with a free night has a history row without points. Its date can be the day the award was given, months before
the booking; several hotels on one date show it. The year of the trip in the report comes from `booked_on`, so correct it:
1. The booking email gives the date: amend `booked_on`. The row's date was right after all: record `looked` with the email as the place.
2. No email, and the stay is over: amend `booked_on` to the first day of the stay and `booked_approx` to true.
3. No email, and the stay is ahead: amend `booked_on` to the day the booking was first seen and `booked_approx` to true.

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
A trip found this way is recorded like any other, `confidence` by what shows it. What you searched goes into `looked`. Nobody is asked what they did in those
months: the report names the gap.

## `stay`: a stay without a payment
Search the point histories of every person in the ledger for those nights, then the hotel's and the program's emails, then the banks'
transfers to the program just before. Found: record the trip with `add_redemption`; the entry disappears by itself. Not found: `looked`,
and the report asks.

## `sources`: points without a source
A total says how many points came, not from where. That a card earns them does not make them spending: a welcome bonus can come in small parts every month for
a year, and offers, referrals and refunds stand in the same total. For the account and year named:
1. The program's own history, row by row, with each row's words: behind «activity», «details», a filter by type or by month, or a file to download.
2. No rows on the site: the monthly statements. They split purchases, bonus and other points.
3. Its emails: «you earned your bonus», «welcome offer».
Rows go in as an ordinary read. Only sums by source on the page: `earned_<year>_<source>` with the page's words as `note`. Only a total:
`earned_<year>_total`. The report shows the rest as «Source not read». Never work the split out from the spending.

## `welcome`: a card without a welcome bonus on record
Read the history from the day the card was opened, all rows, also the small ones: the same amount every month with other words than the purchases
is a bonus in parts. Then the offer in the email of that time and the card's welcome tracker. Found: correct the source of those points. There was none, or a page
shows it was not earned: `looked`.

## `reached`: since when a status is held
For every tier on record, in this order; stop when the day is found:
1. The program's own page («member since», «status earned on») and its history: the stay, flight or bonus that crossed the line, or a row
   that names the tier. This gives the exact day: `status_since`.
2. The email, at every address: `subject:(status OR tier OR elite OR requalified OR "<the tier>")` with the program's senders, then the same with its
   display name (`from:"<program>"`), because mail forwarded or sent through a group shows the group's address. Then «status match» with the names of
   both programs, and the welcome of the bank card that gives the tier. An offer to buy or win a status is no proof, and the tier in the
   message must be the one on record. The day of the message, in the person's time zone, is `status_reached_by`: the status was there by
   then, perhaps earlier. «You did it again», «requalified» is `status_renewed_by`; look for the first message too.
3. No such message: any older mail of the program that shows the tier next to the name. Its day is `status_reached_by` too.
Record what the source says about the way as `status_basis`, one plain sentence that starts with a capital letter: «It was matched from Bilt Platinum.» The
end of a status is `status_valid_until`, only from the program. Nothing found: `looked`.

## `joined`: a company with tiers, and no account on record
A card charge or a row in another program names a company that has tiers (rental cars). Search the email for its account or status mail, then
open its site with the other sign-ins. There is an account: `add_inventory` and `add_account`, then read its tier, until when it is valid, and its points or free
days. None: `looked`. Never record a status because a card, a tier elsewhere or a rental makes it likely.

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

## One question at a time
Questions come after the report is built and shown, and `next.questions` always holds one: the one that moves the report most. Ask it as `ask` says, about that one real
trip or payment, with the sentence from `why` and the `options` as buttons (AskUserQuestion in Claude Code; a short list elsewhere). Never several questions in one
message, and never a general one («which trips would you have bought in business anyway?»): it can only be answered by remembering every trip.
Record the answer with `source.kind` `person`, then:
- `cabin:…`: `answer` is the cabin (`business`, `premium_economy`, `economy`). It holds for every flight of that kind: `points_flow.py propose` gives the new prices.
- `connect:<person>`, yes: they collect on their own computer and send one file. Say what they have to do and add the file when it comes (`partner-file.md`). Only when
  they ask for it themselves, because they use this same computer, are their accounts read here: `{"op":"connect_person","person":"p2","on":"<today>"}`, `add_inventory` for each of
  their programs and cards, all sign-ins at once. «Later» or «no» is recorded as said: the report stays marked as incomplete and the question is not repeated.
- `twice:<trip>`: `answer` is «One booking» (the report counts it once) or «Two bookings».
- `connect:somebody`: a partner is added as in `others`, then connected or not. Friends or work: the answer settles it.
- `lost`: a large payment without a trip. Record the booking again with what the answer says (for an employee: `taken` with `for_guest` true; else `taken`, `for_guest`, `other_account`, `not_a_trip`).
- `purchase`, `trip`, `stay`: record the cost or trip the answer describes, with the right `person`.
Then build the report again and look at `next`.
