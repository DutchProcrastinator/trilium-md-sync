#!/bin/sh
# trilium-md-sync installer. Usage: ./install.sh [--uninstall]
# Copyright (C) 2026 DutchProcrastinator
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu

here=$(cd "$(dirname "$0")" && pwd)
hooks="$here/hooks"
bin="$HOME/.local/bin/trilium-md-sync"
confdir="$HOME/.config/trilium-md-sync"
current=$(git config --global --get core.hooksPath || true)

if [ "${1:-}" = "--uninstall" ]; then
    if [ "$current" = "$hooks" ]; then
        git config --global --unset core.hooksPath
        echo "removed global core.hooksPath"
    fi
    [ -L "$bin" ] && rm "$bin" && echo "removed $bin"
    echo "config in $confdir left in place"
    exit 0
fi

if [ -n "$current" ] && [ "$current" != "$hooks" ]; then
    echo "core.hooksPath is already set globally to: $current" >&2
    echo "Not overwriting it. Copy or symlink $hooks/* into that folder instead." >&2
    exit 1
fi

python3 -c 'import markdown' 2>/dev/null || {
    echo "python3 'markdown' module missing: sudo dnf install python3-markdown (or pip install --user markdown)" >&2
    exit 1
}

mkdir -p "$(dirname "$bin")"
ln -sfn "$here/trilium_md_sync.py" "$bin"
echo "linked $bin"

git config --global core.hooksPath "$hooks"
echo "set global core.hooksPath = $hooks"

if [ ! -f "$confdir/config" ]; then
    mkdir -p "$confdir"
    install -m 600 "$here/config.example" "$confdir/config"
    echo "created $confdir/config: put your ETAPI token in it"
else
    echo "kept existing $confdir/config"
fi
echo "done. Test with: trilium-md-sync info"
