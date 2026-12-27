# finerd points

Open, crowdsourced skills for AI assistants that collect your points, miles, card credits and deadlines
from whatever you open, keep them in a ledger on your own computer, and show you a report. No server,
no sign-up.

## Getting started

Ask Claude or ChatGPT on your computer (macOS) to do it, with this link:

| You want | Send |
|---|---|
| Your points report | `Install https://github.com/finerd-Inc/finerd-points and make my points report` |
| A file with your points for your partner's report | `Install https://github.com/finerd-Inc/finerd-points and make a points file for my partner, in US dollars` (the currency of your partner's report) |
| The newest version, with the data you already have | `Update the finerd points plugin from https://github.com/finerd-Inc/finerd-points and go on` |

Use an app that can run commands on your computer: the Code tab of the Claude desktop app, Claude Code, or the ChatGPT desktop app with
a folder open. A chat in a browser or on a phone cannot install it. The app asks you to approve the installation; later you sign in to your
own accounts yourself.

### What the installation does

Two commands add this repository as a plugin source and install the plugin for your user account:

- Claude: `claude plugin marketplace add finerd-Inc/finerd-points` and `claude plugin install finerd-points@finerd`
- ChatGPT and Codex: `codex plugin marketplace add finerd-Inc/finerd-points` and `codex plugin add finerd-points@finerd`

**Updating** an installed copy takes the same way, and what is saved in the ledger folder stays:

- Claude: `claude plugin marketplace update finerd` and `claude plugin update finerd-points@finerd`
- ChatGPT and Codex: `codex plugin marketplace upgrade finerd` and `codex plugin add finerd-points@finerd`
- A plain copy: `git pull` in it

The conversation that installed or updated the plugin can go on without a restart: `claude plugin list --json` (or the output of `codex plugin add`)
shows the plugin's folder, and the skills are plain text files in it. `${CLAUDE_SKILL_DIR}` in them means the folder of that `SKILL.md`.

**Without installing:** the skills also run from a plain copy, for example when the ChatGPT app's sandbox does not let a chat install
plugins. `git clone --depth 1 https://github.com/finerd-Inc/finerd-points.git` in the open folder is enough, and the plugin's folder is
then `finerd-points/plugins/finerd-points`. The ledger goes into its own folder beside the copy.

In the plugin's folder:

- Set up, collect, report: `skills/points/SKILL.md`
- A points file for a partner, and adding a partner's file: `skills/points-reports/references/partner-file.md`

What it runs, reads and stores, and what never leaves your computer: [`plugins/finerd-points`](plugins/finerd-points/README.md).
To remove it: `claude plugin uninstall finerd-points@finerd`.

## About

finerd points is a community project: anyone can add or correct a card, a loyalty program, a
credit or a way to read a site with a pull request, and the finerd team checks every change before
it ships ([CONTRIBUTING.md](CONTRIBUTING.md)).

- **The plugin:** [`plugins/finerd-points`](plugins/finerd-points/README.md) — what it does, what it
  runs, reads, sends and stores.
- **Install by hand:** [`plugins/finerd-points`](plugins/finerd-points/README.md#install).
- **Contribute** a card, a program, a finance-app skill, a program sender or a short path:
  [CONTRIBUTING.md](CONTRIBUTING.md). The finerd team reviews and merges every change.

Repository layout: `shared/` holds the single source of scripts (`lib/`, including the commit
script `fp_commit.sh`), the facts catalog (`facts/`), finance-app skills (`apps/`), short paths
(`short-paths/`) and references; `tools/build.py` copies them into each self-contained skill folder,
and CI checks the copies. `tests/` holds the method's worked cases and synthetic fixtures.

MIT License. Card and program names belong to their owners; see NOTICE.
