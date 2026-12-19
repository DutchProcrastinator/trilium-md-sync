#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end test of trilium_md_sync against an in-memory fake ETAPI server.

Run: python3 -m unittest discover -s tests
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import trilium_md_sync as tms  # noqa: E402


class FakeTrilium:
    def __init__(self):
        self.notes = {"root": {"noteId": "root", "title": "root", "content": "",
                               "parents": [], "attrs": []}}
        self.n = 0
        self.calls = []

    def new_id(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    def view(self, nid):
        note = self.notes[nid]
        return {"noteId": nid, "title": note["title"], "type": "text",
                "parentNoteIds": note["parents"],
                "attributes": [dict(a, noteId=nid) for a in note["attrs"]]}

    def search(self, query):
        m = re.fullmatch(r'#(\w+)(?:="((?:[^"\\]|\\.)*)")?', query)
        assert m, f"unsupported search {query!r}"
        name, value = m.group(1), m.group(2)
        out = []
        for nid, note in self.notes.items():
            for a in note["attrs"]:
                if a["name"] == name and (value is None or a["value"] == value):
                    out.append(self.view(nid))
                    break
        return out

    def delete(self, nid):
        for child in [k for k, v in self.notes.items() if nid in v["parents"]]:
            self.delete(child)
        self.notes.pop(nid, None)


def make_handler(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, obj=None):
            body = b"" if obj is None else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            ctype = self.headers.get("Content-Type", "")
            return json.loads(raw) if "json" in ctype else raw.decode()

        def handle_any(self, method):
            if self.headers.get("Authorization") != "tok":
                return self.reply(401, {"code": "NOT_AUTHENTICATED"})
            url = urllib.parse.urlparse(self.path)
            path = url.path.removeprefix("/etapi")
            fake.calls.append((method, path))
            data = self.body() if method in ("POST", "PUT", "PATCH") else None
            if method == "GET" and path == "/app-info":
                return self.reply(200, {"appVersion": "fake"})
            if method == "GET" and path == "/notes":
                qs = urllib.parse.parse_qs(url.query)
                return self.reply(200, {"results": fake.search(qs["search"][0])})
            if method == "POST" and path == "/create-note":
                nid = fake.new_id("n")
                fake.notes[nid] = {"noteId": nid, "title": data["title"],
                                   "content": data["content"],
                                   "parents": [data["parentNoteId"]], "attrs": []}
                return self.reply(201, {"note": fake.view(nid), "branch": {}})
            if method == "POST" and path == "/attributes":
                aid = fake.new_id("a")
                fake.notes[data["noteId"]]["attrs"].append(
                    {"attributeId": aid, "type": data["type"], "name": data["name"],
                     "value": data.get("value", "")})
                return self.reply(201, {"attributeId": aid})
            m = re.fullmatch(r"/attributes/(\w+)", path)
            if method == "PATCH" and m:
                for note in fake.notes.values():
                    for a in note["attrs"]:
                        if a["attributeId"] == m.group(1):
                            a["value"] = data["value"]
                return self.reply(200, {})
            m = re.fullmatch(r"/notes/(\w+)/content", path)
            if method == "PUT" and m:
                fake.notes[m.group(1)]["content"] = data
                return self.reply(204)
            m = re.fullmatch(r"/notes/(\w+)", path)
            if method == "PATCH" and m:
                fake.notes[m.group(1)]["title"] = data["title"]
                return self.reply(200, fake.view(m.group(1)))
            if method == "DELETE" and m:
                fake.delete(m.group(1))
                return self.reply(204)
            return self.reply(404, {"path": path})

        def do_GET(self):
            self.handle_any("GET")

        def do_POST(self):
            self.handle_any("POST")

        def do_PUT(self):
            self.handle_any("PUT")

        def do_PATCH(self):
            self.handle_any("PATCH")

        def do_DELETE(self):
            self.handle_any("DELETE")
    return H


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTrilium()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.fake))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.projects = Path(self.tmp.name)
        self.repo = self.projects / "demo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        self.cfg = dict(tms.DEFAULTS, ETAPI_TOKEN="tok",
                        TRILIUM_URL=f"http://127.0.0.1:{self.server.server_port}",
                        PROJECTS_DIR=str(self.projects))
        self.api = tms.Etapi(self.cfg["TRILIUM_URL"], "tok")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "x", "--allow-empty")

    def by_path(self):
        out = {}
        for nid, note in self.fake.notes.items():
            for a in note["attrs"]:
                if a["name"] == "mdSyncPath":
                    out[a["value"]] = note
        return out

    def test_full_cycle(self):
        self.write("README.md", "# Demo\n\nHallo **wereld**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
        self.write("docs/guide/setup.md", "```python\nprint(1)\n```\n")
        self.write("node_modules/x/README.md", "skip me")
        self.write("TASKS.md", "- one\n")
        self.write("notes.txt", "not markdown")
        self.commit()
        self.write("UNCOMMITTED.md", "not in HEAD")

        s = tms.sync_repo(self.api, self.cfg, self.repo)
        self.assertEqual(s["created"], 3)
        files = self.by_path()
        self.assertEqual(set(files), {"README.md", "TASKS.md", "docs/guide/setup.md"})
        self.assertIn("<strong>wereld</strong>", files["README.md"]["content"])
        self.assertIn("<table>", files["README.md"]["content"])
        self.assertIn('class="language-python"', files["docs/guide/setup.md"]["content"])
        # nested folder notes: setup.md -> guide/ -> docs/ -> repo -> root note
        guide = self.fake.notes[files["docs/guide/setup.md"]["parents"][0]]
        docs = self.fake.notes[guide["parents"][0]]
        repo = self.fake.notes[docs["parents"][0]]
        root = self.fake.notes[repo["parents"][0]]
        self.assertEqual((guide["title"], docs["title"], repo["title"], root["title"]),
                         ("guide/", "docs/", "demo", "Projecten"))
        self.assertEqual(root["parents"], ["root"])

        # second run: nothing changes, no writes to file notes
        self.fake.calls.clear()
        s = tms.sync_repo(self.api, self.cfg, self.repo)
        self.assertEqual((s["created"], s["updated"], s["deleted"], s["unchanged"]),
                         (0, 0, 0, 3))
        self.assertFalse([c for c in self.fake.calls if c[0] == "POST"])

        # modify, delete and move
        before = len(self.fake.notes)
        self.write("README.md", "# Demo v2\n")
        (self.repo / "docs/guide/setup.md").unlink()
        self.write("other.md", "new")
        (self.repo / "UNCOMMITTED.md").unlink()
        self.commit()
        s = tms.sync_repo(self.api, self.cfg, self.repo)
        self.assertEqual((s["created"], s["updated"], s["deleted"]), (1, 1, 1))
        files = self.by_path()
        self.assertEqual(set(files), {"README.md", "TASKS.md", "other.md"})
        self.assertIn("Demo v2", files["README.md"]["content"])
        self.assertFalse([n for n in self.fake.notes.values()
                          if n["title"] in ("guide/", "docs/")])
        self.assertEqual(len(self.fake.notes), before - 3 + 1)

        # only one root and one repo note, even after sync-all style reruns
        self.assertEqual(len(self.fake.search("#mdSyncRoot")), 1)
        tms.sync_repo(self.api, self.cfg, self.repo)
        self.assertEqual(len([n for n in self.fake.notes.values() if n["title"] == "demo"]), 1)

    def test_dry_run_changes_nothing(self):
        self.write("README.md", "x")
        self.commit()
        api = tms.Etapi(self.cfg["TRILIUM_URL"], "tok", dry_run=True)
        tms.sync_repo(api, self.cfg, self.repo)
        self.assertEqual(list(self.fake.notes), ["root"])

    def test_non_git_folder(self):
        plain = self.projects / "plain"
        plain.mkdir()
        (plain / "README.md").write_text("# plain")
        (plain / "venv").mkdir()
        (plain / "venv" / "x.md").write_text("skip")
        self.assertEqual(set(tms.collect_md(plain)), {"README.md"})

    def test_cli_skips_outside_projects_dir(self):
        self.assertTrue(tms.in_projects_dir(self.cfg, self.repo))
        self.assertFalse(tms.in_projects_dir(self.cfg, self.projects))
        self.assertFalse(tms.in_projects_dir(self.cfg, "/tmp"))

    def test_unreachable_server_is_clean_error(self):
        api = tms.Etapi("http://127.0.0.1:9", "tok")
        with self.assertRaises(tms.EtapiError):
            api.app_info()


if __name__ == "__main__":
    unittest.main()
