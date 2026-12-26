# How finerd points writes (all skills)

1. **On request.** Asking for the report, a collection or a correction approves saving its result in the person's own
   ledger. It approves nothing in any other app, and no removal of anybody's data.
2. **One ledger, one folder.** The ledger is `ledger.json` in the person's ledger folder (default
   `~/finerd points`). Nothing replaces it except `bin/commit` in that folder. Never write
   `ledger.json` any other way — not with a file tool, not with a connector's overwrite, never with
   `force`.
3. **Open first.** At the start of every conversation run `ledger.py open --folder <folder>`
   (Claude Code and Cowork add `--cleanup`). It finishes or abandons any write a crashed
   conversation left half done and checks the journal. Tell the person the version and date it
   prints. If it reports a problem with the journal, show it as it is and write nothing until the
   person has seen it.
4. **One preview for the whole batch.** Put every change (ledger records, calendar events, finance
   app records) into one batch file, run `ledger.py preview --folder <folder> --batch <file>` and
   read it — it lists the real values that will be written — then `ledger.py apply --folder <folder> --batch <file>
   --confirm <hash>`. `apply` refuses a batch whose preview was not made in the last hour.
   **A batch that changes only the ledger or the card archive** is your check, not a question: compare it with the page,
   apply it at once and say in one sentence what was saved. Correct a mistake instead of asking about it.
   **Show the text and wait for a yes only when the batch**
   - writes into another app (calendar, finance app);
   - removes a household member's data;
   - overwrites something the person told you themselves (`source.kind` `person`) with another value.
   Questions only the person can answer (rows that may be the same, another person's accounts, one permission for
   downloads) stay questions. Permissions are asked together, once, before collecting; questions about the
   report one at a time after it is shown (`finding-answers.md`, «One question at a time»).
5. **If another conversation wrote first,** `apply` reloads the ledger and publishes your batch
   only if it still reads exactly as it was previewed. Otherwise it returns `needs_preview` with
   the new text: check it again (or show it again, where point 4 needs a yes). Nothing you prepared is lost.
6. **In a chat with the person's computer connected,** the folder is on their computer:
   - ask for access to the ledger folder only, never a wider one;
   - check `bin/commit` on the computer: `shasum -a 256 "<folder>/bin/commit"` must equal
     `ledger.py script-hash`; if it does not, deliver `scripts/fp_commit.sh` as `bin/commit` again;
   - bring `ledger.json` into the conversation and note its hash as the computer reports it
     (`shasum -a 256 "<folder>/ledger.json"`);
   - `ledger.py preview --ledger ledger.json --batch <file> --save seen.json`, check the text
     (point 4), then `ledger.py chat-prepare --ledger ledger.json --base-hash <hash>
     --batch <file> --confirm <batch hash> --seen seen.json --out outbox`;
   - deliver the three outbox files into `<folder>/work/` under their own names (never overwrite a
     file), then run on the computer the command `chat-prepare` printed and read its `RESULT` line;
     after `RESULT=committed`, bring `ledger.json` in again and run `ledger.py progress --ledger
     ledger.json` for the next step toward the full report (it cannot see the card archives, which are in the folder);
   - after any refusal, rename the delivered files to `done-<name>` on the computer (they are never
     published). `RESULT=refused CODE=10` means another conversation wrote first: bring `ledger.json` in
     again and repeat `chat-prepare` with the same batch; if it answers `needs_preview`, check the new text.
   - the outcome of a write into another app (step 7): `ledger.py chat-op --ledger ledger.json --base-hash
     <hash> --op-id <op> --state sent|confirmed|unknown|failed [--destination-id … --read-back '…'] --out
     outbox`, then deliver and run it the same way;
   - the first ledger in a new folder: `ledger.py chat-setup --name … --timezone … --currency …
     --location "<folder>" --out outbox` after `bin/commit` is in place, then deliver and run it.
   - a ledger with `loyalty_history` keeps activity in separate files, so a chat can record balances,
     new accounts and cards there, but `chat-prepare` refuses activity rows and a change of an account's
     owner: do those in Claude Code, Cowork or ChatGPT with the folder open.
   A chat cannot delete files; old work files are cleaned up next time Claude Code or Cowork opens
   the ledger.
7. **Other apps, step by step.** `apply` records external writes as `planned`. For each one:
   - search the destination first (calendar: the event id from the ledger, or the text
     `[finerd points op-…]` that every event description carries; finance app: the op id in the
     note or tag, or the transaction id); if it already exists, do not write again;
   - perform it through the person's connector; run `ledger.py op --folder <folder> --op-id … --state sent`;
   - read it back from the destination and run `ledger.py op … --state confirmed --destination-id <id>
     --read-back '<values you read back>'`, using the destination's real values mapped to the plan's
     keys, never the plan itself. An incomplete or different read-back is refused: mark `unknown`,
     look again, and resolve it;
   - if the connector errored or timed out, mark `unknown`, then check the destination and mark
     `confirmed` or `failed` before any retry.
8. **Never delete, archive, hide or share** in any app. A changed deadline updates the existing
   event; a used credit gets «✓» in its event title and its reminder removed. The one deletion is a
   household member's privacy withdrawal from the ledger (see the `points` skill).
9. **Where duplicates cannot be checked,** do not write: give the person an import file instead.
10. **Before the first write to a finance app,** tell the person how to switch off delete,
   bulk-edit, archive, hide and share tools for that connector in their AI app's connector settings.
11. **Limited mode writes nothing.** When the folder cannot be reached (computer asleep, desktop app
   closed, phone only), say so first; you may show the last report or read a ledger the person
   attaches, marked with its version and date. Never start a collection you cannot save, and never
   keep a second copy anywhere else.
12. **Report honestly:** «event created» and «reminder set» are separate facts; say which reminder
   the event really has, as read back. Partial success is partial: list what failed and why.
