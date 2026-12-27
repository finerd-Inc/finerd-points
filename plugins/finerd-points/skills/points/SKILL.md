---
name: points
description: Sets up finerd points and maintains the person's ledger — first-time setup with the ledger folder and the list of their programs and cards, found in their connected email, adding or correcting cards, programs, redemptions, costs and household members, importing a points spreadsheet, exporting, or removing a household member's data. Use when someone says «set up finerd points», «make my points report» with no ledger yet, «continue my points report», «start tracking my points/cards», «add my new card», «correct my ledger», «import my points spreadsheet», «export my ledger», right after installing the plugin, or when a partner asks to be removed.
---

# finerd points — setup and ledger

finerd points is a set of skills, not a service: no server, no sign-up. Everything lives in the
person's **ledger**, one file in a folder on their computer (default `~/finerd points`), written only
through `bin/commit` in that folder. Scripts are in this skill's `scripts/` folder
(`${CLAUDE_SKILL_DIR}/scripts` in Claude Code and Cowork); they need only Python 3.9+.

Read `references/writes.md` before any change and `references/ledger-format.md` for the format.

## Contract
- **Triggers:** setup; add or correct a card, program, redemption or cost; import a spreadsheet;
  export; a household member's removal request.
- **Inputs:** what the person says or pastes; their ledger; read-only connectors they connected
  (mail for program discovery, a finance app, Sheets).
- **Outputs:** the ledger folder and ledger; the inventory; plain-language answers.
- **Side effects:** creating the ledger folder the person chose; ledger writes for what they asked,
  each checked in a preview first.
- **Stops when:** the person declines; the ledger folder cannot be reached (limited mode); input holds
  card numbers, passwords, codes, keys, member or ID numbers (ask the person to remove them); a script
  refuses (show its message as it is).

| Question | Skill |
|---|---|
| Collect or refresh my points, miles and credits; read this page | `collect` |
| Which credits haven't I used? | `card-credits` |
| What expires soon? Put deadlines in my calendar | `expirations` |
| How many points do I have? | `balances` |
| The report; Year in Review | `points-reports` |

Not in this version: status forecasts, «keep or cancel this card», unattended scheduled refreshes.

## The goal is the finished report, and you lead
**Look it up before you ask.** A question goes to the person only when no connected app, no page behind a sign-in they
already made, and nothing in the ledger can answer it. `next.look_up` names what to find, `references/finding-answers.md` how.

From the first message until the report is shown, you run this as one task: collect everything into the folder, then
build the report. The person signs in and answers; they never have to ask what is next, and they approve no list and no save.
- `ledger.py open`, `progress` and every `apply` print `next`: `do` is for you, `say` is for the person (in their
  language), `waits_for` tells who acts. `null`: do it now, without asking whether to. `"person"`: end your message with
  what `say` asks. Never end with «what would you like to do next?» or with a list of things they could ask you.
- **Save without asking.** Asking for the report is the approval to save what you read in the person's own ledger
  (`references/writes.md`, 4). Check each preview yourself, apply it, and say in one sentence what was saved.
- **Saved data before a sign-in.** Never ask for a sign-in to read again what is saved. First look for this program in the
  ledger and in any earlier finerd points folder or export of the person on this computer. A balance, status, award or date read from the
  program's own page there, no more than 30 days ago, is taken over with its own day and source (`as_of`, `name`), and the
  report shows that day. Ask only for what is missing or older, and say which.
- **One round of sign-ins.** `next.sign_ins` lists every site still to be read. Open them all, each in its own tab, and
  look which are signed in already. Read those first, then name the others in ONE message, never one sign-in at a time.
  When the person is in, open any site whose tab is out of reach in a new one (`references/reading-rules.md`, «Tabs»); read the banks first: they sign people out within minutes.
- **One question at the end.** Whether a program, bank or card is missing is asked once, together with the finished report.
- After a break, in a new conversation or in another app: `open` first, then straight on with `next`. The ledger knows
  where you stopped; do not ask the person.
- «Not now» or a site that is down: go on with the next one in `left` and come back to it at the end. A part the person
  does not want, or the site does not have, is recorded as `skip`; a program or card they never used, as `not_used`; an answer they do not know, as `question:…`
  (`references/record-shapes.md`). Then nobody asks again, and the report names it.
- Do not show a report as finished while `next` is not `report`. If the person wants it sooner, build it and say in one
  sentence what is missing, then go on.

## Starting a conversation
- Claude Code or Cowork: `ledger.py open --folder <folder> --cleanup`.
- Claude chat: check that the person's computer is connected and ask for access to the ledger folder
  only; then follow `writes.md` step 6. No computer connected → **limited mode**: say so first; show
  the last report or read a ledger file the person attaches (`--ledger`, read-only), marked with its
  version and date; write nothing and keep no copy anywhere else.
- `open` (or `ledger.py progress`) also says how far the person is from the full report: for each program, whether its
  balance, history, awards and status are read; for each card, its credits and its transactions; and the `next` step.
  Say in one sentence where they are and take that step.

## Setup (the first thing after installing)
1. Check where you run and whether you can reach a folder on the person's computer. In a few
   sentences give the first-run notice (`references/first-run.md`).
