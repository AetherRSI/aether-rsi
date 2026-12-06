"""The core's Gemini (AI Studio) agent against a fake Gemini API on 127.0.0.1: its tools stay in the workspace and out of protect,
one task is one conversation, and a key or a model the free tier does not serve fails with a way out."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .helpers import REPO, Live

AGENT = REPO / "aether/fallback/agent/gemini/agent.py"


def call(name, **args):
    return {"role": "model", "parts": [{"functionCall": {"name": name, "args": args}, "thoughtSignature": "sig"}]}


def text(t):
    return {"role": "model", "parts": [{"text": "thinking…", "thought": True}, {"text": t}]}


class Fake:
    """Answers each generateContent with the next scripted reply (a content, or (status, error body)); keeps what it was sent."""

    def __init__(self, replies):
        self.replies, self.got = list(replies), []
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.got.append({"path": self.path, "key": self.headers.get("x-goog-api-key"), "body": body})
                r = fake.replies.pop(0)
                code, data = r if isinstance(r, tuple) else (200, {"candidates": [{"content": r}]})
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):   # the key check (models?pageSize=1) on Save
                raw = b'{"models": []}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1beta"

    def close(self):
        self.srv.shutdown()


class Gemini(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ws = self.tmp / "ws"
        (self.ws / "docs").mkdir(parents=True)
        (self.ws / "README.md").write_text("hello\nworld\n")
        self.locked = self.ws / "locked"
        self.locked.mkdir()

    def run_agent(self, fake, prompt="do it", session=None, key="test-key", model=None, fallback=""):
        env = {**os.environ, "AETHER_AISTUDIO_URL": fake.url, "XDG_CACHE_HOME": str(self.tmp / "cache"), "AETHER_AISTUDIO_FALLBACK": fallback}
        env.pop("GEMINI_API_KEY", None)
        env.pop("AETHER_AISTUDIO_MODEL", None)
        if key:
            env["GEMINI_API_KEY"] = key
        if model:
            env["AETHER_AISTUDIO_MODEL"] = model
        start = {"type": "start", "aether": "0.1", "prompt": prompt, "session": session, "cwd": str(self.ws), "protect": [str(self.locked)]}
        r = subprocess.run([sys.executable, str(AGENT)], input=json.dumps(start) + "\n", capture_output=True, text=True, env=env, timeout=60)
        return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]

    def test_tools_stay_in_the_workspace_and_out_of_protect(self):
        fake = Fake([call("read_file", path="README.md", start_line=2, end_line=2),
                     call("write_file", path="docs/notes.md", content="new"),
                     call("write_file", path="locked/x.md", content="no"),
                     call("read_file", path="../outside.txt"),
                     call("replace_in_file", path="README.md", old="world", new="there"),
                     call("list_files", path="."),
                     text("done: docs/notes.md")])
        try:
            lines = self.run_agent(fake)
        finally:
            fake.close()
        self.assertEqual(lines[-1], {"done": True, "reply": "done: docs/notes.md"})   # the thought part is not the reply
        self.assertEqual((self.ws / "docs/notes.md").read_text(), "new")
        self.assertFalse((self.locked / "x.md").exists())
        self.assertEqual((self.ws / "README.md").read_text(), "hello\nthere\n")
        responses = [p["functionResponse"]["response"] for g in fake.got[1:] for p in g["body"]["contents"][-1]["parts"]]
        self.assertEqual(responses[0], {"result": "world\n"})
        self.assertIn("protected", responses[2]["error"])
        self.assertIn("outside the workspace", responses[3]["error"])
        self.assertIn("docs/", responses[5]["result"])
        self.assertTrue(all(g["key"] == "test-key" and g["path"] == "/v1beta/models/gemini-3.8-flash:generateContent" for g in fake.got))
        self.assertEqual(fake.got[1]["body"]["contents"][1]["parts"][0]["thoughtSignature"], "sig")   # sent back as Gemini gave it
        steps = [x["step"] for x in lines if "step" in x]
        self.assertIn("📖 README.md", steps)
        self.assertIn("✏️ locked/x.md ✗", steps)

    def test_one_task_is_one_conversation(self):
        fake = Fake([text("first"), text("second")])
        try:
            one = self.run_agent(fake, prompt="remember 42")
            sid = next(x["session"] for x in one if "session" in x)
            two = self.run_agent(fake, prompt="what number?", session=sid)
        finally:
            fake.close()
        self.assertEqual(next(x["session"] for x in two if "session" in x), sid)
        sent = [p.get("text") for c in fake.got[1]["body"]["contents"] for p in c["parts"]]
        self.assertEqual(sent, ["remember 42", "thinking…", "first", "what number?"])
        self.assertEqual(two[-1]["reply"], "second")

    def test_no_key_and_a_model_without_free_tier_say_what_to_do(self):
        fake = Fake([(429, {"error": {"code": 429, "message": "Quota exceeded … limit: 0, model: gemini-4-argon"}})])
        try:
            nokey = self.run_agent(fake, key="")
            nofree = self.run_agent(fake, model="gemini-4-argon")
        finally:
            fake.close()
        self.assertIn("aistudio.google.com/app/apikey", nokey[-1]["error"])
        self.assertIn("AETHER_AISTUDIO_MODEL", nofree[-1]["error"])
        self.assertEqual(len(fake.got), 1)   # no retries for a limit of 0

    def test_a_busy_first_call_moves_to_the_next_model(self):
        """2026-11-22: the free tier's 3.8-flash was busy (503) while 3.6-flash answered; 3.7-flash and 3.5-flash are retired"""
        busy = (503, {"error": {"code": 503, "message": "This model is currently experiencing high demand."}})
        nofree = (429, {"error": {"code": 429, "message": "Quota exceeded … limit: 0"}})
        fake = Fake([busy, nofree, call("list_files", path="."), text("ok")])
        try:
            lines = self.run_agent(fake, fallback="gemini-3.6-flash,gemini-3.5-flash-lite")
        finally:
            fake.close()
        self.assertEqual(lines[-1], {"done": True, "reply": "ok"})
        self.assertEqual([g["path"].split("/")[-1] for g in fake.got],
                         ["gemini-3.8-flash:generateContent", "gemini-3.6-flash:generateContent",
                          "gemini-3.5-flash-lite:generateContent", "gemini-3.5-flash-lite:generateContent"])   # the job stays on the one that answered
        self.assertIn("⏳ gemini-3.8-flash 503 → gemini-3.6-flash", [x.get("step") for x in lines])

    def test_none_left_fails_with_the_last_reason(self):
        busy = (503, {"error": {"code": 503, "message": "high demand"}})
        fake = Fake([busy, (400, {"error": {"code": 400, "message": "bad request"}})])
        try:
            lines = self.run_agent(fake, fallback="gemini-3.6-flash")
        finally:
            fake.close()
        self.assertIn("Gemini API 400", lines[-1]["error"])
        self.assertEqual(len(fake.got), 2)


