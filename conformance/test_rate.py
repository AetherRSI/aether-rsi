"""👍/👎 on a reply (2026-11-14): jobs.rating, POST /api/jobs/<id>/rate, GET /api/jobs/<id>, AETHER_JOB for the agent."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from .helpers import Live, samples

SAMPLES = samples()


class Store(unittest.TestCase):
    def test_an_old_store_gets_the_column_and_keeps_its_jobs(self):
        from aether.store import Store
        db = Path(tempfile.mkdtemp()) / "old.db"
        with sqlite3.connect(db) as c:
            c.execute("create table jobs (id text primary key, task text not null, text text not null, prompt text not null, agent text not null,"
                      " state text not null default 'queued', lines text not null default '[]', reply text not null default '', error text not null default '',"
                      " cost real, ts real not null, started real, ended real)")
            c.execute("insert into jobs (id, task, text, prompt, agent, state, ts) values ('j1', 't1', 'x', 'x', 'echo-agent', 'done', 1)")
        s = Store(db)
        self.assertEqual(s.job("j1")["rating"], 0)
        self.assertEqual(s.rate("j1", 1)["rating"], 1)
        self.assertEqual(s.job("j1")["rating"], 1)
        self.assertEqual(s.rate("j1", 0)["rating"], 0)
        Store(db)   # opening it again does not add the column twice
        for bad in (2, "1", True, None):
            with self.assertRaises(ValueError):
                s.rate("j1", bad)
        with self.assertRaises(LookupError):
            s.rate("nope", 1)


@unittest.skipUnless(SAMPLES, "no sample project")
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = Live()

    @classmethod
    def tearDownClass(cls):
        cls.live.close()

    def test_rate_a_reply_and_read_it_back(self):
        _, r = self.live.json("api/send", {"text": "rate me", "agent": "echo-agent"})
        j = self.live.wait_job(r["job"])
        self.assertEqual(j["state"], "done")
        self.assertEqual(j["rating"], 0)
        code, one = self.live.json(f"api/jobs/{j['id']}")
        self.assertEqual((code, one["rating"], one["state"]), (200, 0, "done"))
        person = {"Origin": f"http://127.0.0.1:{self.live.port}", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.live.json(f"api/jobs/{j['id']}/rate", {"rating": -1}, person), (200, {"id": j["id"], "rating": -1}))
        self.assertEqual(self.live.json(f"api/jobs/{j['id']}")[1]["rating"], -1)
        self.assertEqual(self.live.json(f"api/jobs?task={r['task']['id']}")[1]["jobs"][-1]["rating"], -1)
        self.assertEqual(self.live.json(f"api/jobs/{j['id']}/rate", {"rating": 0}, person)[1]["rating"], 0)
        self.assertEqual(self.live.json(f"api/jobs/{j['id']}/rate", {"rating": 5}, person)[0], 400)
        self.assertEqual(self.live.call(f"api/jobs/{j['id']}/rate", {"rating": 1}, {"X-Aether": ""})[0], 403)
        self.assertEqual(self.live.call(f"api/jobs/{j['id']}/rate", {"rating": 1})[0], 403)   # no Sec-Fetch-Site/Origin (non-browser / agent)
        self.assertEqual(self.live.call(f"api/jobs/{j['id']}/rate", {"rating": 1}, {**person, "Authorization": "Bearer tok"})[0], 403)
        self.assertEqual(self.live.json("api/jobs/nope/rate", {"rating": 1}, person)[0], 404)
        self.assertEqual(self.live.json("api/jobs/nope")[0], 404)


class Env(unittest.TestCase):
    def test_the_agent_hears_its_job_and_task(self):
        from aether import runner
        src = Path(runner.__file__).read_text(encoding="utf-8")
        self.assertIn('"AETHER_JOB": jid', src)
        self.assertIn('"AETHER_TASK": job["task"]', src)


if __name__ == "__main__":
    unittest.main()
