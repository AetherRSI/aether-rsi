"""The core: path guard, prompt composition, and the HTTP API driven end to end through the echo agent."""

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from conformance.helpers import NO_SAMPLES, REPO, SAMPLES, Live
from aether import files
from aether.runner import append, compose, quotes_of, told
from aether.server import bundle, lock_state
from aether.store import asks


class Guard(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp()).resolve()
        (self.ws / "a").mkdir()
        (self.ws / "a/b.txt").write_text("hi")
        os.symlink("/", self.ws / "root")

    def test_inside(self):
        self.assertEqual(files.read(self.ws, "a/b.txt"), "hi")
        self.assertEqual([i["name"] for i in files.listing(self.ws, "")["items"]], ["a"])   # the symlink out is not listed

    def test_outside(self):
        for p in ("..", "../x", "/etc/hosts", "a/../../x", "root/etc/hosts", "a\\b.txt"):
            with self.assertRaises(files.Outside, msg=p):
                files.resolve(self.ws, p)

    def test_deny(self):
        with self.assertRaises(files.Outside):
            files.read(self.ws, "a/b.txt", deny=[self.ws / "a"])

    def test_zip_stores_what_is_compressed_already(self):
        """⬇ of a folder of png and pdf: deflating them again took most of the time and saved little (2026-11-23), so they are stored.
        Written into a stream that cannot seek (the server sends the zip while it is made), it is still a whole zip."""
        import io
        import zipfile
        (self.ws / "a/shot.png").write_bytes(b"\x89PNG" + b"a" * 5000)

        class Stream(io.RawIOBase):   # like the socket: no seek, no tell
            def __init__(self):
                self.got = bytearray()

            def writable(self):
                return True

            def write(self, b):
                self.got += b
                return len(b)

        out = Stream()
        name, picked, empty = files.zip_pick(self.ws, "a")
        files.zip_write(picked, empty, out)
        z = zipfile.ZipFile(io.BytesIO(bytes(out.got)))
        self.assertEqual(name, "a.folder.zip")
        self.assertIsNone(z.testzip())
        how = {i.filename: i.compress_type for i in z.infolist()}
        self.assertEqual((how["a/shot.png"], how["a/b.txt"]), (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))