class ModelAccess(unittest.TestCase):
    """The page's Model access: Try it is ok when any model the agent falls back to answers; Save keeps an agent the workspace chose."""
    PAGE = {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1"}

    def setUp(self):
        self.was = {k: os.environ.get(k) for k in ("AETHER_SETTINGS", "AETHER_AISTUDIO_URL")}
        os.environ["AETHER_SETTINGS"] = str(Path(tempfile.mkdtemp()) / "settings.json")

    def tearDown(self):
        for k, v in self.was.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def live(self, fake, config=None):
        os.environ["AETHER_AISTUDIO_URL"] = fake.url
        core = Live(config=config)
        self.addCleanup(core.close)
        code, st = core.json("api/vertex", {"provider": "aistudio", "api_key": "k" * 39}, self.PAGE)
        self.assertEqual(code, 200, st)
        return core, st

    def test_try_it_is_ok_when_a_fallback_answers(self):
        busy = (503, {"error": {"code": 503, "message": "high demand"}})
        fake = Fake([busy, text("OK"), busy, busy, busy])
        self.addCleanup(fake.close)
        core, _ = self.live(fake)
        code, r = core.json("api/vertex/models/test", {"model": "gemini-3.8-flash"}, self.PAGE)
        self.assertEqual((code, r["ok"], r["model"]), (200, True, "gemini-3.6-flash"))
        self.assertIn("gemini-3.8-flash 503", r["message"])
        code, r = core.json("api/vertex/models/test", {"model": "gemini-3.8-flash"}, self.PAGE)   # none answers
        self.assertEqual((r["ok"], r["model"]), (False, ""))
        self.assertEqual(r["message"].count("503"), 3)

    def test_save_keeps_the_agent_the_workspace_chose(self):
        fake = Fake([])
        self.addCleanup(fake.close)
        _, st = self.live(fake)   # nothing chosen: Gemini becomes the default
        self.assertEqual(st["agent"], "gemini")
        _, st = self.live(fake, config={"agent": "echo-agent"})   # a bundle's own agent stays
        self.assertEqual(st["agent"], "echo-agent")
        _, st = self.live(fake, config={"agent": "claude-code"})   # a spare gives way
        self.assertEqual(st["agent"], "gemini")


if __name__ == "__main__":
    unittest.main()
