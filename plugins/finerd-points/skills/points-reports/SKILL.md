---
name: points-reports
description: Builds the person's yearly points and miles report by the finerd points-accounting method — the Points & Miles Year in Review (cash avoided at fallback prices and value redeemed at normalized prices, minus purchased points, tools, annual fees and foregone cash back), with card credits as a separate line, a comparison with a spreadsheet the person already keeps, and an HTML page on request. Use when someone asks «did my points game pay off», «year in review», «points report for 2025», «make my points report», or wants their yearly result compared with their own sheet.
---

# Points reports

Method: framework «Accounting for Loyalty Currencies in Personal Finances» v1.2, §5.1; formula and
rules in `references/year-in-review-formula.md`. Scripts: this skill's `scripts/`.
The ledger is `<folder>/ledger.json` (default folder `~/finerd points`); every change goes through
`ledger.py preview --folder <folder> --batch <file>` and `ledger.py apply --folder <folder> --batch <file> --confirm <hash>`.

**First run `ledger.py open --folder <folder>` and look at `progress.next`.** No ledger, or `setup`: go to the `points` skill
and set it up now; the report is the end of that way, so do not stop at «there is no ledger». `read` or `decide`: something
is still to be collected; say in one sentence what, and go on with it (`collect`), or build the report as it is if the person
wants it now. `answers`: ask its questions as below. `report`: build and show it, without asking. Whatever the person asked,
end with the next step (`say`), never with «let me know what you want next».

