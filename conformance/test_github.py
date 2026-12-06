"""GitHub Device Flow OAuth for private extension repositories: mock GitHub on 127.0.0.1, no external network."""

import base64
import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from aether import github, settings
from conformance.helpers import Live


def start_mock_github():
    state = {
        "polls": 0,
        "refreshes": 0,
        "scopes": [],
        "token": "ghu_initial_secret_token",
        "refresh": "ghr_initial_refresh_token",
        "expires_in": 3600,
        "login": "alice",
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, body, code=200):
            b = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n).decode()
            if self.path == "/user/repos" or self.path.startswith("/orgs/"):
                if self.headers.get("Authorization") != f"Bearer {state['token']}":
                    return self._json({"message": "Bad credentials"}, 401)
                if self.path.startswith("/orgs/"):
                    return self._json({"message": "Resource not accessible by integration"}, 403)
                body = json.loads(raw or "{}")
                state.setdefault("created", []).append(body)
                bare = Path(state["bare_dir"]) / f"{body['name']}.git"
                if bare.exists():
                    return self._json({"message": "Repository creation failed.", "errors": [{"resource": "Repository", "field": "name", "message": "name already exists on this account"}]}, 422)
                subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
                return self._json({"full_name": f"{state['login']}/{body['name']}", "clone_url": str(bare), "html_url": f"https://github.com/{state['login']}/{body['name']}",
                                   "default_branch": "main", "private": body.get("private")}, 201)
            q = {k: v[0] for k, v in parse_qs(raw).items()}
            if self.path == "/login/device/code":
                state["scopes"].append(q.get("scope", ""))
                return self._json({
                    "device_code": "dc_secret_123",
                    "user_code": "ABCD-1234",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": 900,
                    "interval": 2,
                })
            if self.path == "/login/oauth/access_token":
                if q.get("grant_type") == "refresh_token":
                    state["refreshes"] += 1
                    state["token"] = f"ghu_refreshed_{state['refreshes']}"
                    state["refresh"] = f"ghr_rotated_{state['refreshes']}"
                    return self._json({
                        "access_token": state["token"],
                        "refresh_token": state["refresh"],
                        "expires_in": 28800,
                        "refresh_token_expires_in": 15897600,
                    })
                state["polls"] += 1
                if state["polls"] == 1:
                    return self._json({"error": "authorization_pending"})
                if state["polls"] == 2:
                    return self._json({"error": "slow_down", "interval": 3})
                return self._json({
                    "access_token": state["token"],
                    "refresh_token": state["refresh"],
                    "expires_in": state["expires_in"],
                    "refresh_token_expires_in": 15897600,
                    "scope": "",
                })
            self._json({"error": "not found"}, 404)

        def do_GET(self):
            if self.headers.get("Authorization") != f"Bearer {state['token']}":
                return self._json({"message": "Bad credentials"}, 401)
            if self.path == "/user":
                return self._json({"login": state["login"], "name": "Alice"})
            if self.path.startswith("/user/repos"):
                return self._json([
                    {"full_name": "org/ext-private", "clone_url": "https://github.com/org/ext-private.git", "default_branch": "main", "private": True},
                    {"full_name": "org/app-private", "clone_url": "https://github.com/org/app-private.git", "default_branch": "main", "private": True},
                ])
            self._json({"message": "not found"}, 404)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", state


