"""An agent names its task (a {"title"} line, spec/agent.md §4); the core asks no model. A button may send to another task (actions task)."""

import json
import shutil
import time
import unittest

from aether.store import clean_actions
from conformance.helpers import NO_SAMPLES, SAMPLES, Live, samples

NAMER = '''import json, sys
start = json.loads(sys.stdin.readline())
print(json.dumps({"title": "  H:  " + start["prompt"].split()[0] + "  "}), flush=True)
print(json.dumps({"done": True, "reply": "ok"}), flush=True)
'''


@unittest.skipUnless(SAMPLES, NO_SAMPLES)
class Title(unittest.TestCase):
    def setUp(self):
        self.ws = samples()
        d = self.ws / "extensions/agent/namer"
        d.mkdir(parents=True)
        (d / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "agent", "id": "namer", "label": "Namer", "guard": True, "command": ["{python}", "{dir}/agent.py"]}))
        (d / "agent.py").write_text(NAMER)
        a = self.ws / "extensions/assist/old"
        a.mkdir(parents=True)
        (a / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "assist", "id": "old-assist", "label": "Old", "command": ["{python}", "x.py"]}))
        self.live = Live(self.ws)

    def tearDown(self):
        self.live.close()
        shutil.rmtree(self.ws, True)

    def send(self, **b):
        code, r = self.live.json("api/send", {"agent": "namer", **b})
        self.assertEqual(code, 200, r)
        self.live.wait_job(r["job"], task=r["task"]["id"])
        return r

    def title(self, tid):
        return next(x for x in self.live.json("api/tasks?all=1")[1] if x["id"] == tid)["title"]

    def test_the_agent_names_a_new_task_once(self):
        r = self.send(text="summarize these files\nsecond line")
        tid = r["task"]["id"]
        self.assertEqual(self.title(tid), "H: summarize")   # spaces folded
        self.send(text="again please", task=tid)
        self.assertEqual(self.title(tid), "H: summarize")   # named already: a later title does not move it

    def test_a_task_the_person_renamed_keeps_its_name(self):
        _, t = self.live.json("api/tasks", {"title": "mine"})
        self.send(text="work on it", task=t["id"])
        self.assertEqual(self.title(t["id"]), "mine")

    def test_no_assist_any_more(self):
        _, info = self.live.json("api/info")
        self.assertTrue(any("kind assist is gone" in e for e in info["errors"]), info["errors"])
        code, r = self.live.json("api/send", {"agent": "namer", "text": "x", "sure": True})
        self.assertEqual(code, 200, r)   # an old shell's sure: true is ignored, not refused


class Actions(unittest.TestCase):
    def test_a_button_may_send_to_another_task(self):
        a = clean_actions([{"label": "There", "send": "redo it", "task": "t_123"}, {"label": "New", "send": "redo it", "task": "new"},
                           {"label": "Bad", "send": "x", "task": "../etc"}, {"label": "Open", "open": "https://a.b", "task": "t_1"}])
        self.assertEqual([x.get("task") for x in a], ["t_123", "new", None, None])
