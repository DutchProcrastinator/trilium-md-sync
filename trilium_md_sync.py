#!/usr/bin/env python3
# trilium-md-sync - mirror the Markdown files of git repos into Trilium notes.
# Copyright (C) 2026 DutchProcrastinator
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sync all .md files of a repo (as committed in HEAD) into Trilium via ETAPI.

Tree in Trilium:  <root note "Projecten"> / <repo> / [<dir> /] <file.md>
Notes are found again through labels, so re-running updates instead of duplicating:
  #mdSyncRoot                  the root note
  #mdSyncRepo=<repo>           every note belonging to a repo
  #mdSyncDir=<rel dir>         folder notes
  #mdSyncPath=<rel path>       file notes
  #mdSyncHash=<sha1>           hash of the source, to skip unchanged files
"""

import argparse
import hashlib
import html
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

import markdown

CONFIG_PATH = Path(os.environ.get("TRILIUM_MD_SYNC_CONFIG",
                                  "~/.config/trilium-md-sync/config")).expanduser()
DEFAULTS = {
    "TRILIUM_URL": "https://trilium.example.com",
    "ETAPI_TOKEN": "",
    "ROOT_TITLE": "Projecten",
    "ROOT_PARENT": "root",
    "PROJECTS_DIR": "~/Documents/Projects",
}
# Directory names that are never synced, wherever they appear in the path.
SKIP_DIRS = {
    ".git", "node_modules", "vendor", "vendored", "third_party", "third-party",
    "venv", ".venv", "env", "__pycache__", "site-packages", "dist", "build",
    "target", ".tox", ".next", ".nuxt", ".cache", ".pytest_cache", ".mypy_cache",
    "bower_components", "Pods", ".gradle", ".idea", ".vscode",
}
MD_EXTENSIONS = ["extra", "sane_lists"]
TIMEOUT = 20


def log(msg):
    print(msg, flush=True)


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        for line in CONFIG_PATH.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            cfg[key.strip()] = value.strip().strip('"').strip("'")
    for key in DEFAULTS:
        if os.environ.get(key):
            cfg[key] = os.environ[key]
    cfg["TRILIUM_URL"] = cfg["TRILIUM_URL"].rstrip("/")
    cfg["PROJECTS_DIR"] = str(Path(cfg["PROJECTS_DIR"]).expanduser().resolve())
    return cfg


# ---------------------------------------------------------------- ETAPI client

class EtapiError(RuntimeError):
    pass


class Etapi:
    def __init__(self, url, token, dry_run=False):
        if not token:
            raise EtapiError(f"no ETAPI_TOKEN set in {CONFIG_PATH}")
        self.base = url + "/etapi"
        self.token = token
        self.dry_run = dry_run
        self._fake_id = 0

    def request(self, method, path, body=None, raw=False):
        data = None
        headers = {"Authorization": self.token}
        if body is not None:
            if isinstance(body, str):
                data = body.encode()
                headers["Content-Type"] = "text/plain; charset=utf-8"
            else:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise EtapiError(f"{method} {path} -> HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise EtapiError(f"{method} {path} -> {e}") from None
        if raw:
            return payload.decode(errors="replace")
        return json.loads(payload) if payload else None

    def write(self, method, path, body=None):
        """Mutating call; skipped (and faked) in dry-run mode."""
        if self.dry_run:
            self._fake_id += 1
            return {"note": {"noteId": f"dry{self._fake_id}"}}
        return self.request(method, path, body)

    def app_info(self):
        return self.request("GET", "/app-info")

    def search(self, query, ancestor=None):
        params = {"search": query, "limit": "10000"}
        if ancestor:
            params["ancestorNoteId"] = ancestor
        res = self.request("GET", "/notes?" + urllib.parse.urlencode(params))
        return res.get("results", [])

    def create_note(self, parent, title, content, position=None):
        body = {"parentNoteId": parent, "title": title, "type": "text",
                "content": content}
        if position is not None:
            body["notePosition"] = position
        return self.write("POST", "/create-note", body)["note"]["noteId"]

    def set_content(self, note_id, content):
        self.write("PUT", f"/notes/{note_id}/content", content)

    def set_title(self, note_id, title):
        self.write("PATCH", f"/notes/{note_id}", {"title": title})

    def add_label(self, note_id, name, value=""):
        self.write("POST", "/attributes",
                   {"noteId": note_id, "type": "label", "name": name, "value": value})

    def set_label_value(self, attribute_id, value):
        self.write("PATCH", f"/attributes/{attribute_id}", {"value": value})

    def delete_note(self, note_id):
        self.write("DELETE", f"/notes/{note_id}")


def label(note, name):
    """Return (attributeId, value) of the first label called name, or (None, None)."""
    for attr in note.get("attributes", []):
        if attr.get("type") == "label" and attr.get("name") == name:
            return attr.get("attributeId"), attr.get("value", "")
    return None, None


def q(value):
    """Quote a value for a Trilium search string."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------------- repo reading

