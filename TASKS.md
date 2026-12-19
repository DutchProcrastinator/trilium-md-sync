# TASKS.md — Project State & Continuity Tracker

## Current Focus
First real run against https://trilium.example.com.

## Immediate Next Steps
1. User creates an ETAPI token and puts it in `~/.config/trilium-md-sync/config`.
2. `trilium-md-sync info` (record Trilium version), then dry-run + real sync of one repo.
3. Run `./install.sh` (global hooksPath) and `sync-all` for the initial import.
4. Optional: rewrite relative links between `.md` files into Trilium internal links.

## Active Bugs / Blockers
- Waiting for the ETAPI token.

## Recently Completed
- [2026-12-19] Initialized project scaffold and repository.
- [2026-12-19] Sync CLI, hook dispatcher, installer and fake-ETAPI tests (all passing).
