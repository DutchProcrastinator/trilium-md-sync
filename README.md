# trilium-md-sync

Mirror the Markdown documentation of all your git projects into a self-hosted
[Trilium](https://github.com/TriliumNext/Trilium) instance, automatically after every `git push`.

```
Projecten
├── svcwatch
│   ├── README.md
│   ├── HANDOFF.md
│   ├── TASKS.md
│   └── docs/
│       └── usage.md
└── pc-bot
    └── ...
```

## Features
- Syncs every `.md` file of a repo (as committed in `HEAD`) to Trilium text notes, Markdown rendered to HTML
- One root note, one note per repo, nested folder notes for subdirectories
- Idempotent: notes are tracked with labels (`#mdSyncRepo`, `#mdSyncPath`, ...), unchanged files are skipped, deleted files are removed
- Skips `node_modules`, `vendor`, `venv`, `dist`, `build` and similar
- Runs after each push in the background: never slows down or breaks a push, even when Trilium is down
- Keeps working per-repo git hooks (the global hook chains to `.git/hooks/<name>`)
- `sync-all` for the initial import, `--dry-run` to preview

## Stack
Python 3 (standard library + `markdown`), a POSIX sh git hook, Trilium ETAPI.

## Install
1. Install the Markdown module if needed: `sudo dnf install python3-markdown` (or `pip install --user markdown`).
2. From the cloned folder run `./install.sh`. It
   - links `trilium-md-sync` into `~/.local/bin`,
   - sets `git config --global core.hooksPath` to this repo's `hooks/` folder (it refuses if you already have another global hooksPath),
   - creates `~/.config/trilium-md-sync/config` (chmod 600).
3. In Trilium: *Options → ETAPI → Create new ETAPI token*, and put it in the config as `ETAPI_TOKEN=...`.
4. Check: `trilium-md-sync info` prints the Trilium version.
5. Initial import: `trilium-md-sync --dry-run sync-all`, then `trilium-md-sync sync-all`.

Uninstall with `./install.sh --uninstall` (removes the global hooksPath and the symlink; notes stay in Trilium).

## Usage
```sh
trilium-md-sync info                 # Trilium version, tests URL + token
trilium-md-sync sync [repo]          # sync one repo (default: current dir)
trilium-md-sync sync-all             # sync every folder in PROJECTS_DIR
trilium-md-sync --dry-run sync ...   # show what would happen, change nothing
```
Disable the hook for one push with `TRILIUM_MD_SYNC=0 git push`.
The background sync logs to `~/.local/state/trilium-md-sync/sync.log`.

## How the trigger works
Git has no client-side *post*-push hook. The `pre-push` hook therefore starts a
background job and returns immediately. That job waits (max 3 minutes) until git
has updated the remote-tracking ref to the pushed commit, which only happens when
the push succeeded, and then syncs. Only repos directly inside `PROJECTS_DIR`
are synced.

Trade-offs: a global `core.hooksPath` replaces per-repo hook folders, which is why
`hooks/_dispatch` forwards every common hook to `.git/hooks/<name>`. Tools that
set a *local* `core.hooksPath` (e.g. husky) bypass it for that repo. Notes in
Trilium are overwritten on the next sync, so edit the Markdown in the repo.

## Development
`python3 -m unittest discover -s tests` runs end-to-end tests against a fake ETAPI server.
See `AGENTS.md`, `TASKS.md`, `DECISIONS.md` and `HANDOFF.md` for project state.

## License
GPL-3.0-or-later