2. Use one dedicated folder, by default `~/finerd points`: look there for a ledger first, else say that you set it up
   there and go on, unless the person wants another one. Keep it outside iCloud, Google Drive, Dropbox and
   OneDrive, and never use a wider folder. Every later conversation must find the ledger there. In the ChatGPT
   desktop app you can usually write only inside the folder opened in the app: if the person opened a
   folder of their own, propose it; if the conversation runs in a folder the app made for it (under
   `Documents/Codex/<date>/`), the next one will not find the ledger, so ask them to open their ledger
   folder with File → Open Folder… (creating it first) and set up there. If they say that
   they have a ledger in another folder, open that one. The time zone comes from the computer. The currency is the one the person
   named, else the currency of their cards, never of the place they are in: American cards mean USD, also in Madrid. Before any card is known, take USD. Do not ask. Asking for the setup or the report approves creating the folder and an empty ledger:
   `ledger.py setup --folder <folder> --name <first name> --timezone <tz> --currency <cur>`.
   In a chat: ask for access to that folder, create `bin/`, `work/`, `journal/`, `backups/`, `locks/` and
   `reports/` in it, deliver `scripts/fp_commit.sh` as `bin/commit`, check its hash against
   `ledger.py script-hash`, and publish the first ledger with `ledger.py chat-setup` (`writes.md` step 6).
3. **Whose accounts.** Start with the person's own; say so, do not ask. A partner collects on their own computer and sends a
   file with points and benefits only (`references/partner-file.md`, scripts in `points-reports`). What the person's own data shows about a partner is recorded without reading the partner's
   accounts, and the report then asks for their part (`references/finding-answers.md`, `others`).
4. **How far back.** History is collected from 1 January of last year: `setup` records it as
   `history_from`. Say so in one sentence; do not ask. Another date only if the person asks, with
   `{"op":"set_setup","key":"history_from","value":"YYYY-MM-DD"}`.
5. **Find their programs and cards yourself.** Do not ask for a list while something connected can answer, and
   do not ask whether you may look: the person connected it and asked for the report. Look now, before your
   first message ends:
   - email: `references/email-senders.md`, method 1 (senders and dates only, one small search per program);
   - a spreadsheet or an app such as AwardWallet the person already named.
   Do not look in a finance app for this list, even when one is connected: a bank's own site shows the cards
   the email missed, and `collect` adds them. Only when nothing is connected or nothing was found, ask in one question for every loyalty program and every credit
   card (also those without a fee, and business cards).
6. **Save what you found, without asking whether the list is right.** The sites themselves show it: an account that does
   not exist is recorded as `not_used` when its site says so. An uncertain one (`email-senders.md`) is not added now; name it in the
   one question at the end. Each found
   one becomes an `add_inventory` item with its owner (`found_by`: `email`, `person`, or `source` for a spreadsheet or AwardWallet); a
   program also gets `add_account` with the same id (its balances are observed on `account:<id>`), and a card gets
   `add_card` with the same id (so what its own site shows reaches the credit calculator) (match the catalog,
   `facts/cards/*.json`; a card outside the catalog is still added). A bank that wrote, also when one of its cards is known, gets
   an `add_inventory` item of kind `bank`: its page shows which cards there are. In the same batch add the program each card earns in
   (`rewards_program` in its catalog file), and say so. Do not ask for opening dates, anniversaries or missing cards:
   the bank's own page shows them. Never card numbers.
7. One batch file, `ledger.py preview --folder <folder> --batch setup.json`, check it yourself, then at once
   `ledger.py apply --folder <folder> --batch setup.json --confirm <hash>`.
8. **Go straight on to the sign-ins:** say in one sentence what you found, and open every site of `next.sign_ins` in the
   person's browser, with one message that names those that need a sign-in. `apply` prints `progress.next`: end with its `say` and hand over
   to `collect`. From then on every write prints the next step, until the report is shown.

### Record shapes
All shapes are in `references/record-shapes.md` (unknown fields are refused).

## Corrections and export
- A wrong observation → `{"op":"void","target":"obs-…","reason":"…"}` plus the right one.
- A record field → `{"op":"amend","target":"cards|accounts|redemptions|costs|certificates|signup_offers",
  "id":"…","field":"…","value":…,"reason":"…"}`; the old value stays in the record's history.
- Two rows the report shows as «possibly the same»: ask the person, then
  `{"op":"resolve_link","link":"lnk-…","decision":"same|different"}`; a row «no longer shown»:
  `{"op":"resolve_not_shown","record":"rec-…","decision":"gone|keep"}`.
- Export: `ledger.py export --folder <folder> --archive <folder>/reports/ledger-<date>.zip` writes one
  portable archive (the ledger, its backups list and journal); `--out <path>` instead writes one CSV per
  collection (formula-safe) for a spreadsheet.
- A ledger file from finerd points 0.1: `ledger.py setup --folder <folder> --import-file <file>` moves it
  into the folder (schema 2; the old file is left as it was).

## Importing a spreadsheet the person already keeps
Read their copy (pasted, uploaded or through their Sheets connector), map cards, programs, balances,
redemptions and costs to the shapes, preview, apply. Template content is never copied into finerd
points; only the person's own data goes into their ledger.

## A household member asks to be removed
`ledger.py redact --folder <folder> --person <id>` prints what goes; show it, and after the person
agrees run it again with `--confirm <hash>`. The same change plans clearing their calendar events
(details and reminders removed, events kept, never deleted): run `ledger.py pending --folder <folder>` and
carry out each planned clearing as `writes.md` step 7 says. The older copies in the ledger folder (backups,
saved batches, working files) are cleaned the next time Claude Code or Cowork opens the folder
(`open --cleanup`); until then say so. Tell them plainly what stays: old conversations, exports the
person made, and anything in finance apps.
