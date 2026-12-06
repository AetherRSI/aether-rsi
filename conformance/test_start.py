"""aether.json "start" (spec/app.md §1.1): an app whose server does not answer is started on first use ―― GET api/app says whether it
answers, POST api/app/start runs its start command once in its folder (detached), only in a trusted workspace."""

import json
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path

from conformance.helpers import Live, free_port
from aether import extensions

SERVE = """import subprocess, sys
open("starts.txt", "a").write("1\\n")
p = subprocess.Popen([sys.executable, "-m", "http.server", sys.argv[1], "--bind", "127.0.0.1"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
open("server.pid", "w").write(str(p.pid))
"""

STOP = """import os, signal
from pathlib import Path
f = Path("server.pid")
if f.is_file():
    try:
        os.killpg(int(f.read_text()), signal.SIGTERM)
    except OSError:
        pass
    f.unlink(missing_ok=True)
"""


def app(folder: Path, **m):
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("<p>x</p>")
    (folder / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": folder.name, "label": folder.name, "entry": "index.html", **m}))


class Start(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = Path(tempfile.mkdtemp(prefix="aether-start-"))
        cls.port = free_port()
        app(cls.ws / "apps/served", ports=[cls.port], start=[sys.executable, "serve.py", str(cls.port)], stop=[sys.executable, "stop.py"])
        (cls.ws / "apps/served/serve.py").write_text(SERVE)
        (cls.ws / "apps/served/stop.py").write_text(STOP)
        app(cls.ws / "apps/broken", ports=[free_port()], start=["sh", "-c", "echo no venv here; exit 3"])
        app(cls.ws / "apps/missing", ports=[free_port()], start=["no-such-program-aether"])
        app(cls.ws / "apps/plain", ports=[free_port()])
        cls.core = Live(cls.ws)

    @classmethod
    def tearDownClass(cls):
        cls.core.close()
        pid = cls.ws / "apps/served/server.pid"
        if pid.is_file():
            try:
                os.killpg(int(pid.read_text()), signal.SIGTERM)
            except OSError:
                pass
        shutil.rmtree(cls.ws, True)

    def until(self, path, states=("up", "failed"), limit=15):
        end = time.time() + limit
        while time.time() < end:
            code, s = self.core.json(f"api/app?path={path}")
            self.assertEqual(code, 200)
            if s["state"] in states:
                return s
            time.sleep(0.1)
        raise AssertionError(f"{path} stayed {s['state']}")

    def test_started_once_on_first_use(self):
        code, s = self.core.json("api/app?path=apps/served")
        self.assertEqual((code, s["state"], s["ports"], s["owned"]), (200, "down", [self.port], False))
        code, s = self.core.json("api/app/start", {"path": "apps/served"})
        self.assertEqual((code, s["state"], s["owned"]), (200, "starting", True))
        self.core.json("api/app/start", {"path": "apps/served"})   # a second tab while it starts: no second start
        up = self.until("apps/served")
        self.assertEqual((up["state"], up["owned"]), ("up", True))
        self.assertEqual(self.core.json("api/app/start", {"path": "apps/served"})[1]["state"], "up")
        self.assertEqual((self.ws / "apps/served/starts.txt").read_text().count("1"), 1)
        code, st = self.core.json("api/app/stop", {"path": "apps/served"})
        self.assertEqual((code, st["state"], st["owned"]), (200, "down", False))

    def test_a_failing_start_says_why(self):
        self.core.json("api/app/start", {"path": "apps/broken"})
        s = self.until("apps/broken")
        self.assertEqual(s["state"], "failed")
        self.assertIn("ended with 3", s["error"])
        self.assertIn("no venv here", s["log"])

    def test_a_missing_program_fails_not_500(self):
        code, _ = self.core.json("api/app/start", {"path": "apps/missing"})
        self.assertEqual(code, 200)
        self.assertIn("could not run", self.until("apps/missing")["error"])

    def test_only_apps_with_start(self):
        self.assertEqual(self.core.json("api/app/start", {"path": "apps/plain"})[0], 400)
        self.assertEqual(self.core.json("api/app/start", {"path": "apps"})[0], 400)
        self.assertEqual(self.core.json("api/app/start", {"path": "../x"})[0], 403)
        self.assertEqual(self.core.json("api/app/stop", {"path": "apps/plain"})[0], 400)
        self.assertEqual(self.core.json("api/app/stop", {"path": "apps/broken"})[0], 400)
        self.assertEqual(self.core.json("api/app/stop", {"path": "../x"})[0], 403)

    def test_post_needs_the_header(self):
        self.assertEqual(self.core.call("api/app/start", {"path": "apps/broken"}, {"X-Aether": ""})[0], 403)
        self.assertEqual(self.core.call("api/app/stop", {"path": "apps/served"}, {"X-Aether": ""})[0], 403)

    def test_files_tell_the_shell(self):
        items = {i["name"]: i for i in self.core.json("api/files?path=apps")[1]["items"]}
        self.assertTrue(items["served"]["app"]["start"])
        self.assertTrue(items["served"]["app"]["stop"])
        self.assertFalse(items["plain"]["app"]["start"])
        self.assertFalse(items["plain"]["app"]["stop"])

    def test_python_placeholder_and_running_log(self):
        port = free_port()
        app(self.ws / "apps/pyapp", ports=[port], start=["{python}", "-c",
            "import time, subprocess, sys; print('installing deps...', flush=True); time.sleep(0.4); "
            "p = subprocess.Popen([sys.executable, '-m', 'http.server', sys.argv[1], '--bind', '127.0.0.1'], "
            "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            "open('pid', 'w').write(str(p.pid))", str(port)],
            stop=["{python}", "-c", "import os, signal; os.killpg(int(open('pid').read()), signal.SIGTERM)"])
        try:
            code, s = self.core.json("api/app/start", {"path": "apps/pyapp"})
            self.assertEqual((code, s["state"], s["running"]), (200, "starting", True))
            time.sleep(0.2)
            _, mid = self.core.json("api/app?path=apps/pyapp")
            if mid["state"] == "starting":
                self.assertIn("installing deps...", mid.get("log", ""))
            up = self.until("apps/pyapp")
            self.assertEqual(up["state"], "up")
            self.assertEqual(self.core.json("api/app/stop", {"path": "apps/pyapp"})[1]["state"], "down")
        finally:
            pid = self.ws / "apps/pyapp/pid"
            if pid.is_file():
                try:
                    os.killpg(int(pid.read_text()), signal.SIGTERM)
                except OSError:
                    pass

    def test_app_receives_workspace_and_output_dir(self):
        port = free_port()
        app(self.ws / "apps/exporter", ports=[port], start=["{python}", "-c",
            "import os, pathlib, subprocess, sys; "
            "out = pathlib.Path(os.environ['AETHER_OUTPUT_DIR']); out.mkdir(parents=True, exist_ok=True); "
            "(out / 'report.pdf').write_text('pdf'); "
            "p = subprocess.Popen([sys.executable, '-m', 'http.server', sys.argv[1], '--bind', '127.0.0.1'], "
            "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            "open('pid', 'w').write(str(p.pid))", str(port)],
            stop=["{python}", "-c", "import os, signal; os.killpg(int(open('pid').read()), signal.SIGTERM)"])
        try:
            self.core.json("api/app/start", {"path": "apps/exporter"})
            up = self.until("apps/exporter")
            self.assertEqual(up["state"], "up")
            out_file = self.ws / "extensions" / "outputs" / "exporter" / "report.pdf"
            self.assertTrue(out_file.is_file())
            items = {i["name"]: i for i in self.core.json("api/files?path=extensions/outputs/exporter")[1]["items"]}
            self.assertIn("report.pdf", items)
            self.assertEqual(self.core.json("api/app/stop", {"path": "apps/exporter"})[1]["state"], "down")
        finally:
            pid = self.ws / "apps/exporter/pid"
            if pid.is_file():
                try:
                    os.killpg(int(pid.read_text()), signal.SIGTERM)
                except OSError:
                    pass


class Untrusted(unittest.TestCase):
    def test_an_untrusted_workspace_does_not_start(self):
        ws = Path(tempfile.mkdtemp(prefix="aether-start-u-"))
        try:
            app(ws / "a", ports=[free_port()], start=["sh", "-c", "touch ran"], stop=["sh", "-c", "touch stopped"])
            core = Live(ws, trust=False)
            try:
                code, s = core.json("api/app/start", {"path": "a"})
                self.assertEqual((code, s["state"]), (200, "untrusted"))
                self.assertIn("aether trust", s["error"])
                code, st = core.json("api/app/stop", {"path": "a"})
                self.assertEqual((code, st["state"]), (200, "untrusted"))
                time.sleep(0.3)
                self.assertFalse((ws / "a/ran").exists())
                self.assertFalse((ws / "a/stopped").exists())
            finally:
                core.close()
        finally:
            shutil.rmtree(ws, True)


class Manifest(unittest.TestCase):
    def check(self, **m):
        d = Path(tempfile.mkdtemp(prefix="aether-start-m-"))
        try:
            app(d / "a", **m)
            return extensions.check(d / "a")[1]
        finally:
            shutil.rmtree(d, True)

    def test_rules(self):
        self.assertEqual(self.check(ports=[8771], start=["sh", "start.sh"]), [])
        self.assertEqual(self.check(ports=[8771], start=["sh", "start.sh"], stop=["sh", "stop.sh"]), [])
        self.assertEqual(self.check(url="http://127.0.0.1:8771/", start=["sh", "start.sh"]), [])
        self.assertTrue(any("needs url or ports" in b for b in self.check(start=["sh", "start.sh"])))
        self.assertTrue(any("list of strings" in b for b in self.check(ports=[8771], start="start.sh")))
        self.assertTrue(any("list of strings" in b for b in self.check(ports=[8771], start=[])))
        self.assertTrue(any("stop needs start" in b for b in self.check(ports=[8771], stop=["sh", "stop.sh"])))
        self.assertTrue(any("list of strings" in b for b in self.check(ports=[8771], start=["sh", "start.sh"], stop="stop.sh")))


if __name__ == "__main__":
    unittest.main()