def git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, timeout=60, check=check).stdout


def is_skipped(rel):
    return any(part in SKIP_DIRS for part in PurePosixPath(rel).parts[:-1])


def collect_md(repo):
    """Return {relative posix path: markdown text} for the repo.

    Git repos: files as committed in HEAD (what was just pushed).
    Other folders: files on disk.
    """
    files = {}
    head_ok = (repo / ".git").exists() and subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "-q", "HEAD"],
        capture_output=True, timeout=30).returncode == 0
    if head_ok:
        out = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z",
                              "--name-only", "HEAD"], capture_output=True,
                             timeout=60, check=True).stdout.decode()
        for rel in filter(None, out.split("\0")):
            if rel.lower().endswith(".md") and not is_skipped(rel):
                blob = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel}"],
                                      capture_output=True, timeout=60).stdout
                files[rel] = blob.decode("utf-8", errors="replace")
    else:
        for root, dirs, names in os.walk(repo):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in names:
                if name.lower().endswith(".md"):
                    path = Path(root) / name
                    rel = path.relative_to(repo).as_posix()
                    files[rel] = path.read_text(encoding="utf-8", errors="replace")
    return files


def remote_url(repo):
    try:
        url = git(repo, "remote", "get-url", "origin").strip()
    except (subprocess.CalledProcessError, OSError):
        return ""
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url[len("git@github.com:"):]
    return url.removesuffix(".git") if url.startswith("http") else url


def head_info(repo):
    try:
        return git(repo, "log", "-1", "--format=%h %cs %s").strip()
    except (subprocess.CalledProcessError, OSError):
        return ""


# ---------------------------------------------------------------- rendering

def render_file(repo_name, rel, text, url):
    body = markdown.markdown(text, extensions=MD_EXTENSIONS, output_format="html")
    src = html.escape(f"{repo_name}/{rel}")
    if url.startswith("https://github.com/"):
        src = f'<a href="{html.escape(url)}/blob/HEAD/{html.escape(rel)}">{src}</a>'
    banner = (f"<p><em>Automatisch gesynct uit {src} door trilium-md-sync. "
              f"Wijzigingen hier worden bij de volgende push overschreven.</em></p>")
    return banner + body


def render_repo(repo_name, url, head, count):
    parts = [f"<p><strong>{html.escape(repo_name)}</strong></p>"]
    if url:
        link = (f'<a href="{html.escape(url)}">{html.escape(url)}</a>'
                if url.startswith("http") else html.escape(url))
        parts.append(f"<p>Repo: {link}</p>")
    if head:
        parts.append(f"<p>Laatste commit: <code>{html.escape(head)}</code></p>")
    parts.append(f"<p>{count} Markdown-bestand(en), automatisch gesynct door "
                 f"trilium-md-sync.</p>")
    return "".join(parts)


def sort_key(rel):
    """README first, then the continuity docs, then alphabetical."""
    name = PurePosixPath(rel).name.upper()
    order = {"README.MD": 0, "HANDOFF.MD": 1, "TASKS.MD": 2, "DECISIONS.MD": 3,
             "AGENTS.MD": 4}
    return (order.get(name, 9), rel.lower())


def content_hash(text):
    return hashlib.sha1(text.encode()).hexdigest()


# ---------------------------------------------------------------- sync logic

def ensure_root(api, cfg):
    hits = api.search("#mdSyncRoot")
    if hits:
        return hits[0]["noteId"]
    log(f"creating root note '{cfg['ROOT_TITLE']}'")
    note_id = api.create_note(cfg["ROOT_PARENT"], cfg["ROOT_TITLE"],
                              "<p>Markdown-documentatie van alle projecten, "
                              "automatisch gesynct door trilium-md-sync.</p>")
    api.add_label(note_id, "mdSyncRoot")
    api.add_label(note_id, "sorted")
    return note_id


