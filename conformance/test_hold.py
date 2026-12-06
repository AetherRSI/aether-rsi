"""🔒 settings.json hold (spec/custom.md §6.1): while the hold file exists the core takes no new work and says why; take runs the
person's command once."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from conformance.helpers import NO_SAMPLES, SAMPLES, Live


@unittest.skipUnless(SAMPLES, NO_SAMPLES)
class Hold(unittest.TestCase):
    def setUp(self):
        self.was = os.environ["AETHER_SETTINGS"]
        d = Path(tempfile.mkdtemp())
        self.hold, self.mark = d / "hold.json", d / "took"
        take = [sys.executable, "-c", f"import os,sys,time; time.sleep(0.5); open({str(self.mark)!r},'w').write(' '.join(sys.argv[1:])); os.remove({str(self.hold)!r})"]
        self.prog = d / "progress.json"
        (d / "settings.json").write_text(json.dumps({"hold": {"file": str(self.hold), "take": take, "force": take + ["force"], "check": take + ["check"],
                                                              "log": str(d / "take.log"), "progress": str(self.prog)}}))
        os.environ["AETHER_SETTINGS"] = str(d / "settings.json")
        self.live = Live()

    def tearDown(self):
        self.live.close()
        os.environ["AETHER_SETTINGS"] = self.was

    def put(self, **kw):
        self.hold.write_text(json.dumps({"title": "Held elsewhere", "text": "Another machine has it.", "since": "2026-11-09T10:00:00+00:00", **kw}))

    def test_nothing_new_while_held_and_take_lets_go(self):
        L = self.live
        self.assertEqual(L.json("api/poll")[1]["hold"], 0)
        self.assertIsNone(L.json("api/hold")[1]["held"])
        self.assertEqual(L.json("api/hold/take", {})[0], 400)   # not held: nothing to take
        self.put(take_label="Take it back")
        self.assertNotEqual(L.json("api/poll")[1]["hold"], 0)
        h = L.json("api/hold")[1]["held"]
        self.assertEqual((h["title"], h["take_label"], h["can_take"], h["can_force"]), ("Held elsewhere", "Take it back", True, True))
        code, r = L.json("api/send", {"text": "hi", "agent": "echo-agent"})
        self.assertEqual((code, r.get("hold")), (423, True))
        self.assertEqual(L.call("api/upload?path=&name=a.txt", {})[0], 423)
        self.assertEqual(L.json("api/mkdir", {"path": "", "name": "sub"})[0], 423)
        self.assertEqual(L.json("api/tasks", {"title": "still fine"})[0], 200)   # the core's own records are not work
        self.assertEqual(L.json("api/hold/take", {}, {"X-Aether": "", "Authorization": "Bearer nope"})[0], 403)   # an agent cannot take
        self.assertEqual(L.json("api/hold/take", {})[1], {"started": True, "taking": True})
        self.assertEqual(L.json("api/hold/take", {})[1]["started"], False)   # once at a time
        end = time.time() + 10
        while L.json("api/hold")[1]["held"] and time.time() < end:
            time.sleep(0.1)
        self.assertIsNone(L.json("api/hold")[1]["held"])
        self.assertEqual(self.mark.read_text(), "")
        code, r = L.json("api/send", {"text": "hi", "agent": "echo-agent"})
        self.assertEqual(code, 200)
        self.assertEqual(L.wait_job(r["job"])["state"], "done")

    def test_force(self):
        self.put(failed={"why": "no answer"})
        self.assertEqual(self.live.json("api/hold")[1]["held"]["failed"], {"why": "no answer"})
        self.live.json("api/hold/take", {"force": True})
        end = time.time() + 10
        while not self.mark.exists() and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(self.mark.read_text(), "force")

    def test_check_runs_the_check_command(self):
        self.put(check_label="Look now")
        h = self.live.json("api/hold")[1]["held"]
        self.assertEqual((h["can_check"], h["check_label"]), (True, "Look now"))
        self.assertEqual(self.live.json("api/hold/take", {"check": True})[1], {"started": True, "taking": True})
        end = time.time() + 10
        while not self.mark.exists() and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(self.mark.read_text(), "check")

    def test_progress_while_held(self):
        L = self.live
        self.assertIsNone(L.json("api/hold")[1]["progress"])   # no file yet
        self.prog.write_text(json.dumps({"op": "pull", "phase": "copying", "files_done": 3, "files_total": 10, "bytes_done": 300,
                                         "bytes_total": "lots", "current": "a.md", "pid": 1}))
        self.assertIsNone(L.json("api/hold")[1]["progress"])   # not held: not shown
        self.put()
        p = L.json("api/hold")[1]["progress"]
        self.assertEqual((p["op"], p["phase"], p["files_done"], p["files_total"], p["bytes_total"], p["current"]), ("pull", "copying", 3, 10, None, "a.md"))
        self.assertNotIn("pid", p)   # only the keys the spec names
        self.prog.write_text(json.dumps({"op": "pull", "phase": "done"}))
        self.assertIsNone(L.json("api/hold")[1]["progress"])
        self.prog.write_text(json.dumps({"op": "pull", "phase": "copying"}))
        old = time.time() - 2800
        os.utime(self.prog, (old, old))
        self.assertIsNone(L.json("api/hold")[1]["progress"])   # left half way by a tool that died
        self.prog.write_text(json.dumps({"op": "push", "phase": "error", "error": "rc=1"}))
        self.assertEqual(L.json("api/hold")[1]["progress"]["error"], "rc=1")


class HoldSettings(unittest.TestCase):
    def test_bad_hold_is_reported(self):
        from aether import settings
        self.assertEqual(settings.parse({"hold": {"file": "rel/path"}})[1][0][:9], "hold must")
        self.assertIn("hold.take", settings.parse({"hold": {"file": "/tmp/h.json", "take": "not a list"}})[1][0])
        self.assertEqual(settings.parse({"hold": {"file": "/tmp/h.json"}})[0]["hold"]["take"], [])
        self.assertIn("hold.check", settings.parse({"hold": {"file": "/tmp/h.json", "check": []}})[1][0])
        self.assertEqual(settings.parse({"hold": {"file": "/tmp/h.json", "progress": "rel.json"}})[1][0][:9], "hold must")
        self.assertIsNone(settings.parse({"hold": {"file": "/tmp/h.json"}})[0]["hold"]["progress"])


if __name__ == "__main__":
    unittest.main()