class Compose(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(compose(" hi ", []), "hi")

    def test_quotes(self):
        p = compose("Fix @1", [{"n": 1, "label": "📄 a.md", "text": "x\ny"}, {"n": 2, "label": "🧩 app/", "rules": "app/AGENTS.md"}])
        self.assertIn("@1 📄 a.md\n> x\n> y", p)
        self.assertIn("read app/AGENTS.md first", p)

    def test_quotes_of(self):
        p = compose("Fix @1", [{"n": 1, "label": "📄 a.md", "text": "x\n\ny"}, {"n": 2, "label": "🧩 app/", "rules": "app/AGENTS.md"}])
        self.assertEqual(quotes_of(p), [{"n": 1, "label": "📄 a.md"}, {"n": 2, "label": "🧩 app/"}])
        self.assertEqual(quotes_of("no quotes"), [])

    def test_told_reads_agents_md_on_the_first_turn(self):
        """AGENTS.md in the workspace: a new conversation is asked to read it; a resumed one, or a workspace without it, is not."""
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(told("hi", d, None), "hi")
            Path(d, "AGENTS.md").write_text("rules", encoding="utf-8")
            self.assertTrue(told("/long hi", d, None).startswith("/long hi\n\n"))   # the message leads: a /command stays one
            self.assertIn("read AGENTS.md first", told("hi", d, None))
            self.assertEqual(told("hi", d, "s1"), "hi")
            self.assertEqual(told("hi", None, None), "hi")

    def test_append_numbers_after_the_old_quotes(self):
        """Added to a waiting message: its quotes keep @1 @2, the new ones become @3…, and @n in the added text follows them."""
        old = compose("Fix @1 and @2", [{"n": 1, "label": "a", "text": "x"}, {"n": 2, "label": "b"}])
        text, prompt = append("Fix @1 and @2", old, "also @1 と@2", [{"n": 1, "label": "c", "text": "z"}])
        self.assertEqual(text, "Fix @1 and @2\n\nalso @3 と@2")   # @2 names nothing new: left as it was
        self.assertEqual([q["n"] for q in quotes_of(prompt)], [1, 2, 3])
        self.assertIn("@3 c\n> z", prompt)
        self.assertEqual(append("hi", "hi", "more", []), ("hi\n\nmore", "hi\n\nmore"))



class Asks(unittest.TestCase):
    """📋 Tasks › 👀 To review: a reply that ends by asking the person something shows its task as waiting for an answer."""
    def test_asks(self):
        for r in ["どちらにするか指示をください。", "…に直してよいですか。", "## 決めてほしいこと\n- A か B か", "何から始めますか？\n\n- a\n- b\n\nやりたいことを一言いただければ着手します。", "Should I go on?"]:
            self.assertTrue(asks(r), r)

    def test_does_not_ask(self):
        for r in ["", "済（20/20）", "## 決めてほしいこと\n- なし", "投げた子: なし（葉）", "質問？\n" + "\n".join(f"行{i}" for i in range(8))]:   # a question far above the end is not the last word
            self.assertFalse(asks(r), r)

class Bundle(unittest.TestCase):
    def test_inlines_only_local_files(self):
        d = Path(tempfile.mkdtemp()).resolve()
        (d / "a.js").write_text("x('</script>')")
        (d / "s.css").write_text("b{}")
        (d / "i.png").write_bytes(b"\x89PNG")
        html = '<script src="a.js"></script><link rel="stylesheet" href="s.css"><img alt="" src="i.png"><script src="https://cdn/x.js"></script><img src="nope.png">'
        out = bundle(html, lambda u: (d / u) if (d / u).is_file() else None)
        self.assertIn("<script>x('<\\/script>')</script>", out)
        self.assertIn("<style>b{}</style>", out)
        self.assertIn('src="data:image/png;base64,', out)
        self.assertIn('<script src="https://cdn/x.js"></script>', out)
        self.assertIn('<img src="nope.png">', out)


@unittest.skipUnless(SAMPLES, NO_SAMPLES)
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = Live()

    @classmethod
    def tearDownClass(cls):
        cls.live.close()

    def test_info(self):
        code, i = self.live.json("api/info")
        self.assertEqual(code, 200)
        self.assertTrue(i["locked"])
        self.assertEqual(i["protocol"], "0.1")
        self.assertEqual({a["id"] for a in i["agents"]}, {"claude-code", "gemini", "echo-agent"})   # the core's fallbacks + the sample
        folders = {a["id"]: a["folder"] for a in i["agents"]}   # the agent menu's 📁: a folder in the workspace, none for the core's spare copies
        self.assertEqual(folders["echo-agent"], "extensions/agent/echo-agent")
        self.assertEqual((folders["claude-code"], folders["gemini"]), ("", ""))
        self.assertEqual(i["errors"], [])

    def test_post_needs_header(self):
        self.assertEqual(self.live.call("api/tasks", {"title": "x"}, {"X-Aether": ""})[0], 403)
        self.assertEqual(self.live.call("api/tasks", {"title": "x"}, {"Origin": "null"})[0], 403)

    def test_send_makes_a_task_and_runs(self):
        code, r = self.live.json("api/send", {"text": "hello\nsecond line", "agent": "echo-agent", "quotes": [{"n": 1, "label": "q", "text": "t"}]})
        self.assertEqual(code, 200)
        self.assertEqual(r["task"]["title"], "hello")
        j = self.live.wait_job(r["job"], task=r["task"]["id"])
        self.assertEqual(j["state"], "done")
        self.assertTrue(j["reply"].startswith("Echo: hello"))
        self.assertIn("@1 q", j["reply"])
        code, r2 = self.live.json("api/send", {"text": "again", "agent": "echo-agent", "task": r["task"]["id"]})
        j2 = self.live.wait_job(r2["job"])
        self.assertIn("continuing", j2["lines"][0])   # same task → same session
        self.live.json(f"api/tasks/{r['task']['id']}", {"status": "done"})
        self.assertNotIn(r["task"]["id"], [t["id"] for t in self.live.json("api/tasks")[1]])
        t = next(x for x in self.live.json("api/tasks?all=1")[1] if x["id"] == r["task"]["id"])   # 🕘 Past: still there with all=1, sorted by when it last moved
        self.assertEqual(t["agent"], "echo-agent")
        self.assertGreaterEqual(t["last"], j2["ts"])
        self.assertGreater(t["last"], t["ts"])

    def test_reply_buttons_and_the_reason_a_task_ended(self):
        """done {actions}: kept on the job, cleaned (known keys, http(s) only). A task marked done carries its outcome; doing clears it."""
        _, r = self.live.json("api/send", {"text": "/actions please", "agent": "echo-agent"})
        j = self.live.wait_job(r["job"])
        self.assertEqual(j["actions"], [{"label": "Again", "icon": "Refresh", "tip": "Send “again” to this task", "send": "again"}])
        tid = r["task"]["id"]
        self.assertEqual(self.live.json(f"api/tasks/{tid}", {"status": "done", "outcome": "cancelled"})[1]["outcome"], "cancelled")
        self.assertEqual(next(x for x in self.live.json("api/tasks?all=1")[1] if x["id"] == tid)["outcome"], "cancelled")
        self.assertEqual(self.live.call(f"api/tasks/{tid}", {"outcome": "maybe"})[0], 400)
        self.assertEqual(self.live.json(f"api/tasks/{tid}", {"status": "doing"})[1]["outcome"], "")
        _, plain = self.live.json("api/send", {"text": "no buttons", "agent": "echo-agent"})
        self.assertEqual(self.live.wait_job(plain["job"])["actions"], [])

    def test_good_and_bad_come_from_a_person_and_stay_in_the_marks(self):
        """👍 Good / 👎 Bad (2026-11-21): done with outcome good|bad, only from the page; each reason given stays in GET api/marks with the task's latest job."""
        _, r = self.live.json("api/send", {"text": "judge me", "agent": "echo-agent"})
        self.live.wait_job(r["job"])
        tid = r["task"]["id"]
        person = {"Origin": f"http://127.0.0.1:{self.live.port}", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.live.call(f"api/tasks/{tid}", {"status": "done", "outcome": "good"})[0], 403)   # an agent's curl: no browser headers
        self.assertEqual(self.live.call(f"api/tasks/{tid}", {"status": "done", "outcome": "bad"}, {**person, "Authorization": "Bearer tok"})[0], 403)
        self.assertEqual(self.live.json(f"api/tasks/{tid}", {"status": "done", "outcome": "bad"}, person)[1]["outcome"], "bad")
        self.assertEqual(self.live.json(f"api/tasks/{tid}", {"status": "doing"})[1]["outcome"], "")   # reopened: the task forgets, the marks keep it
        self.assertEqual(self.live.json(f"api/tasks/{tid}", {"status": "done", "outcome": "good"}, person)[1]["outcome"], "good")
        mine = [m for m in self.live.json("api/marks?since=1")[1] if m["task"] == tid]
        self.assertEqual([(m["job"], m["outcome"]) for m in mine], [(r["job"], "bad"), (r["job"], "good")])
        self.assertEqual(self.live.call("api/marks?since=x")[0], 400)

    def test_buttons_while_it_runs(self):
        """{actions} before done: on the running job; a click injects into it; done's own replace them. A stopped job keeps none."""
        _, r = self.live.json("api/send", {"text": "/slow /actions", "agent": "echo-agent"})
        self.live.wait_job(r["job"], states=("running",))
        end = time.time() + 5
        while not self.live.json(f"api/jobs/{r['job']}")[1]["actions"] and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(self.live.json(f"api/jobs/{r['job']}")[1]["actions"], [{"label": "Hurry", "icon": "Bolt", "tip": "Skip the rest of the wait", "send": "hurry"}])
        self.assertTrue(self.live.json("api/send", {"text": "hurry", "inject": r["job"]})[1]["injected"])
        j = self.live.wait_job(r["job"])
        self.assertIn("↪ hurry", j["reply"])
        self.assertEqual([a["send"] for a in j["actions"]], ["again"])
        _, s = self.live.json("api/send", {"text": "/slow /actions", "agent": "echo-agent"})
        self.live.wait_job(s["job"], states=("running",))
        end = time.time() + 5
        while not self.live.json(f"api/jobs/{s['job']}")[1]["actions"] and time.time() < end:
            time.sleep(0.1)
        self.live.json(f"api/jobs/{s['job']}/stop", {})
        self.assertEqual(self.live.wait_job(s["job"], states=("stopped",))["actions"], [])

    def test_running_task_stays_listed_and_more_reopens(self):
        """Marked done while its job runs: still in the list, as running. Asking a done task for more puts it back to doing."""
        _, r = self.live.json("api/send", {"text": "/slow mark me", "agent": "echo-agent"})
        tid = r["task"]["id"]
        self.live.wait_job(r["job"], states=("running",))
        self.live.json(f"api/tasks/{tid}", {"status": "done"})
        listed = {t["id"]: t for t in self.live.json("api/tasks")[1]}
        self.assertEqual((listed[tid]["status"], listed[tid]["job"]), ("done", "running"))
        self.live.json(f"api/jobs/{r['job']}/stop", {})
        self.live.wait_job(r["job"])
        self.assertNotIn(tid, [t["id"] for t in self.live.json("api/tasks")[1]])   # ended and done: gone
        _, r2 = self.live.json("api/send", {"text": "one more", "agent": "echo-agent", "task": tid})
        self.assertEqual(self.live.json(f"api/jobs?task={tid}")[1]["task"]["status"], "doing")
        self.live.wait_job(r2["job"])
        t = next(x for x in self.live.json("api/tasks?all=1")[1] if x["id"] == tid)
        self.assertEqual(t["turns"], 2)   # 📋 Tasks lists a thread of 2 or more under its row

    def test_a_step_cut_short_keeps_its_whole_text(self):
        """agent → core {"step", "full"}: the line stays short, the whole text is kept beside it (fulls: {line index: text}) for the shell's …"""
        long = "/long " + "x" * 100
        _, r = self.live.json("api/send", {"text": long, "agent": "echo-agent"})
        j = self.live.wait_job(r["job"])
        i = next(k for k, t in enumerate(j["lines"]) if t.startswith("📜 "))
        self.assertEqual(j["lines"][i], "📜 " + long[:40])
        self.assertTrue(j["fulls"][str(i)].startswith("📜 " + long))   # the prompt also carries its quotes block, if any
        self.assertEqual([k for k in j["fulls"]], [str(i)])   # only the line that was cut

    def test_the_queue_runs_first_then_waits_in_order(self):
        """GET /api/queue: the running jobs first, then the queued ones in the order they will run, numbered within their session, each
        with its task's title and ref. A session runs one task at a time; another session's first task runs beside it."""
        _, a = self.live.json("api/send", {"text": "/slow first job", "agent": "echo-agent", "ref": "app/sessions/7#n1"})
        self.live.wait_job(a["job"], states=("running",))
        _, b = self.live.json("api/send", {"text": "second\nmore lines", "agent": "echo-agent", "task": a["task"]["id"]})
        _, c = self.live.json("api/send", {"text": "same session, other task", "agent": "echo-agent", "ref": "app/sessions/7#n2"})
        _, d = self.live.json("api/send", {"text": "/slow another session", "agent": "echo-agent"})
        self.live.wait_job(d["job"], states=("running",))   # beside a: its session was free
        q = {j["id"]: j for j in self.live.json("api/queue")[1]}
        self.assertEqual([(q[x["job"]]["state"], q[x["job"]].get("pos")) for x in (a, b, c, d)], [("running", None), ("queued", 1), ("queued", 2), ("running", None)])
        order = [j["id"] for j in self.live.json("api/queue")[1]]
        self.assertLess(order.index(b["job"]), order.index(c["job"]))
        jb = q[b["job"]]
        self.assertEqual((jb["title"], jb["ref"], jb["text"]), ("/slow first job", "app/sessions/7#n1", "second"))   # the first line only
        self.assertEqual(jb["full"], "second\nmore lines")   # all of it, for the row's tooltip
        self.assertEqual(next(j for j in self.live.json(f"api/jobs?task={c['task']['id']}")[1]["jobs"] if j["id"] == c["job"])["pos"], 2)
        for x in (a, d):
            self.live.json(f"api/jobs/{x['job']}/stop", {})
        for x in (b, c):
            self.live.wait_job(x["job"])
        self.assertFalse([j for j in self.live.json("api/queue")[1] if j["id"] in (a["job"], b["job"], c["job"], d["job"])])

    def test_a_queued_job_moves_within_its_session(self):
        """POST /api/jobs/<id>/move {before?}: a waiting job goes in front of another waiting job of its session (none: last) and runs in
        that order. Another session's order does not move. 400 for a before outside its session, 409 once it runs, 404 for no such job."""
        _, a = self.live.json("api/send", {"text": "/slow hold the session", "agent": "echo-agent", "ref": "app/sessions/9#n1"})
        self.live.wait_job(a["job"], states=("running",))
        b, c, d = (self.live.json("api/send", {"text": f"/slow {t}", "agent": "echo-agent", "ref": f"app/sessions/9#{t}"})[1] for t in ("b", "c", "d"))
        _, x = self.live.json("api/send", {"text": "/slow other session", "agent": "echo-agent", "ref": "app/sessions/10#x"})
        _, y = self.live.json("api/send", {"text": "waits in the other session", "agent": "echo-agent", "task": x["task"]["id"]})
        self.live.wait_job(x["job"], states=("running",))
        mine = lambda: [j["id"] for j in self.live.json("api/queue")[1] if j["state"] == "queued" and j["ref"].startswith("app/sessions/9")]
        code, r = self.live.json(f"api/jobs/{d['job']}/move", {"before": b["job"]})
        self.assertEqual((code, r["pos"]), (200, 1))
        self.assertEqual(mine(), [d["job"], b["job"], c["job"]])
        self.assertEqual(self.live.json(f"api/jobs/{d['job']}/move", {})[0], 200)   # none: last
        self.assertEqual(mine(), [b["job"], c["job"], d["job"]])
        self.assertEqual(self.live.json(f"api/jobs/{c['job']}/move", {"before": b["job"]})[0], 200)
        self.assertEqual(self.live.json(f"api/jobs/{b['job']}/move", {"before": y["job"]})[0], 400)   # another session's job
        self.assertEqual(self.live.json(f"api/jobs/{b['job']}/move", {"before": b["job"]})[0], 400)
        self.assertEqual(self.live.json(f"api/jobs/{a['job']}/move", {})[0], 409)   # it runs
        self.assertEqual(self.live.json("api/jobs/nope/move", {})[0], 404)
        self.assertEqual(next(j for j in self.live.json("api/queue")[1] if j["id"] == y["job"])["pos"], 1)   # the other session is as it was
        self.live.json(f"api/jobs/{a['job']}/stop", {})
        self.live.wait_job(c["job"], states=("running",), task=c["task"]["id"])   # c, moved first, runs next
        self.assertEqual(next(j for j in self.live.json(f"api/jobs?task={b['task']['id']}")[1]["jobs"] if j["id"] == b["job"])["state"], "queued")
        for j in (b, d, c, x, y):
            self.live.json(f"api/jobs/{j['job']}/stop", {})
        for j in (b, c, d, y):
            self.live.wait_job(j["job"], task=j["task"]["id"])

    def test_a_task_carries_a_ref(self):
        """ref: where an app keeps the task (the shell bundles by the part before #). Stored as given, never read; one line, 300 at most."""
        _, t = self.live.json("api/tasks", {"title": "with ref", "ref": "sim-viewer/sessions/12#n7-3"})
        listed = {x["id"]: x for x in self.live.json("api/tasks")[1]}
        self.assertEqual(listed[t["id"]]["ref"], "sim-viewer/sessions/12#n7-3")
        self.assertEqual(self.live.json(f"api/tasks/{t['id']}", {"ref": "sim-viewer/sessions/13#n1"})[1]["ref"], "sim-viewer/sessions/13#n1")
        self.assertEqual(self.live.json(f"api/tasks/{t['id']}", {"title": "renamed"})[1]["ref"], "sim-viewer/sessions/13#n1")   # untouched when not given
        for bad in ("a\nb", "x" * 301, 7):
            self.assertEqual(self.live.call("api/tasks", {"title": "bad", "ref": bad})[0], 400, bad)
        _, r = self.live.json("api/send", {"text": "new with ref", "agent": "echo-agent", "ref": "img3d/sessions/4#n3"})
        self.assertEqual(r["task"]["ref"], "img3d/sessions/4#n3")
        self.live.wait_job(r["job"])
        self.assertEqual(self.live.json("api/tasks", {"title": "no ref"})[1]["ref"], "")

    def test_a_store_from_before_ref_gets_the_column(self):
        import sqlite3
        from aether.store import Store
        db = Path(tempfile.mkdtemp()) / "old.db"
        with sqlite3.connect(db) as c:
            c.execute("create table tasks (id text primary key, title text not null, status text not null default 'doing', ts real not null)")
            c.execute("insert into tasks values ('t1', 'old', 'doing', 1)")
        s = Store(db)
        self.assertEqual(s.task("t1")["ref"], "")
        self.assertEqual(s.update_task("t1", ref="app/sessions/1#a")["ref"], "app/sessions/1#a")

    def test_the_store_runs_in_wal(self):
        import sqlite3
        from aether.store import Store
        db = Path(tempfile.mkdtemp()) / "new.db"
        Store(db)
        with sqlite3.connect(db) as c:
            self.assertEqual(c.execute("pragma journal_mode").fetchone()[0], "wal")

    def test_a_locked_store_does_not_end_the_queue(self):
        """ready() raising (database is locked) once must not kill the loop: it asks again and starts what waits."""
        import sqlite3
        import threading
        from aether.runner import Runner

        class Flaky:
            def __init__(self):
                self.calls = 0
                self.asked = threading.Event()

            def ready(self):
                self.calls += 1
                if self.calls == 1:
                    raise sqlite3.OperationalError("database is locked")
                self.asked.set()
                return []

        store = Flaky()
        r = Runner(store, {}, Path(tempfile.mkdtemp()), [], Path(tempfile.mkdtemp()))
        threading.Thread(target=r.loop, daemon=True).start()
        self.assertTrue(store.asked.wait(3), "the loop died on the first locked read")

    def test_a_step_line_that_cannot_be_written_does_not_end_the_job(self):
        """add_line / set_session locked for good: the lines are skipped, the agent runs to its end and the job is done (it failed, 2026-10-23)."""
        import sqlite3
        live = Live()
        try:
            def locked(*a, **kw):
                raise sqlite3.OperationalError("database is locked")
            live.srv.core.store.add_line = live.srv.core.store.set_session = locked
            _, r = live.json("api/send", {"text": "steps lost", "agent": "echo-agent"})
            j = live.wait_job(r["job"], limit=30)
            self.assertEqual((j["state"], j["lines"]), ("done", []))
        finally:
            live.close()

    def test_a_reader_that_breaks_stops_its_agent(self):
        """The core stops reading (an exception in the reader): the agent is stopped too and the job fails, not an orphan that runs on."""
        live = Live()
        try:
            runner, pids = live.srv.core.runner, []
            kill = runner._kill
            runner._kill = lambda pid: (pids.append(pid), kill(pid))

            def broken(*a):
                raise RuntimeError("reader broke")
            runner._event = broken
            _, r = live.json("api/send", {"text": "/slow orphan", "agent": "echo-agent"})
            j = live.wait_job(r["job"])
            self.assertEqual(j["state"], "failed")
            self.assertIn("stopped reading", j["error"])
            self.assertEqual(len(pids), 1)
            with self.assertRaises(ProcessLookupError):   # reaped: not running on
                os.kill(pids[0], 0)
        finally:
            live.close()

    def test_the_last_state_is_written_through_a_locked_store(self):
        """again(): a locked write is asked again, other errors are not."""
        import sqlite3
        from aether import runner as rn
        calls = []

        def flaky(x):
            calls.append(x)
            if len(calls) < 3:
                raise sqlite3.OperationalError("database is locked")
            return x
        sleep, rn.time.sleep = rn.time.sleep, lambda s: None
        try:
            self.assertEqual(rn.again(flaky, "ok"), "ok")
            self.assertEqual(len(calls), 3)
            with self.assertRaises(sqlite3.OperationalError):
                rn.again(lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")), tries=2)
        finally:
            rn.time.sleep = sleep

    def test_a_running_task_shows_running_and_counts_its_queue(self):
        """One job runs and the next of the same task waits: the task says running (not queued) and 1 queued."""
        _, r = self.live.json("api/send", {"text": "/slow first", "agent": "echo-agent"})
        tid = r["task"]["id"]
        self.live.wait_job(r["job"], states=("running",))
        _, r2 = self.live.json("api/send", {"text": "second", "agent": "echo-agent", "task": tid})
        t = next(x for x in self.live.json("api/tasks")[1] if x["id"] == tid)
        self.assertEqual((t["job"], t["queued"]), ("running", 1))
        self.live.json(f"api/jobs/{r['job']}/stop", {})
        self.live.wait_job(r2["job"])
        t = next(x for x in self.live.json("api/tasks")[1] if x["id"] == tid)
        self.assertEqual((t["job"], t["queued"]), ("done", 0))

    def test_inject_and_stop(self):
        _, r = self.live.json("api/send", {"text": "/slow one", "agent": "echo-agent"})
        self.live.wait_job(r["job"], states=("running",))
        time.sleep(0.3)
        _, i = self.live.json("api/send", {"text": "and two", "inject": r["job"]})
        self.assertTrue(i["injected"])
        j = self.live.wait_job(r["job"])
        self.assertIn("↪ and two", j["reply"])
        _, r = self.live.json("api/send", {"text": "/slow stop me", "agent": "echo-agent"})
        self.live.wait_job(r["job"], states=("running",))
        self.live.json(f"api/jobs/{r['job']}/stop", {})
        self.assertEqual(self.live.wait_job(r["job"])["state"], "stopped")
        _, late = self.live.json("api/send", {"text": "late", "inject": r["job"]})
        self.assertFalse(late["injected"])   # ended → queued next in the same conversation
        self.assertEqual(self.live.wait_job(late["job"])["state"], "done")

    def test_a_queued_message_can_be_added_to_and_edited(self):
        """POST /api/send {append|edit: job}: a waiting message is added to or rewritten in place (same id, same place). Once it runs,
        an edit changes nothing (409) and an append goes in as an inject."""
        _, a = self.live.json("api/send", {"text": "/slow keep busy", "agent": "echo-agent", "ref": "edit/sessions/1#a"})
        tid = a["task"]["id"]
        self.live.wait_job(a["job"], states=("running",))
        _, b = self.live.json("api/send", {"text": "look at @1", "agent": "echo-agent", "task": tid, "quotes": [{"n": 1, "label": "📄 a.md", "text": "A"}]})
        _, r = self.live.json("api/send", {"text": "and @1 too", "append": b["job"], "quotes": [{"n": 1, "label": "📄 b.md", "text": "B"}]})
        self.assertEqual(r, {"job": b["job"], "append": True})
        jb = next(j for j in self.live.json("api/queue")[1] if j["id"] == b["job"])
        self.assertEqual((jb["state"], jb["text"], jb["quotes"]), ("queued", "look at @1", [{"n": 1, "label": "📄 a.md"}, {"n": 2, "label": "📄 b.md"}]))
        self.assertNotIn("prompt", jb)
        full = next(j for j in self.live.json(f"api/jobs?task={tid}")[1]["jobs"] if j["id"] == b["job"])
        self.assertEqual(full["text"], "look at @1\n\nand @2 too")
        _, r = self.live.json("api/send", {"text": "rewritten @1", "edit": b["job"], "quotes": [{"n": 1, "label": "📄 c.md", "text": "C"}]})
        self.assertEqual(r, {"job": b["job"], "edit": True})
        _, c = self.live.json("api/send", {"text": "a new task's first words", "agent": "echo-agent", "ref": "edit/sessions/1#c"})   # waits: its session runs a
        self.live.json("api/send", {"text": "its better first words", "edit": c["job"]})
        self.assertEqual(self.live.json(f"api/jobs?task={c['task']['id']}")[1]["task"]["title"], "its better first words")   # named after it: follows
        self.assertEqual(self.live.call("api/send", {"text": "too late", "edit": a["job"]})[0], 409)
        time.sleep(0.3)
        _, r = self.live.json("api/send", {"text": "more for the running one", "append": a["job"]})
        self.assertTrue(r["injected"])
        self.assertEqual(self.live.call("api/send", {"text": "x", "edit": "nope"})[0], 404)
        self.live.json(f"api/jobs/{a['job']}/stop", {})
        jb = self.live.wait_job(b["job"])
        self.assertTrue(jb["reply"].startswith("Echo: rewritten @1"))
        self.assertIn("@1 📄 c.md", jb["reply"])
        self.assertNotIn("a.md", jb["reply"])
        self.live.wait_job(c["job"])
        _, r = self.live.json("api/send", {"text": "after the end", "append": b["job"]})
        self.assertEqual((r["injected"], self.live.wait_job(r["job"])["state"]), (False, "done"))   # ended: next in the same conversation

    def test_parallel_send_runs_beside_the_queue(self):
        """POST /api/jobs/<id>/parallel: a message that waits for its busy session moves to a new task of its own and runs now.
        409 once it runs or ended, 404 for no such job."""
        _, a = self.live.json("api/send", {"text": "/slow keep the session busy", "agent": "echo-agent"})
        self.live.wait_job(a["job"], states=("running",))
        _, c = self.live.json("api/send", {"text": "/slow same task as a", "agent": "echo-agent", "task": a["task"]["id"]})
        time.sleep(0.6)
        self.assertEqual(next(j for j in self.live.json("api/queue")[1] if j["id"] == c["job"])["state"], "queued")   # its session runs a
        code, r = self.live.json(f"api/jobs/{c['job']}/parallel", {})
        self.assertEqual(code, 200)
        self.assertNotEqual(r["task"]["id"], a["task"]["id"])
        self.assertEqual(r["task"]["title"], "/slow same task as a")
        jc = self.live.wait_job(c["job"], states=("running",), task=r["task"]["id"], lines=True)   # beside a, in its new task
        self.assertNotIn("continuing", jc["lines"][0])   # a session of its own: a new conversation
        self.assertEqual(self.live.json(f"api/jobs/{a['job']}/parallel", {})[0], 409)
        self.assertEqual(self.live.json("api/jobs/nope/parallel", {})[0], 404)
        for x in (a, c):
            self.live.json(f"api/jobs/{x['job']}/stop", {})
        self.assertEqual(self.live.wait_job(c["job"], task=r["task"]["id"])["state"], "stopped")

    def test_parallel_send_at_send_time(self):
        """POST /api/send {parallel: true}: to a busy session, the message becomes a new task of its own and runs now, beside it;
        to a free one it is sent as it is. Not with first; a quote another session edits still needs approval."""
        _, a = self.live.json("api/send", {"text": "/slow keep the session busy", "agent": "echo-agent"})
        self.live.wait_job(a["job"], states=("running",))
        code, r = self.live.json("api/send", {"text": "/slow beside a\nmore words", "agent": "echo-agent", "task": a["task"]["id"], "parallel": True})
        self.assertEqual(code, 200)
        self.assertTrue(r["parallel"])
        self.assertNotEqual(r["task"]["id"], a["task"]["id"])
        self.assertEqual(r["task"]["title"], "/slow beside a")   # named after its first line
        jr = self.live.wait_job(r["job"], states=("running",), task=r["task"]["id"], lines=True)   # runs now, beside a
        self.assertNotIn("continuing", jr["lines"][0])   # a session of its own: a new conversation
        self.assertEqual(self.live.json("api/send", {"text": "x", "agent": "echo-agent", "task": a["task"]["id"], "first": True, "parallel": True})[0], 400)
        _, d = self.live.json("api/send", {"text": "a free session", "agent": "echo-agent"})
        self.live.wait_job(d["job"])
        code, e = self.live.json("api/send", {"text": "free: as it is", "agent": "echo-agent", "task": d["task"]["id"], "parallel": True})
        self.assertEqual((code, e["task"]["id"], "parallel" in e), (200, d["task"]["id"], False))   # nothing waits there: no new task
        _, w = self.live.json("api/send", {"text": "/slow edit the docs", "agent": "echo-agent", "quotes": [{"n": 1, "label": "📁 docs/", "text": ""}]})
        self.live.wait_job(w["job"], states=("running",))
        md = [{"n": 1, "label": "📄 docs/intro.md", "text": "x"}]
        self.assertEqual(self.live.json("api/send", {"text": "parallel fix @1", "agent": "echo-agent", "task": w["task"]["id"], "quotes": md, "parallel": True})[0], 409)   # ⚡ would run it beside w: asks
        self.assertEqual(self.live.json("api/send", {"text": "parallel fix @1", "agent": "echo-agent", "task": w["task"]["id"], "quotes": md, "parallel": True, "confirm": True})[0], 200)
        for x in (a, r, w):
            self.live.json(f"api/jobs/{x['job']}/stop", {})
        for x in (a, r, w):
            self.live.wait_job(x["job"])

    def test_one_task_per_session(self):
        """A session (a task's ref up to #) runs one task at a time: a second task of the same session waits; another session's
        first task starts at once, beside it, without asking."""
        _, a = self.live.json("api/send", {"text": "/slow first of session 31", "agent": "echo-agent", "ref": "app/sessions/31#n1"})
        self.live.wait_job(a["job"], states=("running",))
        _, b = self.live.json("api/send", {"text": "/slow second of session 31", "agent": "echo-agent", "ref": "app/sessions/31#n2"})
        _, c = self.live.json("api/send", {"text": "/slow first of session 32", "agent": "echo-agent", "ref": "app/sessions/32#n1"})
        self.assertNotEqual(a["task"]["id"], b["task"]["id"])
        self.live.wait_job(c["job"], states=("running",))
        time.sleep(0.6)
        q = {j["id"]: j for j in self.live.json("api/queue")[1]}
        self.assertEqual((q[a["job"]]["state"], q[b["job"]]["state"], q[c["job"]]["state"]), ("running", "queued", "running"))
        self.live.json(f"api/jobs/{a['job']}/stop", {})
        self.live.wait_job(b["job"], states=("running",))   # session 31 is free again: its next task starts
        for j in (b, c):
            self.live.json(f"api/jobs/{j['job']}/stop", {})
            self.live.wait_job(j["job"])

    def test_a_send_that_quotes_what_another_task_edits_needs_approval(self):
        """409 conflict when another session's running job quotes the same file or folder; confirm: true sends it. Same for ⚡ and ✎ / ➕."""
        _, a = self.live.json("api/send", {"text": "/slow edit the docs", "agent": "echo-agent", "quotes": [{"n": 1, "label": "📁 docs/", "text": ""}]})
        self.live.wait_job(a["job"], states=("running",))
        md = [{"n": 1, "label": "📄 docs/intro.md · Intro", "text": "x"}]
        code, r = self.live.json("api/send", {"text": "fix @1", "agent": "echo-agent", "quotes": md})
        self.assertEqual(code, 409)
        self.assertEqual(r["conflict"], [{"job": a["job"], "task": a["task"]["id"], "title": "/slow edit the docs", "paths": ["docs"]}])
        self.assertNotIn("fix @1", [t["title"] for t in self.live.json("api/tasks?all=1")[1]])   # nothing was sent
        code, _ = self.live.json("api/send", {"text": "other file", "agent": "echo-agent", "quotes": [{"n": 1, "label": "📄 docsx/a.md", "text": ""}]})
        self.assertEqual(code, 200)   # docsx is not inside docs
        code, b = self.live.json("api/send", {"text": "same task is fine", "agent": "echo-agent", "task": a["task"]["id"], "quotes": md})
        self.assertEqual(code, 200)   # its own session: it waits for a anyway
        self.assertEqual(self.live.json(f"api/jobs/{b['job']}/parallel", {})[0], 409)   # ⚡ would run it beside a: asks
        code, r = self.live.json(f"api/jobs/{b['job']}/parallel", {"confirm": True})
        self.assertEqual(code, 200)
        _, x = self.live.json("api/send", {"text": "/slow busy session 41", "agent": "echo-agent", "ref": "s/sessions/41#x"})
        self.live.wait_job(x["job"], states=("running",))
        _, c = self.live.json("api/send", {"text": "plain", "agent": "echo-agent", "ref": "s/sessions/41#c"})   # waits for x
        self.assertEqual(self.live.json("api/send", {"text": "and @1", "append": c["job"], "quotes": md})[0], 409)
        self.assertEqual(self.live.json("api/send", {"text": "and @1", "append": c["job"], "quotes": md, "confirm": True})[0], 200)
        code, _ = self.live.json("api/send", {"text": "fix @1", "agent": "echo-agent", "quotes": md, "confirm": True})
        self.assertEqual(code, 200)
        for j in (a, x):
            self.live.json(f"api/jobs/{j['job']}/stop", {})
        self.live.wait_job(b["job"], task=r["task"]["id"])
        self.live.wait_job(c["job"])

    def test_reload_swaps_good_code_without_waiting(self):
        """--reload: a file that does not compile keeps the old code; good code hands the running jobs over and swaps (execv) at once."""
        from aether.reload import Reloader
        root = Path(tempfile.mkdtemp())
        (root / "mod.py").write_text("x = 1\n")
        calls, logs = [], []
        runner = self.live.srv.core.runner
        rl = Reloader(self.live.srv.core, ["--port", "1"], log=logs.append, root=root, execv=lambda *a: calls.append(a), settle=0.05)
        self.assertFalse(rl.step())   # nothing changed
        time.sleep(0.02)
        (root / "mod.py").write_text("x = (\n")
        self.assertFalse(rl.step())
        self.assertIn("kept the running code", logs[-1])
        self.assertFalse(runner.hold)
        _, a = self.live.json("api/send", {"text": "/slow busy while new code arrives", "agent": "echo-agent"})
        self.live.wait_job(a["job"], states=("running",))
        time.sleep(0.02)
        (root / "mod.py").write_text("x = 2\n")
        try:
            self.assertTrue(rl.step())   # a job runs: it is handed over, not waited for
            self.assertEqual(calls[-1][1][1:], ["-m", "aether", "--port", "1"])
            hand = json.loads(os.environ.pop("AETHER_HANDOFF"))
            self.assertIn(a["job"], [h["job"] for h in hand])
            self.assertTrue(runner.hold and runner.handing)
        finally:
            runner.release()   # this process is not replaced in a test: carry on
        self.live.json(f"api/jobs/{a['job']}/stop", {})
        self.assertEqual(self.live.wait_job(a["job"])["state"], "stopped")

    def test_a_handed_over_job_runs_on_in_the_next_runner(self):
        """Runner.handoff → a new Runner adopts the job (same agent process, same pipes) and follows it to the end, injects included."""
        from aether.runner import Runner
        live = Live()
        try:
            core = live.srv.core
            _, a = live.json("api/send", {"text": "/slow handed over", "agent": "echo-agent"})
            live.wait_job(a["job"], states=("running",))
            time.sleep(0.3)
            hand = json.loads(json.dumps(core.runner.handoff()))   # as it travels through the environment
            nxt = Runner(core.store, lambda: core.ext()["agent"], core.ws, [], core.data / "logs")
            nxt.start(handoff=hand)
            core.runner = nxt
            self.assertEqual(live.json(f"api/jobs?task={a['task']['id']}")[1]["jobs"][-1]["state"], "running")   # not "server restarted"
            _, i = live.json("api/send", {"text": "after the swap", "inject": a["job"]})
            self.assertTrue(i["injected"])
            j = live.wait_job(a["job"])
            self.assertEqual(j["state"], "done")
            self.assertIn("↪ after the swap", j["reply"])
        finally:
            live.close()

    def test_files_and_frames(self):
        code, f = self.live.json("api/files?path=apps")
        self.assertEqual(code, 200)
        self.assertIn("hello-app", [i["name"] for i in f["items"] if i.get("app")])
        self.assertEqual(self.live.call("api/files?path=..")[0], 403)
        self.assertEqual(self.live.call("api/read?path=../aether/server.py")[0], 403)
        code, h, _ = self.live.call("files/apps/hello-app/index.html")
        self.assertEqual(code, 200)
        self.assertEqual(h["Content-Security-Policy"], "sandbox allow-scripts allow-modals")   # modals: print (spec/custom.md §3)
        _, _, page = self.live.call("x/json-preview/index.html")
        self.assertIn(b"window.aether", page)   # the SDK is inlined (a sandboxed page behind a proxy cannot fetch it)
        self.assertNotIn(b'<script src="aether-sdk.js"></script>', page)
        code, h, body = self.live.call("x/json-preview/aether-sdk.js")
        self.assertEqual(code, 200)
        self.assertIn(b"window.aether", body)
        for name in (b"bar(", b"fullscreen(", b"openJob("):   # a page's own controls in the shell's bar (spec/custom.md §3.1) and job jump
            self.assertIn(name, body)
        code, _, core_js = self.live.call("static/core.js")
        self.assertEqual(code, 200)
        for sym in (b"function jobOf(", b"function openJob(", b'"job.open"'):
            self.assertIn(sym, core_js)
        code, _, body = self.live.call("x/json-preview/aether-icons.js")   # the shell's one-colour icons, beside any entry (spec/custom.md §3)
        self.assertEqual(code, 200)
        for name in (b"function mui(", b"function muiText(", b"AttachFile:"):
            self.assertIn(name, body)
        self.assertEqual(self.live.call("x/json-preview/../../../aether/server.py")[0], 403)
        self.assertEqual(self.live.call("files/../aether/server.py")[0], 403)

    def test_zip_a_folder(self):
        """⬇ on a folder or an app: "<folder>.folder.zip" holding what the tree shows of it, never the workspace root or a path outside."""
        import io
        import zipfile
        code, h, body = self.live.call("api/zip?path=apps/hello-app")
        self.assertEqual(code, 200)
        self.assertEqual(h["Content-Type"], "application/zip")
        self.assertEqual(h["Content-Disposition"], "attachment; filename=\"hello-app.folder.zip\"; filename*=UTF-8''hello-app.folder.zip")
        self.assertEqual(self.live.call("api/zip/hello-app.folder.zip?path=apps/hello-app")[2], body)   # the name in the URL (for a proxy that drops the header)
        self.assertEqual(self.live.json("api/zipdeps?path=apps/hello-app"), (200, {"deps": []}))
        names = zipfile.ZipFile(io.BytesIO(body)).namelist()
        self.assertIn("hello-app/index.html", names)
        self.assertTrue(all(n.startswith("hello-app/") for n in names))
        for path, want in (("", 404), ("..", 403), ("apps/hello-app/index.html", 404), ("nope", 404)):
            self.assertEqual(self.live.call(f"api/zip?path={path}")[0], want, path)
        self.assertFalse(hasattr(files, "MAX_ZIP"))
        self.assertEqual((h.get("Transfer-Encoding"), h.get("Content-Length")), ("chunked", None))   # sent while it is made: the download shows at once


class Unlocked(unittest.TestCase):
    def test_config_unlocks(self):
        live = Live(config={"core_locked": False})
        try:
            self.assertFalse(live.json("api/info")[1]["locked"])
        finally:
            live.close()

    def test_rule(self):
        """Unlocked by a workspace that holds the core's own clone; config core_locked (either way) wins; a pip install never, whatever the config."""
        top = Path(tempfile.mkdtemp()).resolve()
        repo = top / "aether-rsi"
        for d in ("aether", "spec", "conformance", "projects"):
            (repo / d).mkdir(parents=True)
        self.assertFalse(lock_state(None, top, repo)[0])
        self.assertFalse(lock_state(None, repo, repo)[0])
        self.assertTrue(lock_state(None, repo / "projects", repo)[0])
        self.assertTrue(lock_state(None, None, repo)[0])
        self.assertTrue(lock_state(True, top, repo)[0])
        self.assertFalse(lock_state(False, repo / "projects", repo)[0])
        site = top / "venv/lib/python3.12/site-packages"
        for d in ("aether", "spec", "conformance"):
            (site / d).mkdir(parents=True)
        locked, why = lock_state(None, top, site)
        self.assertTrue(locked)
        self.assertIn("installed package", why)
        self.assertTrue(lock_state(False, top, site)[0])

    def test_workspace_holding_the_core(self):
        live = Live(str(REPO))
        try:
            info = live.json("api/info")[1]
            self.assertFalse(info["locked"])
            self.assertIn("contains the core", info["lock_reason"])
            self.assertEqual(live.call("api/read?path=aether/__init__.py")[0], 200)
        finally:
            live.close()
        forced = Live(str(REPO), config={"core_locked": True})
        try:
            self.assertTrue(forced.json("api/info")[1]["locked"])
            self.assertNotEqual(forced.call("api/read?path=aether/__init__.py")[0], 200)
        finally:
            forced.close()

    def test_switching_the_workspace_relocks(self):
        live = Live("")
        try:
            live.json("api/config", {"workspace": str(REPO)})
            self.assertFalse(live.json("api/info")[1]["locked"])
            live.json("api/config", {"workspace": tempfile.mkdtemp()})
            self.assertTrue(live.json("api/info")[1]["locked"])
        finally:
            live.close()


class Workspace(unittest.TestCase):
    """A fresh install has no workspace: the shell asks for the folder, the core checks it and keeps it in config.json."""

    def setUp(self):
        self.live = Live("")

    def tearDown(self):
        self.live.close()

    def test_fresh_install_asks(self):
        info = self.live.json("api/info")[1]
        self.assertEqual((info["workspace"], info["workspace_path"], info["workspace_fixed"]), ("", "", False))
        for path in ("api/files?path=", "api/read?path=x.md", "files/x/index.html"):
            self.assertEqual(self.live.call(path)[0], 409, path)
        self.assertEqual(self.live.call("api/send", {"text": "hi", "agent": "echo-agent"})[0], 409)

    def test_set_checks_and_saves(self):
        ws = Path(tempfile.mkdtemp()).resolve()
        (ws / "a.md").write_text("# a")
        for bad in ("", "relative/dir", str(ws / "missing"), str(Path.home()), "/", str(ws / "a.md")):
            self.assertEqual(self.live.call("api/config", {"workspace": bad})[0], 400, bad)
        self.assertEqual(self.live.json("api/config", {"workspace": str(ws)})[1]["workspace"], str(ws))
        self.assertEqual(self.live.json("api/info")[1]["workspace_path"], str(ws))
        self.assertEqual([i["name"] for i in self.live.json("api/files?path=")[1]["items"]], ["a.md"])
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["workspace"], str(ws))
        again = Live("", config={"workspace": str(ws)})   # the next start uses it
        try:
            self.assertEqual(again.json("api/info")[1]["workspace"], ws.name)
        finally:
            again.close()

    def test_recent(self):
        """Each change puts the folder first (the one left right after it, no repeats); only existing ones are offered; the shell cannot write it."""
        a, b, c = (Path(tempfile.mkdtemp()).resolve() for _ in range(3))
        self.assertEqual(self.live.json("api/info")[1]["recent"], [])
        for ws in (a, b, c, a):
            self.live.json("api/config", {"workspace": str(ws)})
        self.assertEqual(self.live.json("api/info")[1]["recent"], [str(a), str(c), str(b)])
        c.rmdir()
        self.assertEqual(self.live.json("api/info")[1]["recent"], [str(a), str(b)])
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["recent"], [str(a), str(c), str(b)])   # kept: it may come back
        self.assertEqual(self.live.call("api/config", {"recent": ["/tmp"]})[0], 400)
        started = Live("", config={"workspace": str(b)})   # a workspace saved before recent existed is not lost on the first switch
        try:
            started.json("api/config", {"workspace": str(a)})
            self.assertEqual(started.json("api/info")[1]["recent"], [str(a), str(b)])
        finally:
            started.close()

    def test_title(self):
        """The header's name: saved in config.json with its spaces tidied, shown by /api/info; empty brings back the default; too long or not a string is refused."""
        self.assertEqual(self.live.json("api/info")[1]["title"], "")
        self.assertEqual(self.live.json("api/config", {"title": "  My   Aether "})[1]["title"], "My Aether")
        self.assertEqual(self.live.json("api/info")[1]["title"], "My Aether")
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["title"], "My Aether")
        self.assertEqual(self.live.call("api/config", {"title": "x" * 41})[0], 400)
        self.assertEqual(self.live.call("api/config", {"title": 1})[0], 400)
        self.live.json("api/config", {"title": ""})
        self.assertEqual(self.live.json("api/info")[1]["title"], "")
        self.assertNotIn("title", json.loads((self.live.data / "config.json").read_text()))

    def test_extension_page_cannot_set_it(self):
        self.assertEqual(self.live.call("api/config", {"workspace": "/tmp"}, {"X-Aether": ""})[0], 403)
        self.assertEqual(self.live.call("api/config", {"workspace": "/tmp"}, {"Origin": "null"})[0], 403)   # a sandboxed frame

    def test_missing_saved_folder_asks_again(self):
        gone = Live("", config={"workspace": "/no/such/folder"})
        try:
            info = gone.json("api/info")[1]
            self.assertEqual(info["workspace"], "")
            self.assertIn("not usable", info["workspace_error"])
        finally:
            gone.close()

    def test_flag_fixes_it(self):
        ws = Path(tempfile.mkdtemp()).resolve()
        fixed = Live(str(ws))
        try:
            self.assertTrue(fixed.json("api/info")[1]["workspace_fixed"])
            self.assertEqual(fixed.call("api/config", {"workspace": tempfile.mkdtemp()})[0], 400)
        finally:
            fixed.close()


