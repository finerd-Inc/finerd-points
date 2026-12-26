# Security

Report vulnerabilities privately through GitHub: the repository's **Security** tab →
**Report a vulnerability** (https://github.com/finerd-Inc/finerd-points/security/advisories/new),
not in public issues. We answer within five working days.

## What we treat as security issues
- A skill instruction or script that could send a person's data anywhere, write to another app without
  the person's yes, delete anything, or store card numbers, passwords, codes, keys or ID numbers.
- Prompt injection through statements, emails, web pages or catalog text that changes what a
  skill does.
- A build or release that ships files other than the reviewed ones.

## How the project protects people
- Skills only, no server. Scripts use only the Python standard library and never open the network. The
  program logos and card pictures on the report page are files in the plugin; each one is listed with its
  source and hash in `facts/pictures.json`, and the build refuses any other picture.
- Every write is previewed as one batch, and the ledger refuses a batch whose previewed hash does not match. Asking for
  the report approves saving what was read in the person's own ledger, so the assistant checks those previews itself; the
  person sees and approves the preview before anything is written into another app, before a household member's data is
  removed, and before something they told us is overwritten. The ledger writes only with the writer lease and never
  deletes (the one exception is a household member's privacy withdrawal).
- External writes carry deterministic operation ids and are confirmed only after a read-back.
- Main is protected; changes to skill instructions, connector write rules, the runner, host
  allowlists and build settings need a code owner's approval.
