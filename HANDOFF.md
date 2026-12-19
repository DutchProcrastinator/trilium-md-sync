# HANDOFF

## Completed
- Built `trilium_md_sync.py`, `hooks/_dispatch`, `install.sh`, tests against a fake ETAPI.
- Hook tested in a sandbox: push returns instantly, local hooks still run, sync only after a successful push.

## Current State
- On `main`, remote https://github.com/DutchProcrastinator/trilium-md-sync.
- Not installed yet (no global hooksPath set); no ETAPI token yet.

## Next Step
- Get the token into `~/.config/trilium-md-sync/config`, run `trilium-md-sync info`,
  then `--dry-run sync` and a real sync of this repo, then `./install.sh` and `sync-all`.