class Upload(unittest.TestCase):
    """Files dropped on the explorer: written into the workspace, never over another file, never outside it or into the locked core."""

    def setUp(self):
        self.ws = Path(tempfile.mkdtemp()).resolve()
        (self.ws / "a.md").write_text("old")
        self.live = Live(str(self.ws))

    def tearDown(self):
        self.live.close()

    def put(self, folder, name, data=b"new", headers=None):
        q = f"api/upload?path={urllib.parse.quote(folder)}&name={urllib.parse.quote(name)}"
        h = {"Content-Type": "application/octet-stream", "X-Aether": "1", **(headers or {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.live.port}/{q}", data, h), timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_writes_without_replacing(self):
        self.assertEqual(self.put("", "b.png", b"\x89PNG"), (200, {"path": "b.png"}))
        self.assertEqual((self.ws / "b.png").read_bytes(), b"\x89PNG")
        self.assertEqual(self.put("", "a.md"), (200, {"path": "a (2).md"}))
        self.assertEqual(self.put("", "a.md"), (200, {"path": "a (3).md"}))
        self.assertEqual((self.ws / "a.md").read_text(), "old")
        self.assertEqual(self.put("photos/2026", "日本語 名.txt"), (200, {"path": "photos/2026/日本語 名.txt"}))   # a dropped folder: made on the way
        self.assertEqual(self.put("", ".env")[1]["path"], ".env")
        self.assertEqual(self.put("", ".env")[1]["path"], ".env (2)")
        self.assertEqual(self.put("", "empty.txt", b"")[1]["path"], "empty.txt")
        self.assertEqual(sorted(p.name for p in self.ws.iterdir() if "aether-upload" in p.name), [])   # no temp file left

    def test_refuses(self):
        for folder, name in (("..", "x.txt"), ("/tmp", "x.txt"), ("", "../x.txt"), ("", "a/b.txt"), ("", ".."), ("", ""), ("", ".DS_Store")):
            self.assertIn(self.put(folder, name)[0], (400, 403), (folder, name))
        out = Path(tempfile.mkdtemp()).resolve()
        (self.ws / "link").symlink_to(out)
        self.assertEqual(self.put("link", "x.txt")[0], 403)
        self.assertEqual(list(out.iterdir()), [])
        self.assertEqual(self.put("", "x.txt", headers={"X-Aether": ""})[0], 403)   # a page that cannot send X-Aether cannot write
        self.assertFalse((self.ws / "x.txt").exists())
        core = self.ws / "core"
        core.mkdir()
        with self.assertRaises(files.Outside):
            files.upload(self.ws, "core/sub", "x.txt", io.BytesIO(b"x"), 1, deny=(core,))
        self.assertFalse((core / "sub").exists())
        with self.assertRaises(ValueError):   # the body ended early: nothing is kept
            files.upload(self.ws, "", "cut.txt", io.BytesIO(b"abc"), 10)
        self.assertEqual([p.name for p in self.ws.iterdir() if "cut" in p.name], [])

    def test_unzips_a_folder_zip(self):
        """A "<name>.folder.zip" (what ⬇ makes) is unpacked into the folder <name> and removed; a taken name becomes "<name> (2)"."""
        import zipfile

        def zipped(entries, links=()):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                for n, data in entries.items():
                    z.writestr(n, data)
                for n in links:
                    i = zipfile.ZipInfo(n)
                    i.external_attr = 0o120777 << 16
                    z.writestr(i, "/etc/passwd")
            return b.getvalue()
        made = zipped({"proj/": "", "proj/a.txt": "A", "proj/sub/b.txt": "B", "proj/.git/x": "x", "proj/.DS_Store": "z"}, links=("proj/l",))
        self.assertEqual(self.put("in", "proj.folder.zip", made), (200, {"path": "in/proj", "unzipped": True}))
        self.assertEqual(sorted(str(p.relative_to(self.ws / "in")) for p in (self.ws / "in").rglob("*")), ["proj", "proj/a.txt", "proj/sub", "proj/sub/b.txt"])
        self.assertEqual(self.put("in", "proj.folder.zip", made), (200, {"path": "in/proj (2)", "unzipped": True}))
        self.assertEqual((self.ws / "in/proj/a.txt").read_text(), "A")
        self.assertEqual(self.put("", "flat.folder.zip", zipped({"x.txt": "X", "y.txt": "Y"}))[1]["path"], "flat")   # no top folder: the files go straight in
        self.assertEqual(sorted(p.name for p in (self.ws / "flat").iterdir()), ["x.txt", "y.txt"])
        self.assertEqual(self.put("", "plain.zip", made), (200, {"path": "plain.zip"}))   # only .folder.zip is unpacked
        for name, data in (("evil.folder.zip", zipped({"../out.txt": "x"})), ("abs.folder.zip", zipped({"/tmp/out.txt": "x"})), ("bad.folder.zip", b"not a zip")):
            code, j = self.put("", name, data)
            self.assertEqual((code, j["path"]), (200, name), name)   # kept as a zip, with the reason
            self.assertIn("unzip_error", j)
        self.assertFalse((self.ws.parent / "out.txt").exists())
        self.assertEqual([p.name for p in self.ws.rglob("*aether-unzip*")], [])   # no temp folder left

    def test_zip_refuses_an_app_using_files_outside(self):
        """⬇ on an app or an extension that points at files outside its folder: 409 with them, unless force=1. A plain folder is never checked."""
        app, out = self.ws / "app", self.ws / "shared"
        (app / "sub").mkdir(parents=True)
        out.mkdir()
        (out / "lib.js").write_text("x")
        (out / "data.csv").write_text("x")
        (app / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "label": "A", "entry": "index.html"}))
        (app / "index.html").write_text('<script src="../shared/lib.js"></script><script src="../shared/missing.js"></script><script src="./own.js"></script>')
        (app / "sub/run.py").write_text(f'ROOT = Path(__file__).resolve().parents[2]\nDATA = "{out}/data.csv"\nHOME = "~/.cache/x"\n')
        (app / "link.md").symlink_to(self.ws / "a.md")
        code, j = self.live.json("api/zipdeps?path=app")
        got = {d["target"]: d["file"] for d in j["deps"]}
        self.assertEqual(got, {"shared/lib.js": "index.html", "shared/data.csv": "sub/run.py", str(self.ws): "sub/run.py", "a.md": "link.md"})   # a missing one and ~/.x are not
        code, h, body = self.live.call("api/zip?path=app")
        self.assertEqual(code, 409)
        self.assertEqual(len(json.loads(body)["deps"]), 4)
        self.assertEqual(self.live.call("api/zip?path=app&force=1")[0], 200)
        (app / "aether.json").unlink()   # no longer an app: a plain folder
        self.assertEqual(self.live.json("api/zipdeps?path=app")[1], {"deps": []})
        self.assertEqual(self.live.call("api/zip?path=app")[0], 200)

    def test_zip_without_past_data(self):
        """history=0 on an app with "history": its past data is left out (an empty folder stays) and so are venvs, and the
        check looks only at what that zip holds. Without history=0 nothing changes; a "history" path out of the folder breaks the manifest."""
        import zipfile
        app, out = self.ws / "lab", self.ws / "other"
        for d in ("runs/r1", "venv/bin", "tools", "sim/experiments/e1"):
            (app / d).mkdir(parents=True)
        out.mkdir()
        (out / "old.json").write_text("x")
        (app / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": "lab", "label": "L", "entry": "index.html", "history": ["runs", "./sim/experiments/", "log.md"]}))
        (app / "index.html").write_text("<p>lab</p>")
        (app / "tools/go.py").write_text("print(1)")
        (app / "log.md").write_text("past")
        (app / "runs/r1/train.py").write_text(f'DATA = "{out}/old.json"\n')   # past data pointing out: only it would warn
        (app / "sim/experiments/e1/check.py").write_text(f'DATA = "{out}/old.json"\n')
        (app / "venv/pyvenv.cfg").write_text("home = /x")
        (app / "venv/bin/python").write_text("x")
        self.assertEqual(self.live.json("api/files?path=")[1]["items"][[i["name"] for i in self.live.json("api/files?path=")[1]["items"]].index("lab")]["app"]["history"],
                         ["runs", "./sim/experiments/", "log.md"])
        self.assertEqual([d["target"] for d in self.live.json("api/zipdeps?path=lab")[1]["deps"]], ["other/old.json"])
        self.assertEqual(self.live.json("api/zipdeps?path=lab&history=0")[1], {"deps": []})
        self.assertEqual(self.live.call("api/zip?path=lab")[0], 409)
        code, h, body = self.live.call("api/zip?path=lab&history=0")
        self.assertEqual(code, 200)
        names = set(zipfile.ZipFile(io.BytesIO(body)).namelist())
        self.assertEqual(names, {"lab/", "lab/aether.json", "lab/index.html", "lab/tools/go.py", "lab/runs/", "lab/sim/experiments/"})
        names = set(zipfile.ZipFile(io.BytesIO(self.live.call("api/zip?path=lab&force=1")[2])).namelist())
        self.assertTrue({"lab/runs/r1/train.py", "lab/log.md", "lab/sim/experiments/e1/check.py"} <= names)
        self.assertNotIn("lab/venv/pyvenv.cfg", names)
        (app / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": "lab", "label": "L", "entry": "index.html", "history": ["../other"]}))
        self.assertIn("other/old.json", [d["target"] for d in self.live.json("api/zipdeps?path=lab&history=0")[1]["deps"]])   # a broken manifest: nothing is left out
        self.assertNotIn("app", [i for i in self.live.json("api/files?path=")[1]["items"] if i["name"] == "lab"][0])

    def test_chunked_retry_and_abort(self):
        """Chunked upload survives dropped pieces and lost responses, reports received offset, cleans aborted temps and stale ones."""
        import time
        stale = self.ws / ".old.zip.deadbeef12.aether-upload"
        stale.write_bytes(b"stale")
        old_t = time.time() - files.UPLOAD_STALE - 60
        os.utime(stale, (old_t, old_t))

        uid = "abc123456789"
        q = f"api/upload?path=&name=big.bin&id={uid}&offset=0&total=10"
        h = {"Content-Type": "application/octet-stream", "X-Aether": "1"}
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.live.port}/{q}", b"hello", h), timeout=10) as r:
            self.assertEqual((r.status, json.loads(r.read())), (200, {"received": 5}))
        self.assertFalse(stale.exists())   # swept on new chunked upload start
        self.assertEqual(self.live.json(f"api/upload?path=&name=big.bin&id={uid}"), (200, {"received": 5}))
        # Idempotent retry of piece 0 (lost 200 response)
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.live.port}/{q}", b"hello", h), timeout=10) as r:
            self.assertEqual((r.status, json.loads(r.read())), (200, {"received": 5}))
        # Mid-piece drop on piece 1 preserves piece 0 bytes instead of deleting or corrupting the temp file
        with self.assertRaises(ValueError):
            files.upload(self.ws, "", "big.bin", io.BytesIO(b"wo"), 5, part=(uid, 5, 10))
        self.assertEqual(self.live.json(f"api/upload?path=&name=big.bin&id={uid}"), (200, {"received": 5}))
        q2 = f"api/upload?path=&name=big.bin&id={uid}&offset=5&total=10"
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.live.port}/{q2}", b"world", h), timeout=10) as r:
            self.assertEqual((r.status, json.loads(r.read())), (200, {"path": "big.bin"}))
        self.assertEqual((self.ws / "big.bin").read_bytes(), b"helloworld")
        self.assertEqual(self.live.json(f"api/upload?path=&name=big.bin&id={uid}"), (200, {"received": 0}))

        # Abort removes unfinished temp file immediately
        uid2 = "abort1234567"
        qa = f"api/upload?path=&name=aborted.bin&id={uid2}&offset=0&total=10"
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.live.port}/{qa}", b"12345", h), timeout=10) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual(self.live.json(f"api/upload/abort?path=&name=aborted.bin&id={uid2}", {}), (200, {"aborted": True}))
        self.assertEqual(self.live.json(f"api/upload?path=&name=aborted.bin&id={uid2}"), (200, {"received": 0}))
        self.assertEqual(sorted(p.name for p in self.ws.iterdir() if "aether-upload" in p.name), [])

    def test_head_and_capped_open_range(self):
        """HEAD /files/ reports size without body, and open-ended Range (bytes=start-) caps at 8 MiB so relays keep streaming."""
        size = (9 << 20) + 123
        with (self.ws / "big.mp4").open("wb") as f:
            f.truncate(size)
        url = f"http://127.0.0.1:{self.live.port}/files/big.mp4"
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers["Content-Length"], str(size))
            self.assertEqual(r.headers["Accept-Ranges"], "bytes")
            self.assertEqual(r.read(), b"")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-"}), timeout=10) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.headers["Content-Range"], f"bytes 0-{(8 << 20) - 1}/{size}")
            self.assertEqual(len(r.read()), 8 << 20)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={8 << 20}-"}), timeout=10) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.headers["Content-Range"], f"bytes {8 << 20}-{size - 1}/{size}")
            self.assertEqual(len(r.read()), size - (8 << 20))

    def test_mkdir(self):
        """POST /api/mkdir makes a new folder inside the workspace and refuses taken or unsafe names."""
        self.assertEqual(self.live.json("api/mkdir", {"path": "", "name": "docs"}), (200, {"path": "docs"}))
        self.assertTrue((self.ws / "docs").is_dir())
        self.assertEqual(self.live.json("api/mkdir", {"path": "docs", "name": "2026 資料"}), (200, {"path": "docs/2026 資料"}))
        self.assertTrue((self.ws / "docs/2026 資料").is_dir())
        self.assertEqual(self.live.json("api/mkdir", {"path": "", "name": "docs"})[0], 400)
        self.assertEqual(self.live.json("api/mkdir", {"path": "", "name": "a.md"})[0], 400)
        for p, n, code in (("..", "x", 403), ("missing", "x", 404), ("", "", 400), ("", "..", 400), ("", "a/b", 400), ("", ".git", 400)):
            self.assertEqual(self.live.json("api/mkdir", {"path": p, "name": n})[0], code, (p, n))


