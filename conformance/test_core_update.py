"""Conformance tests for core self-update (PyPI and `pip install git+<repo>` via direct_url.json).
No network beyond 127.0.0.1."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from conformance.helpers import Live, REPO, free_port  # noqa: F401
from aether import settings, update


def _mock_pypi(version_box: dict):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"info": {"version": version_box["v"]}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = HTTPServer(("127.0.0.1", free_port()), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class VersionTests(unittest.TestCase):
    def test_pep440_ordering(self):
        self.assertTrue(update.is_newer("0.2.0", "0.1.0"))
        self.assertTrue(update.is_newer("0.2.0", "0.2.0.dev0"))
        self.assertTrue(update.is_newer("0.2.0a1", "0.2.0.dev0"))
        self.assertTrue(update.is_newer("0.2.0", "0.2.0rc1"))
        self.assertTrue(update.is_newer("0.2.0.post1", "0.2.0"))
        self.assertFalse(update.is_newer("0.1.0", "0.2.0"))
        self.assertFalse(update.is_newer("0.2.0.dev0", "0.2.0"))
        self.assertFalse(update.is_newer("0.2.0", "0.2.0"))


class DetectTests(unittest.TestCase):
    def test_install_kinds(self):
        src = update.detect_install(is_source=True)
        self.assertEqual(src["kind"], "source")
        self.assertFalse(src["updatable"])
        self.assertFalse(src["can_check"])

        ed = update.detect_install(is_source=False, direct_url={"url": "file:///tmp/repo", "dir_info": {"editable": True}})
        self.assertEqual(ed["kind"], "editable")
        self.assertFalse(ed["updatable"])

        loc = update.detect_install(is_source=False, direct_url={"url": "file:///tmp/repo", "dir_info": {}})
        self.assertEqual(loc["kind"], "local")
        self.assertFalse(loc["updatable"])

        git = update.detect_install(
            is_source=False,
            direct_url={
                "url": "https://github.com/AetherRSI/aether-rsi.git",
                "vcs_info": {"vcs": "git", "commit_id": "a" * 40, "requested_revision": "main"},
            },
        )
        self.assertEqual(git["kind"], "git")
        self.assertTrue(git["can_check"])
        self.assertEqual(git["spec"], "git+https://github.com/AetherRSI/aether-rsi.git@main")
        self.assertEqual(
            update.upgrade_command(git, python="/py"),
            ["/py", "-m", "pip", "install", "--upgrade", "--force-reinstall", "git+https://github.com/AetherRSI/aether-rsi.git@main"],
        )

        pinned = update.detect_install(
            is_source=False,
            direct_url={
                "url": "https://github.com/AetherRSI/aether-rsi.git",
                "vcs_info": {"vcs": "git", "commit_id": "a" * 40, "requested_revision": "a" * 40},
            },
        )
        self.assertFalse(pinned["updatable"])
        self.assertFalse(pinned["can_check"])

        pypi = update.detect_install(is_source=False, direct_url=False, version="0.1.0")
        self.assertEqual(pypi["kind"], "pypi")
        self.assertTrue(pypi["can_check"])
        self.assertEqual(update.upgrade_command(pypi, python="/py"), ["/py", "-m", "pip", "install", "--upgrade", "aether-rsi"])

        no_pip = update.detect_install(is_source=False, direct_url=False, python="/no/such/python")
        self.assertFalse(no_pip["pip_available"])
        self.assertFalse(no_pip["updatable"])


class CoreUpdateFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aether-core-upd-"))
        self.bare = self.tmp / "core.git"
        self.work = self.tmp / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True, capture_output=True)
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.work)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.work), "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", str(self.work), "config", "user.name", "Test"], check=True)
        self.c1 = self._commit("a.txt", "one\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def _commit(self, name, text):
        (self.work / name).write_text(text)
        subprocess.run(["git", "-C", str(self.work), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", name], check=True)
        subprocess.run(["git", "-C", str(self.work), "push", "-q", "origin", "HEAD:main"], check=True)
        return subprocess.run(["git", "-C", str(self.work), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def test_only_the_page_checks_and_updates(self):
        (self.tmp / "ws").mkdir(exist_ok=True)
        live = Live(self.tmp / "ws")
        try:
            self.assertEqual(live.json("api/settings/core/check", {})[0], 403)
            self.assertEqual(live.json("api/settings/core/update", {})[0], 403)
            code, st = live.json("api/settings/core")
            self.assertEqual(code, 200)
            self.assertEqual(st["install"]["kind"], "source")
            self.assertFalse(st["install"]["updatable"])
        finally:
            live.close()

    def test_git_repo_pip_install_detects_update_and_combines_badge(self):
        ext_bare = self.tmp / "ext.git"
        ext_work = self.tmp / "ext-work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(ext_bare)], check=True, capture_output=True)
        subprocess.run(["git", "clone", "-q", str(ext_bare), str(ext_work)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(ext_work), "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", str(ext_work), "config", "user.name", "Test"], check=True)
        (ext_work / "x.txt").write_text("1\n")
        subprocess.run(["git", "-C", str(ext_work), "add", "."], check=True)
        subprocess.run(["git", "-C", str(ext_work), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(ext_work), "push", "-q", "origin", "HEAD:main"], check=True)

        os.environ["AETHER_SETTINGS"], was = str(self.tmp / "settings.json"), os.environ.get("AETHER_SETTINGS")
        Path(os.environ["AETHER_SETTINGS"]).write_text(json.dumps({"extensions": ["file://" + str(ext_bare)]}))
        ws = self.tmp / "ws"
        ws.mkdir()
        live = Live(ws)
        try:
            core = live.srv.core
            core.sync_repos(wait=True)
            core.core_source = False
            core.core_direct_url = {
                "url": "file://" + str(self.bare),
                "vcs_info": {"vcs": "git", "commit_id": self.c1, "requested_revision": "main"},
            }
            st = core.check_core()
            self.assertEqual(st["install"]["kind"], "git")
            self.assertTrue(st["install"]["updatable"])
            self.assertFalse(st["news"]["available"])
            self.assertEqual(live.json("api/poll")[1]["updates"], 0)

            # New commit pushed to the core's installed Git repo + 2 commits to the extension repo
            c2 = self._commit("b.txt", "two\n")
            for fn in ("y.txt", "z.txt"):
                (ext_work / fn).write_text(fn + "\n")
                subprocess.run(["git", "-C", str(ext_work), "add", "."], check=True)
                subprocess.run(["git", "-C", str(ext_work), "commit", "-qm", fn], check=True)
                subprocess.run(["git", "-C", str(ext_work), "push", "-q", "origin", "HEAD:main"], check=True)

            core.check_repos()
            st = core.check_core()
            self.assertTrue(st["news"]["available"])
            self.assertEqual(st["news"]["remote_commit"], c2)
            self.assertGreaterEqual(st["news"]["behind"], 1)

            _, poll = live.json("api/poll")
            self.assertEqual(poll["ext_updates"], 2)
            self.assertTrue(poll["core_update"]["available"])
            self.assertEqual(poll["core_update"]["kind"], "git")
            self.assertEqual(poll["core_update"]["commit"], c2[:7])
            self.assertEqual(poll["updates"], 3)
        finally:
            live.close()
            if was is None:
                os.environ.pop("AETHER_SETTINGS", None)
            else:
                os.environ["AETHER_SETTINGS"] = was

    def test_pypi_check_and_upgrade_with_handoff(self):
        box = {"v": "0.1.0"}
        pypi_srv = _mock_pypi(box)
        os.environ["AETHER_PYPI_URL"], was_pypi = f"http://127.0.0.1:{pypi_srv.server_address[1]}/pypi/aether-rsi/json", os.environ.get("AETHER_PYPI_URL")
        os.environ["AETHER_NO_GITHUB_API"], was_gh = "1", os.environ.get("AETHER_NO_GITHUB_API")
        ws = self.tmp / "ws"
        ws.mkdir()
        fake_py = self.tmp / "fake_py.py"
        ran_log = self.tmp / "pip_calls.txt"
        fake_py.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "if sys.argv[1:4] == ['-m', 'pip', '--version']:\n"
            "    print('pip 25.0'); sys.exit(0)\n"
            "open(os.environ['TEST_PIP_LOG'], 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if os.environ.get('TEST_PIP_FAIL') == '1':\n"
            "    print('simulated pip error', file=sys.stderr); sys.exit(1)\n"
            "print('Successfully installed aether-rsi-99.0.0')\n"
        )
        os.chmod(fake_py, 0o755)
        os.environ["TEST_PIP_LOG"] = str(ran_log)
        live = Live(ws)
        try:
            core = live.srv.core
            core.core_source = False
            core.core_direct_url = False
            core.core_python = str(fake_py)

            box["v"] = "99.0.0"
            st = core.check_core()
            self.assertTrue(st["news"]["available"])
            self.assertEqual(st["news"]["latest_version"], "99.0.0")
            self.assertEqual(live.json("api/poll")[1]["core_update"]["version"], "99.0.0")

            # Failure keeps state=failed with log tail
            os.environ["TEST_PIP_FAIL"] = "1"
            core.update_core(wait=True)
            st = core.core_state()
            self.assertEqual(st["update"]["state"], "failed")
            self.assertIn("simulated pip error", st["update"]["log"])

            # Success runs pip install and calls on_restart + execv with AETHER_HANDOFF
            os.environ["TEST_PIP_FAIL"] = "0"
            calls = []
            restarted = []
            core.restart_argv = ["--port", "8030"]
            core.on_restart = lambda: restarted.append(True)
            core.execv = lambda prog, argv: calls.append((prog, argv, os.environ.get("AETHER_HANDOFF")))
            core.update_core(wait=True)

            self.assertEqual(len(restarted), 1)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], str(fake_py))
            self.assertEqual(calls[0][1], [str(fake_py), "-m", "aether", "--port", "8030"])
            self.assertIsNotNone(calls[0][2])
            self.assertIn("-m pip install --upgrade aether-rsi", ran_log.read_text())

            # Also verify git repo upgrade passes --force-reinstall git+<url>@<ref>
            core.core_direct_url = {
                "url": "file://" + str(self.bare),
                "vcs_info": {"vcs": "git", "commit_id": self.c1, "requested_revision": "main"},
            }
            core.core_update_state = {"state": "idle", "message": "", "log": "", "at": 0}
            core.update_core(wait=True)
            self.assertIn(f"-m pip install --upgrade --force-reinstall git+file://{self.bare}@main", ran_log.read_text())
        finally:
            os.environ.pop("AETHER_HANDOFF", None)
            os.environ.pop("TEST_PIP_LOG", None)
            os.environ.pop("TEST_PIP_FAIL", None)
            if was_pypi is None:
                os.environ.pop("AETHER_PYPI_URL", None)
            else:
                os.environ["AETHER_PYPI_URL"] = was_pypi
            if was_gh is None:
                os.environ.pop("AETHER_NO_GITHUB_API", None)
            else:
                os.environ["AETHER_NO_GITHUB_API"] = was_gh
            live.close()
            pypi_srv.shutdown()
            pypi_srv.server_close()


class CodeChangedTests(unittest.TestCase):
    def test_code_changed_on_disk_asks_for_a_restart(self):
        tmp = Path(tempfile.mkdtemp(prefix="aether-core-stale-"))
        live = Live(tmp)
        try:
            core = live.srv.core
            st = live.json("api/settings/core")[1]
            self.assertFalse(st["code_changed"])
            self.assertFalse(live.json("api/poll")[1]["core_update"]["restart"])
            self.assertEqual(live.json("api/settings/core/restart", {})[0], 403)   # only the page in a browser
            core.code_stamp, core._code_seen = {}, (False, 0.0)   # as after a pip install --force-reinstall while it ran
            self.assertTrue(live.json("api/settings/core")[1]["code_changed"])
            self.assertTrue(live.json("api/poll")[1]["core_update"]["restart"])
            calls = []
            core.restart_argv, core.execv = ["--port", "1"], lambda prog, argv: calls.append(argv)
            self.assertEqual(core.restart_core()["update"]["state"], "restarting")
            for _ in range(50):
                if calls:
                    break
                time.sleep(0.1)
            self.assertEqual(calls, [[core.core_python, "-m", "aether", "--port", "1"]])
            core.runner.release()
            core.auto_reload, core._code_seen = True, (False, 0.0)   # --reload swaps it in by itself: nothing to ask
            self.assertFalse(core.code_changed())
        finally:
            os.environ.pop("AETHER_HANDOFF", None)
            live.close()
            shutil.rmtree(tmp, True)


if __name__ == "__main__":
    unittest.main()