def sync_repo(api, cfg, repo, root_id=None):
    repo = Path(repo).resolve()
    name = repo.name
    files = collect_md(repo)
    url = remote_url(repo)
    stats = {"created": 0, "updated": 0, "unchanged": 0, "deleted": 0}
    root_id = root_id or ensure_root(api, cfg)

    existing = api.search(f"#mdSyncRepo={q(name)}")
    repo_note = next((n for n in existing if label(n, "mdSyncDir")[1] is None
                      and label(n, "mdSyncPath")[1] is None), None)
    dir_notes = {label(n, "mdSyncDir")[1]: n for n in existing
                 if label(n, "mdSyncDir")[1] is not None}
    file_notes = {label(n, "mdSyncPath")[1]: n for n in existing
                  if label(n, "mdSyncPath")[1] is not None}

    repo_html = render_repo(name, url, head_info(repo), len(files))
    if repo_note is None:
        repo_id = api.create_note(root_id, name, repo_html)
        api.add_label(repo_id, "mdSyncRepo", name)
        log(f"[{name}] created repo note")
    else:
        repo_id = repo_note["noteId"]
        api.set_content(repo_id, repo_html)

    def ensure_dir(rel_dir):
        """Return noteId of the folder note for rel_dir ('' = repo note)."""
        if rel_dir in ("", "."):
            return repo_id
        if rel_dir in dir_notes:
            return dir_notes[rel_dir]["noteId"]
        parent = ensure_dir(str(PurePosixPath(rel_dir).parent))
        note_id = api.create_note(parent, PurePosixPath(rel_dir).name + "/", "")
        api.add_label(note_id, "mdSyncRepo", name)
        api.add_label(note_id, "mdSyncDir", rel_dir)
        dir_notes[rel_dir] = {"noteId": note_id}
        return note_id

    for pos, rel in enumerate(sorted(files, key=sort_key)):
        text = files[rel]
        digest = content_hash(text + "\0" + url)
        title = PurePosixPath(rel).name
        note = file_notes.pop(rel, None)
        if note is None:
            parent = ensure_dir(str(PurePosixPath(rel).parent))
            note_id = api.create_note(parent, title, render_file(name, rel, text, url),
                                      position=(pos + 1) * 10)
            api.add_label(note_id, "mdSyncRepo", name)
            api.add_label(note_id, "mdSyncPath", rel)
            api.add_label(note_id, "mdSyncHash", digest)
            stats["created"] += 1
            log(f"[{name}] + {rel}")
            continue
        hash_attr, old_hash = label(note, "mdSyncHash")
        if old_hash == digest:
            stats["unchanged"] += 1
            continue
        api.set_content(note["noteId"], render_file(name, rel, text, url))
        if note.get("title") != title:
            api.set_title(note["noteId"], title)
        if hash_attr:
            api.set_label_value(hash_attr, digest)
        else:
            api.add_label(note["noteId"], "mdSyncHash", digest)
        stats["updated"] += 1
        log(f"[{name}] ~ {rel}")

    # Files that no longer exist: delete (Trilium keeps them recoverable).
    for rel, note in file_notes.items():
        api.delete_note(note["noteId"])
        stats["deleted"] += 1
        log(f"[{name}] - {rel}")
    needed_dirs = set()
    for rel in files:
        parent = PurePosixPath(rel).parent
        while str(parent) not in ("", "."):
            needed_dirs.add(str(parent))
            parent = parent.parent
    for rel_dir, note in sorted(dir_notes.items(), key=lambda kv: -len(kv[0])):
        if rel_dir not in needed_dirs and not note["noteId"].startswith("dry"):
            api.delete_note(note["noteId"])
            log(f"[{name}] - {rel_dir}/")

    log(f"[{name}] {len(files)} files: {stats['created']} new, {stats['updated']} "
        f"updated, {stats['unchanged']} unchanged, {stats['deleted']} deleted")
    return stats


def project_dirs(cfg):
    base = Path(cfg["PROJECTS_DIR"])
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))


def in_projects_dir(cfg, repo):
    try:
        rel = Path(repo).resolve().relative_to(cfg["PROJECTS_DIR"])
    except ValueError:
        return False
    return len(rel.parts) == 1


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="trilium-md-sync",
                                 description="Sync Markdown files of git repos into Trilium.")
    ap.add_argument("--dry-run", action="store_true",
                    help="read from Trilium but do not change anything")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="show the Trilium version (tests URL and token)")
    p_sync = sub.add_parser("sync", help="sync one repo (default: current directory)")
    p_sync.add_argument("repo", nargs="?", default=".")
    p_sync.add_argument("--force", action="store_true",
                        help="also sync repos outside PROJECTS_DIR")
    sub.add_parser("sync-all", help="sync every project in PROJECTS_DIR")
    args = ap.parse_args(argv)

    cfg = load_config()
    try:
        api = Etapi(cfg["TRILIUM_URL"], cfg["ETAPI_TOKEN"], dry_run=args.dry_run)
        if args.cmd == "info":
            info = api.app_info()
            log(json.dumps(info, indent=2))
            return 0
        if args.cmd == "sync":
            repo = Path(args.repo).resolve()
            top = git(repo, "rev-parse", "--show-toplevel", check=False).strip()
            repo = Path(top) if top else repo
            if not args.force and not in_projects_dir(cfg, repo):
                log(f"skip: {repo} is not directly inside {cfg['PROJECTS_DIR']}")
                return 0
            sync_repo(api, cfg, repo)
            return 0
        if args.cmd == "sync-all":
            root_id = ensure_root(api, cfg)
            failed = 0
            for repo in project_dirs(cfg):
                try:
                    sync_repo(api, cfg, repo, root_id)
                except (EtapiError, subprocess.SubprocessError, OSError) as e:
                    failed += 1
                    log(f"[{repo.name}] ERROR: {e}")
            return 1 if failed else 0
    except EtapiError as e:
        log(f"ERROR: {e}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
