"""A workspace folder that is a Git clone of its own (the core's too): ⬇ ▾ Pull / Push in 📂 Files, nothing in settings.json.
No network beyond 127.0.0.1: the upstream is a bare repository in a temp folder."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from conformance.helpers import Live
from aether import gitdir


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


class FolderCloneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aether-gitdir-"))
        self.bare = self.tmp / "up.git"
        _git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.bare))
        self.ws = self.tmp / "ws"
        (self.ws / "plain").mkdir(parents=True)
        self.proj = self._clone(self.ws / "proj")
        self.other = self._clone(self.tmp / "other")   # another machine: commits that come in
        self._commit(self.other, "aether/x.py", "X = 1\n", push=True)
        _git(self.proj, "pull", "-q", "origin", "main")
        _git(self.proj, "branch", "-u", "origin/main")
        self.live = Live(self.ws)
        self.core = self.live.srv.core

    def tearDown(self):
        self.live.close()
        shutil.rmtree(self.tmp, True)

    def _clone(self, d):
        _git(self.tmp, "clone", "-q", str(self.bare), str(d))
        _git(d, "config", "user.email", "t@example.com")
        _git(d, "config", "user.name", "Test")
        _git(d, "config", "pull.rebase", "true")   # a machine set to rebase: Pull merges all the same
        return d

    def _commit(self, d, name, text, push=False):
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", f"edit {name}")
        if push:
            _git(d, "push", "-q", "origin", "HEAD:main")

    def test_where_finds_the_clone_and_the_page_alone_pulls_and_pushes(self):
        for rel in ("proj", "proj/aether"):
            c = self.live.json(f"api/settings/where?path={rel}")[1]["clone"]
            self.assertEqual((c["root"], c["upstream"], c["push_to"], c["push_blocked"]), ("proj", "origin/main", "origin/main", ""))
        self.assertNotIn("clone", self.live.json("api/settings/where?path=plain")[1])
        for p in ("api/git/pull", "api/git/push"):
            self.assertEqual(self.live.json(p, {"path": "proj"})[0], 403)   # an agent's call: only the page in a browser
        with self.assertRaisesRegex(ValueError, "not in a Git clone"):
            self.core.git_pull({"path": "plain"})

    def test_pull_fast_forwards_merges_and_keeps_edits_and_a_conflict_changes_nothing(self):
        self._commit(self.other, "b.txt", "b\n", push=True)
        (self.proj / "notes.txt").write_text("mine\n")
        r = self.core.git_pull({"path": "proj"})
        self.assertEqual((r["pull"]["pulled"], r["pull"]["merged"], r["core"]["changed"]), (1, False, False))
        self.assertEqual((self.proj / "notes.txt").read_text(), "mine\n")
        self._commit(self.proj, "here.txt", "h\n")
        self._commit(self.other, "there.txt", "t\n", push=True)
        r = self.core.git_pull({"path": "proj/aether"})
        self.assertEqual((r["pull"]["pulled"], r["pull"]["merged"]), (1, True))
        self._commit(self.proj, "aether/x.py", "X = 2\n")
        self._commit(self.other, "aether/x.py", "X = 3\n", push=True)
        head = _git(self.proj, "rev-parse", "HEAD").stdout
        with self.assertRaisesRegex(ValueError, "same lines"):
            self.core.git_pull({"path": "proj"})
        self.assertEqual(_git(self.proj, "rev-parse", "HEAD").stdout, head)
        self.assertFalse((self.proj / ".git" / "MERGE_HEAD").exists())

    def test_push_commits_refuses_secrets_waits_for_a_pull_and_a_pushurl_turned_off(self):
        (self.proj / "a.txt").write_text("a\n")
        with self.assertRaisesRegex(ValueError, "commit message"):
            self.core.git_push({"path": "proj"})
        (self.proj / ".env").write_text("KEY=1\n")
        with self.assertRaisesRegex(ValueError, "secret"):
            self.core.git_push({"path": "proj", "message": "add a"})
        (self.proj / ".env").unlink()
        self.assertEqual(self.core.git_push({"path": "proj", "message": "add a"})["push"], {"committed": 1, "pushed": 1})
        self.assertEqual(_git(self.bare, "log", "-1", "--format=%s", "main").stdout.strip(), "add a")
        self._commit(self.other, "c.txt", "c\n")
        _git(self.other, "pull", "-q", "--no-rebase", "origin", "main")
        _git(self.other, "push", "-q", "origin", "HEAD:main")
        self._commit(self.proj, "d.txt", "d\n")
        _git(self.proj, "fetch", "-q")
        with self.assertRaisesRegex(ValueError, "Pull first"):
            self.core.git_push({"path": "proj"})
        _git(self.proj, "config", "remote.origin.pushurl", "DISABLED-public-use-explicit-url")
        self.assertIn("turned off", gitdir.info(self.proj)["push_blocked"])
        with self.assertRaisesRegex(ValueError, "turned off"):
            self.core.git_push({"path": "proj"})
        settings_file = Path(os.environ["AETHER_SETTINGS"])
        self.assertNotIn("proj", settings_file.read_text() if settings_file.exists() else "")   # nothing goes into settings.json

    def test_the_running_cores_code_coming_in_asks_for_a_restart(self):
        self.core.core_repo = self.proj   # as when the workspace holds the core's own clone
        self.core.code_changed()
        self._commit(self.other, "README.md", "r\n", push=True)
        self.assertFalse(self.core.git_pull({"path": "proj"})["core"]["changed"])
        self._commit(self.other, "aether/y.py", "Y = 1\n", push=True)
        r = self.core.git_pull({"path": "proj"})
        self.assertTrue(r["core"]["changed"])
        self.assertEqual(self.core._code_seen, (False, 0.0))   # read again at once: Settings › Core › Restart


if __name__ == "__main__":
    unittest.main()
