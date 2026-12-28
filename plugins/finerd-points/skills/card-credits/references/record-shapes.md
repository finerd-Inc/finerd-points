# Record shapes (unknown fields are refused)
```json
{"op":"add_card","id":"amex-gold","person":"me","nickname":"Amex Gold","catalog_ref":"amex-gold",
 "anniversary":"03-13","opened_on":"2023-03-13","last4":"1234",
 "finance_link":{"app":"example-app","account_id":"…","account_name":"AmEx Gold"}}
{"op":"add_account","id":"hyatt","person":"me","program":"world-of-hyatt","nickname":"World of Hyatt",
 "unit":"points","finance_link":{"app":"example-app","account_id":"…"}}
{"op":"observe","subject":"account:hyatt","field":"balance","value":123456,"unit":"points",
 "source":{"kind":"person"},"as_of":"2026-11-02","confidence":"confirmed"}
{"op":"observe","subject":"account:hyatt","field":"expires_on","value":"2027-05-01",
 "source":{"kind":"email","name":"World of Hyatt statement"},"as_of":"2026-11-02","confidence":"confirmed"}
{"op":"add_redemption","id":"red-2025-01","person":"me","program":"world-of-hyatt","booked_on":"2025-05-10",
 "points":25000,"fees":0,"fallback":420,"normalized":610,"status":"booked","description":"2 nights",
 "purchased_points_cost":null,"currency":"USD"}
{"op":"add_cost","id":"fee-2025-gold","date":"2025-03-13","kind":"annual_fee","amount":325,"currency":"USD",
 "card":"amex-gold"}
{"op":"add_certificate","id":"hyatt-fn-2026","account":"hyatt","type":"Hyatt free night (Cat 1-4)",
 "expires_on":"2027-02-01"}
{"op":"add_signup_offer","id":"bilt-sub","card":"bilt-palladium","bonus":"50,000 points","spend":4000,
 "deadline":"2026-05-08"}
{"op":"add_person","id":"p2","name":"Anna","consent":{"given":true,"on":"2026-11-02"}}
{"op":"add_inventory","id":"hyatt","kind":"program","label":"World of Hyatt","person":"me","found_by":"email"}
{"op":"void","target":"obs-1a2b3c4d","reason":"read from the wrong account"}
{"op":"resolve_link","link":"lnk-1a2b3c4d","decision":"same"}
{"op":"resolve_not_shown","record":"rec-0a1b2c3d4e","decision":"gone"}
```
- `add_inventory` `kind`: program | card | bank | app | aggregator | sheet | other; `found_by`: person |
  email | source. A program's inventory item and its `add_account` share one id; a card's and its
  `add_card` share one id. A bank that is known only by its email is an item of kind `bank`, labelled with the bank's name as
  `email-senders.md` writes it. It stays open until its page has shown the cards:
  `{"op":"observe","subject":"inventory:<bank id>","field":"cards","value":["amex-gold"],"source":{"kind":"issuer_page"},…}`
  (`[]` when it shows none).
- Sources, coverage and rows (`add_source`, `add_coverage`, `add_record` and the rest) are produced by
  `ledger.py plan-read` from a read (`read-format.md`). A source's accounts are fixed when it is added: an
  account found later in the same site gets a new source id (for example `amex-2`).
