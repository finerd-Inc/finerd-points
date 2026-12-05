# finerd points

Open, crowdsourced skills for AI assistants that collect your points, miles, card credits and deadlines
from whatever you open, keep them in a ledger on your own computer, and show you a report. No server,
no sign-up.

finerd points is a community project: anyone can add or correct a card, a loyalty program, a
credit or a way to read a site with a pull request, and the finerd team checks every change before
it ships ([CONTRIBUTING.md](CONTRIBUTING.md)).

- **The plugin:** [`plugins/finerd-points`](plugins/finerd-points/README.md) — what it does, what it
  runs, reads, sends and stores.
- **Install in Claude Code:** `/plugin marketplace add finerd-Inc/finerd-points`, then
  `/plugin install finerd-points@finerd`.
- **Install in ChatGPT (desktop app), no Terminal:** in the app open **Plugins**, press **Add** →
  **Add a marketplace**, type `finerd-Inc/finerd-points` in **Source** and press **Add marketplace**;
  then open **finerd-points** in the plugin list and press **Install plugin**. A ChatGPT chat cannot install
  it for you: its sandbox stops it, so these buttons are the way. Then open a folder for your ledger
  (File → Open Folder…) and chat there: by default ChatGPT writes only inside the folder you opened.
  ChatGPT on the web and on a phone cannot reach that folder. If you use the Codex command-line tool,
  `codex plugin marketplace add finerd-Inc/finerd-points`, then `codex plugin add finerd-points@finerd`
  does the same.
- **Contribute** a card, a program, a finance-app skill, a program sender or a short path:
  [CONTRIBUTING.md](CONTRIBUTING.md). The finerd team reviews and merges every change.

Repository layout: `shared/` holds the single source of scripts (`lib/`, including the commit
script `fp_commit.sh`), the facts catalog (`facts/`), finance-app skills (`apps/`), short paths
(`short-paths/`) and references; `tools/build.py` copies them into each self-contained skill folder,
and CI checks the copies. `tests/` holds the method's worked cases and synthetic fixtures.

MIT License. Card and program names belong to their owners; see NOTICE.