## The report (shown after every collection and refresh)
`python3 scripts/report.py --ledger <folder>/ledger.json` (add `--transactions *.txns.json` only for card
data that is not in the folder's archive yet). It prints the report and writes the page to
`<folder>/reports/report-<YYYY-MM-DD>.html`: financial results, balances at published point values, where the
points came from, the coupon book (card fees and credits), trips, status and deadlines, with a menu for the year and for the
source of point values. The page is finished as it is: never edit the HTML and never type a number into it. A wrong
or missing number is corrected in the ledger, then the report is built again.

Program logos and card pictures come with the plugin; nothing is fetched. A program or card without one gets a tile:
never look for pictures yourself. The person can put their own `<card id>.png` in `<folder>/pictures/`.

The person can change a trip's prices on the page: press a trip, type another number. The page recalculates and the
browser remembers it, but the ledger does not know. Tell them this when you show the report. «Save to my records» on
the page gives a text to paste here; its lines end like `[1a2b3c4d5e fallback=500 fees=40]`. When it arrives, write it to a file,
`python3 scripts/report_data.py --ledger <folder>/ledger.json --prices <file> > batch.json`, then preview, apply and
build the report again. The old price stays in the trip's history, and the new one counts as given by the person.

Before you show it, close the gaps the script lists under «Still missing» (`next` is `answers` while the person has not been
asked):
1. `python3 scripts/points_flow.py --ledger <folder>/ledger.json propose` compares the program histories of
   **every** household member with the recorded costs and trips. `proposals` are ready ledger operations: bought
   points whose card charge was found, annual fees found on the cards, and bookings without a trip. `questions` are for the person. Fill in the
   trips as in `references/year-in-review-formula.md` («The report page»), then preview and apply one batch.
2. `python3 scripts/report_data.py --ledger <folder>/ledger.json --missed` lists charges on other cards that may have
   fitted a credit still unused. Check each against the credit's terms; record what holds as `missed_purchase`.
3. Before you ask, look up what the records or the web answer, and record it with its source:
   - cash prices of trips: the same flight and cabin, or the same hotel and nights, on Google Flights and Google Hotels;
     for past dates a comparable later date (`estimate`), with a short `price_note`;
   - the price of bought points and the day a card was opened: the purchase or approval email, when a mailbox is connected;
   - credits: the card's own transactions when they cover the whole period; a credit that never posted is 0;
   - a row that is no trip or purchase (a transfer, a booking that was changed): settle its question (`record-shapes.md`).
   Then ask what only the person knows: `next.questions`, up to six at a time, in one message and in plain words (cash prices
   they would have paid, lounge visits, phone cover, credits the bank did not show). Record the answers in one batch; what they
   do not know is recorded as `question:<id>` `unknown`. Then ask the next ones, until `next` is `report`. Each input is in the table of that reference, with where it
   comes from. What stays unknown is left empty and shown as missing.
4. Build the report again.

Show the markdown in its order: what is not read yet; balances with date and source; credits; deadlines and those
whose date is unknown; the yearly result with what is missing; what was read and what could not be read and why;
the 60-day refresh note. Where the host can show a page, show the HTML; otherwise say where the file is. It can be
sent to somebody else: people are called Player 1 and Player 2 in it, and all numbers show in a chat or mail preview
too, where the menus do not work. An aggregator's value (AwardWallet) is shown only with its own age and is never
counted. Totals marked preliminary wait for the person's decision on rows that may be the same; ask them.

## Contract
- **Triggers:** yearly result, Year in Review, «did it pay off», comparison with their sheet.
- **Inputs:** the ledger (redemptions with fallback and normalized prices, costs, settings);
  card spend for the year; the `card-credits` JSON for the same year.
- **Outputs:** the report in chat; an HTML file on request; a line-by-line comparison when a sheet
  is given, each difference explained.
- **Side effects:** none, unless the person asks to record missing redemptions or costs (shapes in
  `references/record-shapes.md`, one previewed batch).
- **Stops when:** the ledger folder cannot be reached. No ledger yet is not a stop: set it up (`points`). When the script says the report is **incomplete** (missing prices,
  amounts without a currency rate, no cash-back rate or spend), show that warning first, ask for the
  missing data, and never present the numbers as final; never invent a price or a rate.

Not in this version: «keep or cancel this card» — say so plainly.

## Comparing with the person's own sheet
Only for this comparison; the report itself needs none of these steps.
1. Check inputs: redemptions booked in the year (points, fees, fallback, normalized), costs, the
   cash-back rate and exclusions in settings (ask if unset).
2. Check `scripts/cardstore.py --folder <folder> coverage` first. The report, credits and
   spend scripts discover per-card JSON beside the ledger. Omit --transactions when local
   coverage suffices. Use collect for gaps before requesting any external refresh.
   Card spend needs every transaction of the year per card, not the credits search: a CSV export
   normalized with `normalize.py csv … > card.all.json`. Then
   `python3 scripts/spend.py --ledger <folder>/ledger.json --transactions *.all.json --year <YYYY> > spend.json`.
   spend.py refuses to count filtered files and notes cards without data; for those, ask the person
   for totals and put them into spend.json by hand (personal/business `spend` and `excluded`),
   removing the matching note.
3. Credits line
   (the scripts and facts are in this folder): issuer-reported usage read by `collect` is already in the
   ledger; for each card with a `finance_link`, fetch its
   statement credits, annual fees and oldest transaction date per `references/apps/<app>/APP.md` (a CSV: `references/connectors/csv.md`);
   `python3 scripts/normalize.py csv --account-name <finance_link.account_id>
   --from <YYYY-01-01> --to <today> … > card.txns.json` (`references/connectors/csv.md`); then
   `python3 scripts/credits.py --ledger <folder>/ledger.json --transactions *.txns.json --year <YYYY> --format json > credits.json`.
   Apply the annual fees it proposes (`credits.py … --proposals fees.json`, preview, apply) before
   the report: the report counts only fees recorded in the ledger and says which cards have none.
4. `python3 scripts/yir.py --ledger <folder>/ledger.json --year <YYYY> --spend spend.json --credits credits.json
   --format md`. With the person's sheet, write its lines to `sheet.json`
   (`{"cash_avoided":…,"value_redeemed":…,"points_purchased":…,"tools":…,"annual_fees":…,
   "foregone_cashback":…,"net_fallback":…,"net_value":…}`) and add `--compare sheet.json`;
   differences only the person can explain go into `--explain explain.json` ({line: text}).
5. HTML page: `report.py` above writes it. There is no second page to build.
6. Present: net result at fallback and at value; the lines; credits as a separate line (each valued
   at what the person says it is worth, setting `credit_values`); the rules that matter here (a
   cancelled redemption removed, purchased points counted once, unredeemed points excluded).