- `status`: booked | cancelled (points and fees returned) | cancelled_with_fee (add
  `cancellation_fee` and `cancelled_on`). Cost `kind`: annual_fee | points_purchase | tool |
  cancellation_fee | other. Amounts in another currency need `fx_rate` (report currency per unit:
  the finance app's rate, else the ECB rate of that date), `fx_source`, and `fx_on` when it is of another day.
- A trip shows on the report page with these optional fields of `add_redemption`: `kind` (hotel | flight | car |
  other), `starts_on`, `ends_on`, `nights`, `certificates` (free nights used), `wallet_credit` (money from a wallet
  such as Bilt Cash), `paid_with` (own words, when points alone do not say it), `for_guest`, `price_source`
  (person | looked_up | estimate), `price_from` (where each price was seen, `finding-answers.md`), `price_note` (one full sentence, only for what `price_from` cannot say), `purpose` (hotel: rest | base | sleep | long_stay), `cabin`, `hours`, `overnight` (flight), `priced_cabin` (the cabin `fallback` is the price of), `booked_approx` (true when only the month is known). In
  `description`, put details after « · »: `LIS–YUL · Economy · 1 pax`.
- A wallet that holds money, not points (Bilt Cash), is a program account of its own, unit «Bilt Cash»: its balance, every row of its activity with cents (`Shop · Earn Bilt Cash`,
  redemptions and reversals as negative), and what is left of each month's money: `cash_remaining_2026_07` with `cash_expiration_2026_07`. Its rows often stand between the points
  on the same page: read both at once. The rows must add up to the balance.
- Optional card fields: `segment` (personal | business), `rewards` (points | cashback), `held_from` (when `opened_on`
  is unknown), `closed_on`. Closed on a day nobody knows: observe `card:<id>` `closed` true.
- What the report page reads from observations, subject `benefit:<card id>/<benefit id>/<period>`: `used_amount` (what
  the person or the issuer says was used; 0 when they say none), and with a year as the period:
  `actual_visits`, `confirmed_guest_visits` or `inferred_guest_visits` (lounges), `used` true (phone cover, benefit id
  `phone-protection`), `missed_purchase` (one plain sentence about a purchase that could have used the credit).
  Subject `account:<id>`: `status_since` (the day a status was reached, when the program shows it), `status_reached_by` (the day of an email or page that proves it was
  reached by then), `status_renewed_by` (the same for qualifying again), `status_basis` (one
  plain sentence on how: nights, spending, a match, a card), `redeemed_value_<year>` (cash back redeemed; for a card without a program account the subject is `card:<id>`), `milestone_<year>_<nights>` (what the program
  shows was received or chosen at that step, as `2026-05-02 | 2K Next Stay Award`, or `Choose by 2027-02-24 | the options`),
  `earned_<year>_<source>` (points by source when
  the page itself shows a yearly sum for it; sources are listed in `points_flow.py`; `note` holds the page's words for that sum and is required) and
  `earned_<year>_total` (a yearly total whose sources the page does not name: the rest shows as «Source not read»).
- What the person leaves out, and what they do not know, is recorded so that it is not asked again:
  `{"op":"observe","subject":"inventory:<item id>","field":"skip","value":["history"],"source":{"kind":"person"},"as_of":"2026-11-02",
  "confidence":"confirmed","note":"the bank shows 12 months only"}` (a history or transactions are left out only on the person's word, or with a note on what the site does not show; the report prints the reason) (parts: cards of a bank, balance, history, awards, status, credits, transactions,
  and `rewards_program` on a card whose program the person does not have; `value` is the whole list, `[]` takes it back; a part
  that is read later counts as read). `skip` keeps the item in the report as left out. An item the person never used, or an account
  the bank's or program's own site shows does not exist, leaves the report altogether:
  `{"op":"observe","subject":"inventory:<item id>","field":"not_used","value":true,…}` (`false` takes it back; an item that already holds a
  balance, a history or a trip stays). A question answered «I don't know» is recorded as `{"op":"observe","subject":"question:<id from next.questions>","field":"answer",
  "value":"unknown",…}`: the report still names it as missing. Any other answer settles it («the points went to a partner's account»), and so
  does one you found in the records yourself, with `source` `calculation` or `email` and what you found as the value. Never record
  one of these without the person's word, a page, or a record that shows it.
- Subject `account:<id>`, status: `status_tier` as the program names it (`Member` when there is none), `status_valid_until`, and the
  numbers toward the next tier under the names in `facts/status.json` (`metrics`, `fields`, with the year filled in).
- A trip paid with money: subject `paid_trip:<id>`, field `booking`. What was searched without result: subject `question:<id>`, field `looked`, a list of
  places. What the owner's own data shows about somebody who is not connected: subject `found:<person>/<name>`, field `trace`. All are in `finding-answers.md`.
- `fallback` is what the person would really have paid in cash; `normalized` is the normalized
  price of an equivalent cash option. Leave them null (and say so) rather than guessing.
- Settings: `{"op":"set_setting","key":"foregone_cashback_rate","value":0.02}`, also
  `foregone_cashback_exclusions` (["rent","amazon"]), `calendar_min_value`, `reminder_days_before`,
  `stale_after_days`, `credit_values` ({"amex-gold/uber-cash": 0.5}),
  `lounge_visit_value` and `phone_cover_value` (estimates, in the report currency).

- `purchased_points_cost` on a redemption is for the record only: the purchase itself is an
  `add_cost` with `kind` points_purchase in the year it was bought, so it counts once (rule 4).
- Correct a record with `{"op":"amend","target":"cards|accounts|redemptions|costs|certificates|signup_offers",
  "id":"…","field":"…","value":…,"reason":"…"}`; required fields can never be emptied.
