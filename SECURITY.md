# Security

Report vulnerabilities privately through GitHub: the repository's **Security** tab →
**Report a vulnerability** (https://github.com/finerd-Inc/finerd-points/security/advisories/new),
not in public issues. We answer within five working days.

## What we treat as security issues
- A skill instruction or script that could send a person's data anywhere, write to an app without
  a preview, delete anything, or store card numbers, passwords, codes, keys or ID numbers.
- Prompt injection through statements, emails, web pages or catalog text that changes what a
  skill does.
- A build or release that ships files other than the reviewed ones.

## How the project protects people
- Skills only, no server. Scripts use only the Python standard library. One script opens the network:
  `pictures.py` fetches program logos and card pictures for the report page from the hosts listed in it
  (Apple's App Store, the card issuers, two programs' own sites and Google's icon service). It sends nothing from the ledger: every
  person asks for the same whole list, so nobody learns which programs or cards are theirs. The pictures are
  kept in the ledger folder, and `report.py --no-pictures` leaves them out. No other script may open the network.
- Every write is previewed as one batch; the ledger refuses a batch whose hash the person did not
  see, writes only with the writer lease, and never deletes (the one exception is a household
  member's privacy withdrawal, previewed).
- External writes carry deterministic operation ids and are confirmed only after a read-back.
- Main is protected; changes to skill instructions, connector write rules, the runner, host
  allowlists and build settings need a code owner's approval.
