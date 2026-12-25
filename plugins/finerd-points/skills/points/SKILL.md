---
name: points
description: Sets up finerd points and maintains the person's ledger — first-time setup with the ledger folder and the list of their programs and cards (optionally found in their connected email), adding or correcting cards, programs, redemptions, costs and household members, importing a points spreadsheet, exporting, or removing a household member's data. Use when someone says «set up finerd points», «make my points report» with no ledger yet, «continue my points report», «start tracking my points/cards», «add my new card», «correct my ledger», «import my points spreadsheet», «export my ledger», right after installing the plugin, or when a partner asks to be removed.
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
- **Side effects:** creating the ledger folder the person chose; ledger writes they approved in one
  preview.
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
From the first message until the report is shown, you run this as one task: collect everything into the folder, then
build the report. The person signs in, answers and says yes; they never have to ask what is next.
- `ledger.py open`, `progress` and every `apply` print `next`: `do` is for you, `say` is for the person (in their
  language), `waits_for` tells who acts. `null`: do it now, without asking whether to. `"person"`: end your message with
  what `say` asks. Never end with «what would you like to do next?» or with a list of things they could ask you.
- Put the preview of one source and the next sign-in in the same message («Is this right? If yes, open … next»), so one
  answer moves two steps.
- After a break, in a new conversation or in another app: `open` first, then straight on with `next`. The ledger knows
  where you stopped; do not ask the person.
- «Not now» or a site that is down: go on with the next one in `left` and come back to it at the end. A part the person
  does not want, or the site does not have, is recorded as `skip`; an answer they do not know, as `question:…`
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
2. Ask for one dedicated folder (default `~/finerd points`, outside iCloud, Google Drive, Dropbox or
   OneDrive) and never a wider one. Every later conversation must find the ledger there. In the ChatGPT
   desktop app you can usually write only inside the folder opened in the app: if the person opened a
   folder of their own, propose it; if the conversation runs in a folder the app made for it (under
   `Documents/Codex/<date>/`), the next one will not find the ledger, so ask them to open their ledger
   folder with File → Open Folder… (creating it first) and set up there. Before a new setup, ask whether
   they already have a ledger in another folder. Choosing the folder approves creating it and an empty
   ledger there:
   `ledger.py setup --folder <folder> --name <first name> --timezone <tz> --currency <cur>`.
   In a chat: ask for access to that folder, create `bin/`, `work/`, `journal/`, `backups/`, `locks/` and
   `reports/` in it, deliver `scripts/fp_commit.sh` as `bin/commit`, check its hash against
   `ledger.py script-hash`, and publish the first ledger with `ledger.py chat-setup` (`writes.md` step 6).
3. **Whose accounts.** Ask whose accounts belong in this ledger (a partner's only with their consent,
   recorded with `add_person`).
4. **How far back.** History is collected from 1 January of last year: `setup` records it as
   `history_from`. Say so in one sentence; do not ask. Another date only if the person asks, with
   `{"op":"set_setup","key":"history_from","value":"YYYY-MM-DD"}`.
5. **Programs from email (optional).** If the person's mail is connected to their AI and they confirm
   the mailbox is their own and not shared with anyone outside this ledger, offer to look for which
   programs they have, by the rules in `references/email-senders.md`: search by those sender domains
   and a date range only, never open a message, and show what you found as «possible programs». If
   the connector returns subjects or snippets for such a search, do not run it; ask the person to list
   their programs instead. Record a program only when the person confirms it and that it is theirs
   (`add_inventory` with `found_by: "email"`).
6. Ask what they have, all of it in one question: every loyalty program, every credit card (also those without a fee or
   credits, and business cards), apps (AwardWallet, a finance app), spreadsheets. Each
   becomes an `add_inventory` item with its owner; a program also gets `add_account` with the same id (its
   balances are observed on `account:<id>`), and a card gets `add_card` with the same id (so what its own
   site shows reaches the credit calculator) (match the catalog,
   `facts/cards/*.json`; a card outside the catalog is still added; for anniversary-based credits ask
   the open date or the anniversary MM-DD; never card numbers, last four digits optional). In the same
   batch add the program each card earns in (`rewards_program` in its catalog file) when they did not name it, and say so.
7. One batch file, `ledger.py preview --folder <folder> --batch setup.json`, show it, then
   `ledger.py apply --folder <folder> --batch setup.json --confirm <hash>`.
8. **Go on to the first sign-in in the same message.** `apply` prints `progress.next`: end with its `say` and hand over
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
