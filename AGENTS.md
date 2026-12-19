# AGENTS.md — trilium-md-sync

Mirrors all `.md` files of every repo in `~/Documents/Projects/` into a self-hosted
Trilium (https://trilium.example.com) via ETAPI, right after each `git push`.
Stack: Python 3 (stdlib + `markdown`), POSIX sh git hook dispatcher.

## Cold start
Read `HANDOFF.md` (if present), `TASKS.md` and `DECISIONS.md` before exploring or editing.

## State sync
- Verify before recording anything as done.
- Keep `TASKS.md`, `DECISIONS.md`, `README.md` and `HANDOFF.md` current.
- Keep this file strictly under 60 lines.

## Layout
- `trilium_md_sync.py` — CLI (`info`, `sync [repo]`, `sync-all`, `--dry-run`).
- `hooks/_dispatch` — global `core.hooksPath` target; every hook name is a symlink
  to it. Runs the repo's own `.git/hooks/<name>` first, and on pre-push starts the
  background sync once the remote-tracking ref shows the push landed.
- `install.sh` — symlinks the CLI into `~/.local/bin`, sets the global hooksPath,
  creates `~/.config/trilium-md-sync/config` (chmod 600) from `config.example`.
- `tests/test_sync.py` — end-to-end tests against an in-memory fake ETAPI.

## Coding standards
- Never commit the ETAPI token; it lives only in `~/.config/trilium-md-sync/config`.
- The hook must never slow down or fail a push because of Trilium: all Trilium
  work runs in the background, output goes to `~/.local/state/trilium-md-sync/sync.log`.
- Notes are found by labels (`mdSyncRoot`, `mdSyncRepo`, `mdSyncDir`, `mdSyncPath`,
  `mdSyncHash`); keep sync idempotent. Never touch notes without these labels.
- Call git with argument lists, never `shell=True`.

## Verification
- `python3 -m unittest discover -s tests`
- `sh -n hooks/_dispatch`
- Against the real server: `trilium-md-sync --dry-run sync <repo>` first.

## Git
Make small atomic commits after verified changes, then `git push` to `origin`
without asking, when a remote is configured.
