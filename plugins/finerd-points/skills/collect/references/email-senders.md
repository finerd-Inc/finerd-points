# Program and bank email senders

A sender domain covers its subdomains. This list is reviewed: a change needs a code owner. No shared or consumer mail domains (gmail.com,
outlook.com and the like), no wildcards beyond a program's own subdomains.

It is used in two ways, both only with the person's own mailbox:

**1. Finding which programs and banks the person has (the first step of setup, `points` skill).** When a
mailbox is connected, do this yourself before you ask for any list, and say in the same message that you looked
and that no message was opened. Skip it when the person said no, when the mailbox is plainly somebody else's, or
when the connector returns message text (subjects or snippets count) for a sender-and-date search and offers no
view without it.
- **One small search per row of the table** (its sender domains and a date, default the last 24 months, 5 results;
  one page is enough). One search for all rows does not work: a bank that writes daily fills every page.
- With the Gmail connector: `search_threads` with `view: "THREAD_VIEW_METADATA_ONLY"` (it returns sender,
  recipients and date, no subject and no snippet; checked 26 December 2026) and a query such as
  `from:(hyatt.com) after:2024/12/26`. Never call `get_thread`, open a message, an attachment or a link, or search
  by free text.
- **Mail that came through a group or a forward** carries the group's address, and only the display name still says
  «World of Hyatt via …». A search by domain misses it, so add one search per row by the name:
  `from:"World of Hyatt" -from:hyatt.com`. It counts as the program's mail for finding an account; the site then proves it.
- **Use** the sender's address, its display name and the date, only when the sender is not the person. A bank often
  writes the card in the display name («World of Hyatt Business Credit Card»). The person's own addresses that a bank
  writes to can mean several sign-ins there: say so. Mail addressed to another person of the household is
  left out unless that person agreed.
- **Judge each one.** Likely an account: the program's own name or an account, statement, transaction or code sender.
  Uncertain: only a newsletter, a hotel or a person at the company, or bookings. A sender proves nothing
  (it can be forged, and marketing goes to people who are not members), but its site will: add the likely ones without
  asking, and keep the uncertain ones for the one question at the end.
- A program's own newsletter alone is **uncertain**, however many there are: hotel and airline marketing goes to people
  who never joined. Statements, balance or account mail make it likely.
- What the email cannot show: most cards, and programs that never write. Add each bank that wrote as a `bank`
  item (`record-shapes.md`): `next` then leads to its page, which lists every card behind that sign-in.

**2. Reading a program email** that the person asks you to read (`balances`, `expirations`), or the booking email of an
award trip already in a program's history (`collect`; search the program's senders around the booking date), the receipt of a points
purchase in it, a bank's approval mail for a card whose opening day no page shows, the booking email of a hotel or flight that a card
charge shows (search the seller's name around the charge's date), a guest's stay on a free night the person gave away, a lounge visit, or the message about a status the person
holds (reached, kept, matched, changed; `finding-answers.md`, `reached`): only these
fields — program, member nickname (never the member number), balance with its date, expiry date and
rule, certificate type and expiry, status tier and progress, redemption points, fees, dates, cabin and route or
property, points bought and their price, the day a card was approved; for a paid trip also its price and number of travellers
(no names); for a lounge its date, the lounge and the number of guests. Never read other mail. Never fetch a one-time code from email.

| Program family | Sender domains |
|---|---|
| American Express | americanexpress.com, aexp.com |
| Chase | chase.com |
| Bank of America | bankofamerica.com, ealerts.bankofamerica.com |
| Bilt | biltrewards.com, bilt.com |
| Citi | citi.com |
| Capital One | capitalone.com |
| World of Hyatt | hyatt.com |
| Hilton Honors | hilton.com, h1.hilton.com |
| IHG One Rewards | ihg.com, mc.ihg.com |
| Marriott Bonvoy | marriott.com, email-marriott.com |
| Accor ALL | accor.com, all.accor.com, mail.all.com |
| Atmos Rewards / Alaska | alaskaair.com, atmosrewards.com |
| American AAdvantage | aa.com, info.email.aa.com |
| Delta SkyMiles | delta.com, t.delta.com |
| United MileagePlus | united.com |
| Air Canada Aeroplan | aircanada.com, aeroplan.com |
| Flying Blue | flyingblue.com, service-flyingblue.com, info-flyingblue.com, airfrance.fr, klm.com, infos-klm.com |
| Qatar Airways Privilege Club | qatarairways.com |
| British Airways Club | britishairways.com, ba.com |
| Iberia Club | iberia.com |
| Turkish Airlines Miles&Smiles | turkishairlines.com |
| TAP Miles&Go | flytap.com |
| JetBlue TrueBlue | jetblue.com |
| Singapore Airlines KrisFlyer | singaporeair.com |
| Wyndham Rewards | wyndhamhotels.com |
| Hertz Gold Plus Rewards | hertz.com |
| National Emerald Club | nationalcar.com, emeraldclub.com |
| SIXT ONE | sixt.com |
| Europcar Privilege | europcar.com |
| Wells Fargo | wellsfargo.com |
| AwardWallet | awardwallet.com |
| Priority Pass | prioritypass.com |
| Booking.com | booking.com |
| Airbnb | airbnb.com |
| Expedia, Hotels.com | expedia.com, expediamail.com, hotels.com |

The last four rows and any airline or hotel a card charge names are for reading bookings and visits (2) only, not for finding programs (1).
