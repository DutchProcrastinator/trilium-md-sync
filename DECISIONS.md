# DECISIONS.md — Architecture Decision Log

- [2026-12-19] Trigger via a global `core.hooksPath` pre-push hook that syncs in the background after the push is confirmed — git has no client-side post-push hook; a `git push` wrapper/alias would miss pushes from IDEs and other tools. No repo had local hooks and no global hooksPath was set.
- [2026-12-19] The hook dir is a dispatcher that chains to each repo's own `.git/hooks/<name>` — a global hooksPath otherwise silently disables per-repo hooks.
- [2026-12-19] "Push landed" = remote-tracking ref equals the pushed HEAD (polled up to 3 min) — avoids syncing after a rejected push without an extra network call.
- [2026-12-19] Sync files as committed in HEAD (`git ls-tree`/`git show`), not the working tree — the notes should match what was pushed; non-git folders fall back to files on disk.
- [2026-12-19] Notes identified by labels (`mdSyncRepo`, `mdSyncPath`, `mdSyncDir`, `mdSyncHash`) — idempotent, survives moving notes around in Trilium; unchanged files are skipped by hash so no needless revisions.
- [2026-12-19] Deleted files → note deleted via ETAPI (Trilium soft-deletes, recoverable via Recent changes) — keeps the tree tidy.
- [2026-12-19] Subfolders become nested folder notes titled `<dir>/` — mirrors the repo layout.
- [2026-12-19] Python stdlib `urllib` + `markdown` (`extra`, `sane_lists`) — `markdown` is already installed; no `requests` dependency needed.