class GitHubOAuth(unittest.TestCase):
    def setUp(self):
        self.was_settings = os.environ["AETHER_SETTINGS"]
        self.was_web = os.environ.get("AETHER_GITHUB_URL")
        self.was_api = os.environ.get("AETHER_GITHUB_API_URL")
        self.file = Path(tempfile.mkdtemp()) / "settings.json"
        self.file.write_text("{}")
        os.environ["AETHER_SETTINGS"] = str(self.file)
        self.mock, self.base, self.state = start_mock_github()
        os.environ["AETHER_GITHUB_URL"] = self.base
        os.environ["AETHER_GITHUB_API_URL"] = self.base

    def tearDown(self):
        self.mock.shutdown()
        self.mock.server_close()
        os.environ["AETHER_SETTINGS"] = self.was_settings
        for k, v in (("AETHER_GITHUB_URL", self.was_web), ("AETHER_GITHUB_API_URL", self.was_api)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_device_flow_refresh_and_secret_isolation(self):
        live = Live(Path(tempfile.mkdtemp()))
        try:
            core = live.srv.core
            for ep in ("api/github/start", "api/github/poll", "api/github/cancel", "api/github/logout"):
                self.assertEqual(live.json(ep, {})[0], 403)   # browser-only guard
            builtin = core.github_start({})   # no Client ID of your own: the AetherRSI GitHub App
            self.assertEqual(builtin["client_id"], github.BUILTIN_CLIENT_ID)
            core.github_cancel({"flow": builtin["flow"]})
            with self.assertRaisesRegex(ValueError, "built-in Client ID is for github.com"):
                core.github_start({"host": "ghe.example.com"})
            was, github.DEFAULT_CLIENT_ID = github.DEFAULT_CLIENT_ID, ""
            try:
                with self.assertRaisesRegex(ValueError, "Client ID"):
                    core.github_start({})
            finally:
                github.DEFAULT_CLIENT_ID = was
            # OAuth App Client ID auto-requests repo + read:user even if scope is omitted or ""
            oauth_flow = core.github_start({"client_id": "Ov23liTestOAuth123", "scope": ""})
            core.github_cancel({"flow": oauth_flow["flow"]})
            started = core.github_start({"client_id": "Iv1.testclient123"})
            self.assertEqual(self.state["scopes"], ["", "repo read:user", ""])   # a GitHub App asks for no scope
            self.assertEqual(started["user_code"], "ABCD-1234")
            self.assertNotIn("device_code", started)   # stays in memory on the core only
            self.assertEqual(core.github_poll({"flow": started["flow"]})["status"], "pending")
            sd = core.github_poll({"flow": started["flow"]})
            self.assertEqual((sd["status"], sd["interval"]), ("slow_down", 7))
            ok = core.github_poll({"flow": started["flow"]})
            self.assertEqual(ok["status"], "ok")
            self.assertEqual(ok["account"]["login"], "alice")
            self.assertEqual(ok["account"]["kind"], "app")   # ghu_ token
            # OAuth Apps may issue expiring tokens with a refresh_token too: the kind comes from the token, not the expiry
            self.assertEqual(github.token_kind({"access_token": "gho_x", "refresh_token": "ghr_y", "expires_at": 1}), "oauth")
            self.assertEqual(github.token_kind({"client_id": "Iv23liX"}), "app")
            # Tokens must never appear in API responses or Vertex key listings
            dumped = json.dumps([ok, core.github_state(), core.settings_form(), live.json("api/github")[1], live.json("api/settings")[1]])
            self.assertNotIn("ghu_", dumped)
            self.assertNotIn("ghr_", dumped)
            self.assertEqual(core.vertex_form()["keys"], [])
            # Stored with owner-only permissions
            cred = core.keys_dir() / "alice.gh"
            self.assertEqual(stat.S_IMODE(cred.stat().st_mode), 0o600)
            # Client ID saved to settings.json for future sign-ins
            self.assertEqual(json.loads(self.file.read_text())["github"]["client_id"], "Iv1.testclient123")
            # Repo listing works
            repos = live.json("api/github/repos?account=alice")
            self.assertEqual(repos[0], 200)
            self.assertEqual([r["full_name"] for r in repos[1]["repos"]], ["org/ext-private", "org/app-private"])
            # Settings accepts github account reference and git_env injects Basic auth (keep URL on 127.0.0.1: no external network)
            repo_url = f"{self.base}/org/ext-private.git"
            core.set_settings({"extensions": [{"repo": repo_url, "github": "alice"}]})
            for _ in range(50):
                if core.settings_form()["extensions"][0]["state"] != "syncing":
                    break
                time.sleep(0.05)
            spec = settings.repo_spec({"repo": repo_url, "github": "alice"})
            genv = settings.git_env(spec, {}, data_dir=core.data)
            expected_basic = base64.b64encode(b"x-access-token:ghu_initial_secret_token").decode()
            self.assertEqual(genv["GIT_CONFIG_VALUE_0"], f"Authorization: Basic {expected_basic}")
            # Expired token automatically refreshes and rotates refresh_token
            rec = json.loads(cred.read_text())
            rec["expires_at"] = time.time() - 10
            cred.write_text(json.dumps(rec))
            genv2 = settings.git_env(spec, {}, data_dir=core.data)
            self.assertEqual(self.state["refreshes"], 1)
            expected_new = base64.b64encode(b"x-access-token:ghu_refreshed_1").decode()
            self.assertEqual(genv2["GIT_CONFIG_VALUE_0"], f"Authorization: Basic {expected_new}")
            self.assertEqual(json.loads(cred.read_text())["refresh_token"], "ghr_rotated_1")
            # Sign out removes credentials and subsequent settings check rejects it
            core.github_logout({"account": "alice"})
            self.assertFalse(cred.exists())
            with self.assertRaisesRegex(ValueError, "not signed in"):
                core.set_settings({"extensions": [{"repo": repo_url, "github": "alice"}]})
        finally:
            live.close()


class BothKinds(unittest.TestCase):
    """One person signed in with the GitHub App and with an OAuth App: both sign-ins are kept, neither replaces the other."""

    def test_slots(self):
        kd = Path(tempfile.mkdtemp())
        app = {"login": "Bob", "access_token": "ghu_a", "client_id": "Iv23liX"}
        oauth = {"login": "Bob", "access_token": "gho_b", "client_id": "Ov23liY", "scope": "repo,read:user"}
        self.assertEqual(github.account_slot(kd, app), "bob")   # the first one: the name alone, as before
        github.save_account(kd, {**app, "id": github.account_slot(kd, app)})
        self.assertEqual(github.account_slot(kd, app), "bob")   # signing in again with the same kind: the same place
        slot = github.account_slot(kd, oauth)
        self.assertEqual(slot, "bob--oauth")
        github.save_account(kd, {**oauth, "id": slot})
        self.assertEqual(github.account_slot(kd, {**oauth, "access_token": "gho_c"}), "bob--oauth")
        self.assertEqual({a["id"]: a["kind"] for a in github.list_accounts(kd)}, {"bob": "app", "bob--oauth": "oauth"})
        self.assertEqual(github.load_account(kd, "bob")["access_token"], "ghu_a")   # the App's token untouched
        legacy = Path(tempfile.mkdtemp())   # an OAuth sign-in kept under the name alone (before): a GitHub App's goes beside it
        github.save_account(legacy, {**oauth, "id": "bob"})
        self.assertEqual(github.account_slot(legacy, app), "bob--app")
        spec = {"url": "https://github.com/bob/x", "github": "bob--oauth"}
        self.assertIn("@bob (bob--oauth)", settings.refused_hint(spec, "returned error: 403"))
        said = settings.refused_hint(spec, "returned error: 403", "oauth")   # an OAuth App refused: the organization's restriction, not the GitHub App
        self.assertIn("restricts OAuth Apps", said)
        self.assertNotIn("installations", said)
        self.assertIn("installations", settings.refused_hint(spec, "returned error: 403", "app"))


class NewRepository(unittest.TestCase):
    """⚙ › New repo: GitHub makes the repository, it is listed writable, a workspace folder goes in and is pushed; secrets stop the push."""

    def setUp(self):
        self.was = {k: os.environ.get(k) for k in ("AETHER_SETTINGS", "AETHER_GITHUB_URL", "AETHER_GITHUB_API_URL",
                                                   "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
        os.environ.update({k: "t@t" if k.endswith("EMAIL") else "t" for k in self.was if k.startswith("GIT_")})
        self.file = Path(tempfile.mkdtemp()) / "settings.json"
        self.file.write_text("{}")
        os.environ["AETHER_SETTINGS"] = str(self.file)
        self.mock, self.base, self.state = start_mock_github()
        self.state["bare_dir"] = tempfile.mkdtemp()
        os.environ["AETHER_GITHUB_URL"] = os.environ["AETHER_GITHUB_API_URL"] = self.base

    def tearDown(self):
        self.mock.shutdown()
        self.mock.server_close()
        for k, v in self.was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_create_push_move_and_refusals(self):
        ws = Path(tempfile.mkdtemp())
        app = ws / "work" / "my-app"
        app.mkdir(parents=True)
        (app / "index.html").write_text("<h1>hi</h1>")
        (app / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": "my-app", "label": "My app", "entry": "index.html"}))
        live = Live(ws)
        try:
            core = live.srv.core
            self.assertEqual(live.json("api/settings/create", {"account": "alice", "name": "x"})[0], 403)   # only the page in a browser
            with self.assertRaisesRegex(ValueError, "sign in to GitHub first"):
                core.create_repo({"account": "alice", "name": "my-app"})
            github.save_account(core.keys_dir(), {"login": "alice", "access_token": self.state["token"], "client_id": "Iv1.test"})
            with self.assertRaisesRegex(ValueError, "name"):
                core.create_repo({"account": "alice", "name": "bad name"})
            with self.assertRaisesRegex(ValueError, "outside"):
                core.create_repo({"account": "alice", "name": "my-app", "source": "../elsewhere"})
            with self.assertRaisesRegex(ValueError, "Administration"):   # a GitHub App sign-in without the permission: what to change, said
                core.create_repo({"account": "alice", "name": "my-app", "owner": "some-org"})
            r = core.create_repo({"account": "alice", "name": "my-app", "source": "work/my-app", "move": True})
            self.assertEqual((r["created"], r["committed"], r["pushed"], r["moved"]), ("alice/my-app", 2, 1, True))
            self.assertEqual(self.state["created"][-1]["private"], True)   # private unless asked otherwise
            self.assertFalse(app.exists())
            bare = Path(self.state["bare_dir"]) / "my-app.git"
            files_in = subprocess.run(["git", "-C", str(bare), "ls-tree", "--name-only", "main"], capture_output=True, text=True).stdout.split()
            self.assertEqual(sorted(files_in), ["aether.json", "index.html"])
            entry = json.loads(self.file.read_text())["extensions"][-1]
            self.assertEqual(entry, {"repo": str(bare), "github": "alice", "writable": True})
            clone = ws / "extensions" / settings.repo_spec(entry)["name"]
            self.assertTrue((clone / "index.html").is_file())
            row = next(x for x in r["extensions"] if x.get("repo") == str(bare))
            self.assertEqual((row["state"], row["writable"]), ("ok", True))
            with self.assertRaisesRegex(ValueError, "already exists"):
                core.create_repo({"account": "alice", "name": "my-app"})
            # a secret in the folder: created and copied, but nothing pushed, and nothing left staged
            leak = ws / "work" / "leaky"
            leak.mkdir()
            (leak / "a.txt").write_text("a")
            (leak / ".env").write_text("TOKEN=x")
            with self.assertRaisesRegex(ValueError, r"created alice/leaky.*not pushed.*\.env"):
                core.create_repo({"account": "alice", "name": "leaky", "source": "work/leaky", "move": True})
            self.assertTrue(leak.exists())   # not moved: nothing was pushed
            self.assertEqual(subprocess.run(["git", "-C", str(Path(self.state["bare_dir"]) / "leaky.git"), "rev-parse", "--verify", "-q", "main"],
                                            capture_output=True).returncode, 1)
            # an empty repository (no folder): listed and cloned, the person fills it and Pushes later
            r = core.create_repo({"account": "alice", "name": "empty-one", "private": False})
            self.assertEqual((r["pushed"], self.state["created"][-1]["private"]), (0, False))
            self.assertNotIn("ghu_", json.dumps(r))
        finally:
            live.close()


    def test_where_and_link_an_existing_repository(self):
        ws = Path(tempfile.mkdtemp())
        run = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout
        bare = Path(self.state["bare_dir"]) / "shared.git"
        run("init", "-q", "--bare", "-b", "main", str(bare))
        app = ws / "work" / "plain-app"   # not a clone: linking clones the repository and pushes the folder into it
        app.mkdir(parents=True)
        (app / "index.html").write_text("<h1>plain</h1>")
        clone = ws / "work" / "cloned-app"   # a clone of its own already: linked where it is
        run("clone", "-q", str(bare), str(clone))
        (clone / "a.txt").write_text("a")
        run("add", ".", cwd=clone)
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one", cwd=clone)
        run("push", "-q", "origin", "HEAD:main", cwd=clone)
        live = Live(ws)
        try:
            core = live.srv.core
            github.save_account(core.keys_dir(), {"login": "alice", "access_token": self.state["token"], "client_id": "Ov23liT"})
            w = live.json("api/settings/where?path=work/cloned-app")[1]
            self.assertEqual((w["name"], w["origin"]), ("", str(bare)))   # not listed: its remote is what to link
            (clone / "sub").mkdir()
            self.assertEqual(core.repo_where("work/cloned-app/sub")["inside"], "work/cloned-app")
            self.assertEqual(core.repo_where("work/plain-app")["origin"], "")
            r = core.create_repo({"account": "alice", "url": str(bare), "source": "work/cloned-app"})   # url: link, not create
            self.assertTrue(r["in_place"])
            self.assertNotIn("created", self.state)   # GitHub was not asked to make anything
            entry = json.loads(self.file.read_text())["extensions"][-1]
            self.assertEqual(entry, {"repo": str(bare), "github": "alice", "writable": True, "folder": "work/cloned-app"})
            w = core.repo_where("work/cloned-app/sub")
            self.assertEqual((w["name"], w["repo"]), (settings.repo_spec(entry)["name"], str(bare)))
            (clone / "b.txt").write_text("b")   # Push from the app's ▾: the folder itself goes to its repository
            self.assertEqual(core.push_repo({"name": w["name"], "message": "b"})["pushed"], 1)
            self.assertIn("b.txt", run("-C", str(bare), "ls-tree", "--name-only", "main"))
            other = Path(tempfile.mkdtemp()) / "o"   # Pull: what someone else pushed comes into the folder
            run("clone", "-q", str(bare), str(other))
            (other / "c.txt").write_text("c")
            run("add", ".", cwd=other)
            run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c", cwd=other)
            run("push", "-q", "origin", "HEAD:main", cwd=other)
            core.sync_repos(wait=True, only=w["name"])
            self.assertTrue((clone / "c.txt").is_file())
            bare2 = Path(self.state["bare_dir"]) / "second.git"
            run("init", "-q", "--bare", "-b", "main", str(bare2))
            r = core.link_repo({"account": "alice", "url": str(bare2), "source": "work/plain-app", "move": True})
            self.assertEqual((r["in_place"], r["pushed"], r["moved"]), (False, 1, True))
            self.assertIn("index.html", run("-C", str(bare2), "ls-tree", "--name-only", "main"))
            self.assertFalse(app.exists())
            with self.assertRaisesRegex(ValueError, "folder"):
                core.set_settings({"extensions": [{"repo": str(bare2), "writable": True, "folder": "../outside"}]})
            with self.assertRaisesRegex(ValueError, "twice"):
                core.set_settings({"extensions": [str(bare2), str(bare2)]})
        finally:
            live.close()


    def test_an_app_with_a_git_of_its_own_goes_into_a_listed_empty_repository_and_stays_linked(self):
        """The ⬇ ▾ Push of an app folder that is a clone of its own (no remote): the empty listed repository is offered first, the folder is
        copied into its sub folder (not .git, not past data) and pushed; Push copies again, Pull brings back what changed, and refuses over changes not pushed."""
        ws = Path(tempfile.mkdtemp())
        run = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout
        bare = Path(self.state["bare_dir"]) / "ai4s.git"
        run("init", "-q", "--bare", "-b", "main", str(bare))
        app = ws / "projects" / "lab" / "lab-app"
        (app / "runs" / "r1").mkdir(parents=True)
        (app / "runs" / "r1" / "big.bin").write_text("past data")
        (app / "__pycache__").mkdir()
        (app / "__pycache__" / "x.pyc").write_text("cache")
        (app / "index.html").write_text("<h1>v1</h1>")
        (app / "loop.py").write_text("print(1)")
        (app / "tmp.log").write_text("ignored")
        (app / ".gitignore").write_text("*.log\n")
        (app / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": "lab-app", "label": "Lab", "entry": "index.html", "history": ["runs"]}))
        run("init", "-q", "-b", "main", cwd=app)   # a Git of its own, no remote
        live = Live(ws)
        try:
            core = live.srv.core
            github.save_account(core.keys_dir(), {"login": "alice", "access_token": self.state["token"], "client_id": "Ov23liT"})
            core.set_settings({"extensions": [{"repo": str(bare), "github": "alice"}]})   # read-only, in the list, empty
            core.sync_repos(wait=True)
            name = settings.repo_spec(str(bare))["name"]
            w = core.repo_where("projects/lab/lab-app")
            self.assertEqual((w["name"], w["origin"]), ("", ""))
            self.assertEqual([(c["name"], c["empty"]) for c in w["candidates"]], [(name, True)])   # the empty one: where the folder most likely goes
            with self.assertRaisesRegex(ValueError, "cannot be moved"):
                core.link_repo({"account": "alice", "url": str(bare), "source": "projects/lab/lab-app", "sub": "lab-app", "move": True})
            with self.assertRaisesRegex(ValueError, "without"):
                core.link_repo({"account": "alice", "url": str(bare), "source": "projects/lab/lab-app", "sub": "../x"})
            r = core.link_repo({"account": "alice", "url": str(bare) + "/", "source": "projects/lab/lab-app", "sub": "lab-app"})   # the listed one, by its URL
            self.assertEqual((r["in_place"], r["pushed"], r["moved"]), (False, 1, False))
            tree = sorted(run("-C", str(bare), "ls-tree", "-r", "--name-only", "main").split())
            self.assertEqual(tree, ["lab-app/.gitignore", "lab-app/aether.json", "lab-app/index.html", "lab-app/loop.py"])   # no .git, runs, cache, ignored log
            ext = json.loads(self.file.read_text())["extensions"]
            self.assertEqual(len(ext), 1)   # the same entry, not a second one
            self.assertEqual(ext[0]["mirror"], [{"from": "projects/lab/lab-app", "to": "lab-app"}])
            self.assertTrue(app.is_dir() and (app / ".git").is_dir())   # the folder stays, its own Git too
            w = core.repo_where("projects/lab/lab-app")
            self.assertEqual((w["name"], w["mirror"]["to"]), (name, "lab-app"))
            # Push again: what changed (and what was deleted) goes
            (app / "index.html").write_text("<h1>v2</h1>")
            (app / "loop.py").unlink()
            r = core.mirror_repo({"path": "projects/lab/lab-app", "op": "push", "message": "v2"})
            self.assertEqual(r["pushed"], 1)
            self.assertEqual(run("-C", str(bare), "show", "main:lab-app/index.html"), "<h1>v2</h1>")
            self.assertNotIn("lab-app/loop.py", run("-C", str(bare), "ls-tree", "-r", "--name-only", "main"))
            self.assertEqual(core.mirror_repo({"path": "projects/lab/lab-app", "op": "push"})["pushed"], 0)   # nothing new
            # someone else changes it in the repository: Pull brings exactly that back
            other = Path(tempfile.mkdtemp()) / "o"
            run("clone", "-q", str(bare), str(other))
            (other / "lab-app" / "index.html").write_text("<h1>v3</h1>")
            (other / "lab-app" / "new.py").write_text("x")
            (other / "README.md").write_text("top")   # outside its folder: not the app's
            run("add", ".", cwd=other)
            run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v3", cwd=other)
            run("push", "-q", "origin", "HEAD:main", cwd=other)
            (app / "notes.txt").write_text("mine, not pushed")
            with self.assertRaisesRegex(ValueError, "not pushed yet"):
                core.mirror_repo({"path": "projects/lab/lab-app", "op": "pull"})
            self.assertEqual((app / "index.html").read_text(), "<h1>v2</h1>")   # nothing came over it
            (app / "notes.txt").unlink()
            r = core.mirror_repo({"path": "projects/lab/lab-app", "op": "pull"})
            self.assertEqual(r["files"], 2)
            self.assertEqual((app / "index.html").read_text(), "<h1>v3</h1>")
            self.assertTrue((app / "new.py").is_file())
            self.assertFalse((app / "README.md").exists())
            self.assertTrue((app / "runs" / "r1" / "big.bin").is_file())   # past data untouched
        finally:
            live.close()


if __name__ == "__main__":
    unittest.main()
