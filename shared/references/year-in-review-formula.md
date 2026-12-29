# Year in Review — formula

Source of the method: the framework «Accounting for Loyalty Currencies in Personal Finances»
(v1.2, 9 September 2026), §5.1 «Realized Game Result», from the paper in preparation «Points Are
Not Just Points: Accounting for Loyalty Currencies in Personal Financial Statements». Under its
principle P1, buying points is an expense at the moment of purchase. Points are an analytical
layer: they never enter net worth.

The year is the calendar year. Amounts are in the person's report currency; amounts in another
currency are converted at the transaction-date rate (finance app rate, otherwise the European
Central Bank daily rate, using the last published rate before weekends and holidays), keeping the
original amount and rate.

## Formula

**Game income** (two variants, because a redemption's value depends on what it is compared with):
- **Cash avoided** = Σ over the year's redemptions (`fallback − fees`). `fallback` is what the
  person would really have paid in cash without points (economy instead of business, a cheaper
  hotel); `fees` are taxes and fees paid in cash at redemption.
- **Value redeemed** = Σ over the year's redemptions (`normalized − fees`). `normalized` is the
  normalized price of an equivalent cash option. The retail price of that exact ticket is never used.

**Game costs:**
- purchased points (cash paid for points, in the year of purchase);
- services and tools (award-search subscriptions, trackers);
- card annual fees paid in the year, including a partner's cards in a shared ledger;
- cancellation fees that were not refunded;
- **foregone cash back** = rate × card purchases for the year minus exclusions, personal and
  business counted separately. The rate and exclusions are the person's settings (for example 2%,
  rent and Amazon excluded).

**Result:** net (fallback) = cash avoided − costs; net (value) = value redeemed − costs.

**Card credits** used are a separate line; the result is shown with and without them, valued at
the credit's face amount unless the person sets a lower «would really pay» value.

## Rules
1. A redemption counts in the year it was booked, at the points actually taken, regardless of
   when the points were earned.
2. A transfer between programs is movement, not income. A transfer bonus is not income either
   until the points are redeemed.
3. A cancelled redemption with points and fees returned is removed from the year. An unrefunded
   cancellation fee goes into costs.
4. Purchased points are counted once — in the costs of the year of purchase. Their cash is never
   subtracted from a redemption's value, otherwise it is counted twice.
5. Unredeemed points are not part of the year's result. They may be shown in a separate
   «unrealized position» block at an average of published valuations, with a caveat.

## The report page
`report.py` computes this for every year on record, from the ledger and the card archive alone:

Net profit = cash avoided on trips + redeemed credits and benefits + cashback − bought points − annual fees −
other costs − opportunity cost (the cash-back rate × net purchases, cash-back cards left out).

- A credit that paid for a trip is already in that trip's cash avoided. The card table shows it as used; the result
  does not count it again.
- An award that a card gives every year for its annual fee (a free night) counts in redeemed credits and benefits, not
  in cash avoided: it offsets the fee. Of a stay paid partly with it, only its share moves. The trip is marked «card
  benefit». Awards from a status, a milestone or a gift stay in cash avoided.
- A card's yearly free night is matched to the eligible night with the lowest cost, so a card never gets more than it
  surely gave.
- A trip counts in the year it was booked. Trips still ahead count too and are listed apart.
- Points are valued by `facts/valuations.json`: six published sources and their average, «Blended average». Tiers and
  goals come from `facts/status.json` and the cards' thresholds. A goal is «next» when at least 85% of it is done, or
  at least 20% and this period's pace reaches it before the deadline. The page explains the same rule.
- «Paid with» leaves out the points' name when they are the program's own, since the tile beside it names the program. A free
  night, Bilt Cash, cash and another program's points keep their names. SUA is a suite upgrade award.
- Prices the person changes on the page stay in their browser until they are saved to the ledger (`report_data.py
  --prices`). Once the ledger has another price for that trip, the ledger's price counts and the browser's is ignored.
- Face value of a card's credits is what its terms gave for the days it was held and the credit existed. A credit that
  opens only after a set amount of spending counts once it is used. Lounge visits and phone cover count when used;
  lounge passes that come in a fixed number count as given. What a card gives without a yearly value (a credit once in
  4 years, phone cover not used, open lounge entry) is shown and never added.
- A card fee counts in the year it was paid, also in a year without any trip or spending on record.
- The points diagram draws programs from 1% of the total; its labels carry the full totals.

Where each input comes from. Nothing is filled in silently: what is unknown is listed under «Still missing».

| Input | How it gets into the ledger |
|---|---|
| Balances, histories, status, certificates, deadlines | Read from the program's own pages by `collect` |
| Card spending, annual fees, cashback | Read from statements, exports or the finance app |
| Bought points | Matched automatically: history entry + card charge (`points_flow.py propose`); a price is asked when no charge is found |
| Trips: points, booking date | Found in the program histories (`points_flow.py propose`) |
| Trips: hotel, dates, nights, fees | Read from the program's bookings page or a confirmation email; asked only when neither shows it |
| Trips paid with money, also those without points | Card charges matched with booking emails, bookings pages and the paid stays in hotel histories (`paid_trip`); they show what the person books, by purpose |
| `fallback`, what the person would have paid without points | From the trips they paid with money (`lookups.py`): the same hotel or seat where it is at their level, else the local price at that level. Never asked; the person can change it on the page |
| `normalized`, a fair cash price for the same class | Looked up for the same dates (`looked_up`), else 52 weeks later (`estimate`), with `price_from`; for a flight half of a return ticket |
| Credits used | The issuer's benefits page, else statement credits; then the wallet they go to (Uber, Bilt, United); recorded as `used_amount` |
| Lounge visits and guests | Priority Pass visit history, the bank's lounge page, emails; valued at `lounge_visit_value` (15), an estimate |
| Phone cover | The phone bills in the card's transactions; valued at `phone_cover_value` (108 a year), an estimate |
| Business or personal card | The catalog; for another card its name on the site or statement, `segment` |
| Since when a card is held, renewal date | The card page, the first annual fee, the oldest transactions or statement, the approval email; `held_from` |
| Cash-back rate | 2% until the person sets `foregone_cashback_rate`; it can be changed on the page |
| Point values, status rules, card credits | Facts shipped with the plugin, each with its source and date |

## Worked cases (tests in `tests/test_core.py`)

| Case | What happens | How it counts |
|---|---|---|
| Refund | A redemption for 60,000 points and $50 in fees is cancelled; points and fees returned | Removed from the year; nothing added |
| Refund with a fee | The same, but a $75 cancellation fee is not refunded | +$75 to costs |
| Transfer | 90,000 bank points → 90,000 airline miles, a 30% bonus adds 27,000 | No income, no cost; only the later redemption counts |
| Reversed credit | A $200 airline-fee credit posted in March and reversed in April | Used $0; the credits report shows «reversed» |
| Points from last year | In January points earned the year before are redeemed | Counts in January's year; the foregone cash back on the spend that earned them was counted the year before |
| Purchased points | In April points are bought for $1,500 and a ticket is redeemed (normalized $3,600, fees $40) | Costs +$1,500; value redeemed +$3,560; cash avoided +(fallback − $40) |