class Install(unittest.TestCase):
    """pip install aether-rsi: the shell ships inside the package; the workspace is set in the page (or --workspace), never your home."""

    def test_static_is_package_data(self):
        text = (REPO / "pyproject.toml").read_text()
        self.assertIn('aether = ["static/*", "fallback/*/*/*", "sample_project/*", "sample_project/**/*"]', text)
        self.assertFalse([p for p in (REPO / "aether/static").iterdir() if p.is_dir()])  # static/* is not recursive
        spare = [p for p in (REPO / "aether/fallback").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        self.assertTrue(spare)
        self.assertTrue(all(len(p.relative_to(REPO / "aether/fallback").parts) == 3 for p in spare))   # fallback/<group>/<agent>/<file>: what the glob ships

    def test_workspace_default(self):
        from aether import __main__ as m
        old = os.environ.pop("AETHER_WORKSPACE", None)
        try:
            self.assertEqual(m.default_workspace(), "")   # neither the clone's projects/ nor the current folder: the page asks
            os.environ["AETHER_WORKSPACE"] = "/w"
            self.assertEqual(m.default_workspace(), "/w")
        finally:
            os.environ.pop("AETHER_WORKSPACE", None)
            if old is not None:
                os.environ["AETHER_WORKSPACE"] = old

    def test_refuses_home(self):
        from aether import __main__ as m
        self.assertEqual(m.main(["--workspace", str(Path.home()), "--port", "0"]), 2)


class Approval(unittest.TestCase):
    """POST /api/approval sets Gemini CLI's approval mode in settings.json env, only from a person's browser page."""
    PAGE = {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1"}

    def setUp(self):
        self.was = os.environ.get("AETHER_SETTINGS")
        self.sfile = Path(tempfile.mkdtemp()) / "settings.json"
        os.environ["AETHER_SETTINGS"] = str(self.sfile)
        self.live = Live(str(Path(tempfile.mkdtemp()).resolve()))

    def tearDown(self):
        self.live.close()
        if self.was is None:
            os.environ.pop("AETHER_SETTINGS", None)
        else:
            os.environ["AETHER_SETTINGS"] = self.was

    def test_approval_mode_browser_only_and_persists(self):
        self.assertEqual(self.live.json("api/info")[1]["gemini_approval"], os.environ.get("AETHER_GEMINI_APPROVAL") or "auto_edit")
        # Non-browser or agent requests must be refused
        self.assertEqual(self.live.call("api/approval", {"mode": "yolo"})[0], 403)
        self.assertEqual(self.live.call("api/approval", {"mode": "yolo"}, {**self.PAGE, "Authorization": "Bearer t"})[0], 403)
        # Invalid mode is rejected
        self.assertEqual(self.live.call("api/approval", {"mode": "bad"}, self.PAGE)[0], 400)
        # Browser request persists yolo in settings.json and updates /api/info immediately
        self.assertEqual(self.live.json("api/approval", {"mode": "yolo"}, self.PAGE), (200, {"gemini_approval": "yolo"}))
        self.assertEqual(self.live.json("api/info")[1]["gemini_approval"], "yolo")
        self.assertEqual(json.loads(self.sfile.read_text(encoding="utf-8"))["env"]["AETHER_GEMINI_APPROVAL"], "yolo")

    def test_modal_has_auto_button(self):
        html = (REPO / "aether/static/index.html").read_text(encoding="utf-8")
        js = (REPO / "aether/static/core.js").read_text(encoding="utf-8")
        self.assertIn('id="permauto"', html)
        self.assertIn('api/approval', js)
        self.assertIn('#permauto', js)


if __name__ == "__main__":
    unittest.main()
