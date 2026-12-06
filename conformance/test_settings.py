"""settings.json: extension folders read whatever the workspace, and the Vertex credentials handed to agents as env.
⚙ Settings: Git repositories as extensions (private ones with a token), agents and previews turned off, one agent with several settings."""

import base64
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from conformance.helpers import Live
from aether import settings

ENV_AGENT = '''import json, os, sys
start = json.loads(sys.stdin.readline())
print(json.dumps({"done": True, "reply": json.dumps({k: os.environ.get(k) for k in start["prompt"].split()})}), flush=True)
'''


def agent_folder(root: Path, aid: str, **more) -> Path:
    d = root / "agent" / aid
    d.mkdir(parents=True)
    (d / "agent.py").write_text(ENV_AGENT)
    (d / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "agent", "id": aid, "label": aid,
                                               "command": ["{python}", "{dir}/agent.py"], "guard": True, **more}))
    return root


class Parse(unittest.TestCase):
    def test_vertex_becomes_env_and_env_wins(self):
        key = Path(tempfile.mkdtemp()) / "key.json"
        key.write_text("{}")
        s, bad = settings.parse({"vertex": {"credentials": str(key), "project": "p1", "region": "global"}, "env": {"CLOUD_ML_REGION": "us-east5"}})
        self.assertEqual(bad, [])
        self.assertEqual(s["env"]["GOOGLE_APPLICATION_CREDENTIALS"], str(key))
        self.assertEqual((s["env"]["ANTHROPIC_VERTEX_PROJECT_ID"], s["env"]["GOOGLE_CLOUD_PROJECT"]), ("p1", "p1"))
        self.assertEqual((s["env"]["CLAUDE_CODE_USE_VERTEX"], s["env"]["GOOGLE_GENAI_USE_VERTEXAI"]), ("1", "true"))
        self.assertEqual((s["env"]["CLOUD_ML_REGION"], s["env"]["GOOGLE_CLOUD_LOCATION"]), ("us-east5", "global"))   # env beats vertex

    def test_bad_entries_are_skipped_and_named(self):
        ok = Path(tempfile.mkdtemp())
        s, bad = settings.parse({"extensions": [str(ok), "relative/x", "/no/such/folder", 3],
                                 "vertex": {"credentials": "/no/such/key.json", "project": 1}, "env": {"A": 1}})
        self.assertEqual(s["extensions"], [ok.resolve()])
        self.assertNotIn("GOOGLE_APPLICATION_CREDENTIALS", s["env"])   # a missing key file is never handed on
        self.assertEqual(len(bad), 6, bad)

    def test_repositories_agents_and_previews(self):
        s, bad = settings.parse({"extensions": ["https://github.com/a/tools.git#dev", {"repo": "git@github.com:b/tools.git", "path": "ext", "token_env": "GH_TOKEN"}],
                                 "agents": {"x": {"off": True, "env": {"M": "1", "AETHER_SECRETS": "no"}, "variants": [{"id": "fast", "label": "Fast", "env": {"M": "2"}}, {"id": "fast"}, {"label": "no id"}]}},
                                 "previews": {"md-preview": {"off": True}}}, data_dir=Path(tempfile.mkdtemp()))
        self.assertEqual([(r["name"], r.get("branch"), r.get("path")) for r in s["repos"]], [("a-tools", "dev", None), ("b-tools", None, "ext")])   # two owners' "tools": two folders
        self.assertEqual(s["extensions"], [])   # not cloned yet: nothing to read, and no error (the clone runs beside the requests)
        self.assertEqual(s["agents"]["x"]["env"], {"M": "1"})   # the core's own names are not an agent's to set
        self.assertEqual([v["id"] for v in s["agents"]["x"]["variants"]], ["fast"])
        self.assertTrue(s["previews"]["md-preview"]["off"])
        self.assertTrue(any("AETHER_SECRETS belong to the core" in b for b in bad), bad)
        self.assertEqual(sum("variants: each must be" in b for b in bad), 2, bad)

    def test_a_token_goes_in_a_header_of_this_command_only(self):
        tok = Path(tempfile.mkdtemp()) / "gh.token"
        tok.write_text("s3cret\n")
        env = settings.git_env({"url": "https://github.com/a/b.git", "token_file": str(tok)}, {})
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual((env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]), ("http.extraHeader", "Authorization: Basic " + base64.b64encode(b"x-access-token:s3cret").decode()))
        self.assertNotIn("GIT_CONFIG_COUNT", settings.git_env({"url": "git@github.com:a/b.git", "token_file": str(tok)}, {}))   # ssh: the machine's keys
        with self.assertRaisesRegex(ValueError, "NO_SUCH_TOKEN is not set"):
            settings.git_env({"url": "https://h/a/b.git", "token_env": "NO_SUCH_TOKEN"}, {})

    def test_a_refused_github_sign_in_says_what_to_do(self):
        spec = {"url": "https://github.com/someone/private-repo", "github": "someone"}
        hint = settings.refused_hint(spec, "fatal: unable to access 'https://github.com/someone/private-repo/': The requested URL returned error: 403")
        self.assertIn("@someone", hint)
        self.assertIn("AetherRSI GitHub App", hint)
        self.assertIn("someone", hint.split("access to", 1)[1])
        self.assertEqual(settings.refused_hint({"url": spec["url"]}, "returned error: 403"), "")   # no sign-in: git's own line
        self.assertEqual(settings.refused_hint(spec, "fatal: could not resolve host"), "")

    def test_no_file_is_no_settings(self):
        self.assertEqual(settings.Settings(Path(tempfile.mkdtemp()) / "settings.json").get(), (settings.parse({})[0], []))


class InTheCore(unittest.TestCase):
    def setUp(self):
        self.was = os.environ["AETHER_SETTINGS"]
        self.file = Path(tempfile.mkdtemp()) / "settings.json"
        os.environ["AETHER_SETTINGS"] = str(self.file)
        self.shared = agent_folder(Path(tempfile.mkdtemp()), "env-agent")
        self.key = Path(tempfile.mkdtemp()) / "key.json"
        self.key.write_text("{}")

    def tearDown(self):
        os.environ["AETHER_SETTINGS"] = self.was

    def write(self, obj):
        self.file.write_text(json.dumps(obj))
        t = time.time() + 1
        os.utime(self.file, (t, t))   # a new mtime even within the same clock tick

    def test_extensions_follow_every_workspace_and_vertex_reaches_the_agent(self):
        self.write({"extensions": [str(self.shared)], "vertex": {"credentials": str(self.key), "project": "p1", "region": "global"}})
        live = Live(Path(tempfile.mkdtemp()))   # a workspace with no extensions/ of its own
        try:
            info = live.json("api/info")[1]
            self.assertEqual(info["settings"], str(self.file))
            self.assertIn("env-agent", [a["id"] for a in info["agents"]])
            _, r = live.json("api/send", {"text": "GOOGLE_APPLICATION_CREDENTIALS CLAUDE_CODE_USE_VERTEX ANTHROPIC_VERTEX_PROJECT_ID", "agent": "env-agent"})
            env = json.loads(live.wait_job(r["job"])["reply"])
            self.assertEqual(env, {"GOOGLE_APPLICATION_CREDENTIALS": str(self.key), "CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_PROJECT_ID": "p1"})
            self.write({"extensions": ["/no/such/folder"]})   # edited while running: read again, no restart
            info = live.json("api/info")[1]
            self.assertNotIn("env-agent", [a["id"] for a in info["agents"]])
            self.assertTrue(any("settings.json: extensions: no such folder" in e for e in info["errors"]), info["errors"])
        finally:
            live.close()

    def test_the_workspace_folder_listed_again_does_not_clash(self):
        ws = Path(tempfile.mkdtemp())
        agent_folder(ws / "extensions", "env-agent")
        self.write({"extensions": [str(ws / "extensions")]})
        live = Live(ws)
        try:
            info = live.json("api/info")[1]
            self.assertEqual([a["id"] for a in info["agents"] if a["id"] == "env-agent"], ["env-agent"])
            self.assertEqual(info["errors"], [])
        finally:
            live.close()

    def test_one_agent_several_settings(self):
        agent_folder(self.shared, "multi", variants=[{"id": "lite", "label": "Lite", "env": {"MODEL": "m-lite"}}, {"id": "pro", "label": "Pro", "env": {"MODEL": "m-pro"}}])
        self.write({"extensions": [str(self.shared)], "agents": {"multi": {"env": {"EFFORT": "high"}, "variants": [{"id": "pro", "label": "Pro (mine)", "env": {"MODEL": "m-pro2"}}, {"id": "max", "label": "Max", "env": {"MODEL": "m-max"}}]}}})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            a = next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "multi")
            self.assertEqual(a["variants"], [{"id": "lite", "label": "Lite"}, {"id": "pro", "label": "Pro (mine)"}, {"id": "max", "label": "Max"}])   # this machine's win, then its own
            self.assertEqual(a["variant"], "")
            ask = lambda **b: json.loads(live.wait_job(live.json("api/send", {"text": "MODEL EFFORT", "agent": "multi", **b})[1]["job"])["reply"])
            self.assertEqual(ask(), {"MODEL": None, "EFFORT": "high"})   # the agent as it is, plus its own env
            self.assertEqual(ask(variant="lite"), {"MODEL": "m-lite", "EFFORT": "high"})
            self.assertEqual(live.json("api/config", {"variant": {"agent": "multi", "variant": "max"}})[0], 200)   # picked under Send ▾
            self.assertEqual(next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "multi")["variant"], "max")
            self.assertEqual(ask(), {"MODEL": "m-max", "EFFORT": "high"})
            j = live.json("api/send", {"text": "MODEL", "agent": "multi"})[1]["job"]
            self.assertEqual(live.srv.core.store.job(j)["variant"], "max")   # kept with the job: picking another later does not change it
            code, r = live.json("api/send", {"text": "x", "agent": "multi", "variant": "nope"})
            self.assertEqual(code, 400, r)
            self.assertEqual(live.json("api/config", {"variant": {"agent": "multi", "variant": "nope"}})[0], 400)
        finally:
            live.close()

    def test_a_default_variant_runs_when_nothing_is_picked(self):
        agent_folder(self.shared, "menu", variants=[{"id": "auto", "label": "Auto", "default": True, "env": {"PREF": "balanced"}},
                                                   {"id": "fast", "label": "Fast", "env": {"PREF": "speed"}}, {"id": "two", "label": "Two", "default": True}])
        self.write({"extensions": [str(self.shared)]})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            a = next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "menu")
            self.assertEqual([v.get("default", False) for v in a["variants"]], [True, False, False])   # one default only: the first
            self.assertEqual(a["variant"], "auto")
            j = live.json("api/send", {"text": "PREF", "agent": "menu"})[1]["job"]
            self.assertEqual(json.loads(live.wait_job(j)["reply"]), {"PREF": "balanced"})
            self.assertEqual(live.srv.core.store.job(j)["variant"], "auto")
            live.json("api/config", {"variant": {"agent": "menu", "variant": "fast"}})
            self.assertEqual(json.loads(live.wait_job(live.json("api/send", {"text": "PREF", "agent": "menu"})[1]["job"])["reply"]), {"PREF": "speed"})
        finally:
            live.close()

    def test_axes_cross_into_variants(self):
        axes = [{"id": "model", "label": "Model", "default": "b", "options": [{"id": "a", "label": "A", "env": {"M": "a"}}, {"id": "b", "label": "B", "env": {"M": "b"}}]},
                {"id": "effort", "label": "Effort", "default": "high", "options": [{"id": "low", "env": {"E": "low"}}, {"id": "high", "env": {"E": "high"}}]}]
        agent_folder(self.shared, "crossed", axes=axes)
        self.write({"extensions": [str(self.shared)]})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            a = next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "crossed")
            self.assertEqual([x["id"] for x in a["axes"]], ["model", "effort"])
            self.assertEqual([v["id"] for v in a["variants"]], ["a.low", "a.high", "b.low", "b.high"])
            self.assertEqual((a["variant"], a["variants"][1]["label"]), ("b.high", "A · high"))   # the axes' defaults
            ask = lambda **b: json.loads(live.wait_job(live.json("api/send", {"text": "M E", "agent": "crossed", **b})[1]["job"])["reply"])
            self.assertEqual(ask(), {"M": "b", "E": "high"})
            self.assertEqual(ask(variant="a.low"), {"M": "a", "E": "low"})
            self.assertEqual(settings.axes_of([{"id": "x", "options": [{"id": "a.b"}]}], bad := [])[0], [])   # no "." in an option
            self.assertTrue(bad)
        finally:
            live.close()
        m, bad = __import__("aether.extensions", fromlist=["check"]).check(agent_folder(Path(tempfile.mkdtemp()), "both", axes=axes, variants=[{"id": "x"}]) / "agent" / "both")
        self.assertIn("variants or axes, not both", bad)

    def test_a_pick_has_its_mark(self):   # icon (a Material name) or mark (up to 2 characters): what Send shows for the setting picked
        agent_folder(self.shared, "marked", variants=[{"id": "fast", "label": "Fast", "icon": "Speed"}, {"id": "neon", "mark": "Ne"},
                                                     {"id": "bad", "icon": "not an icon", "mark": "too long"}])
        agent_folder(self.shared, "crossed", axes=[{"id": "model", "options": [{"id": "neon", "mark": "Ne", "env": {"M": "n"}}, {"id": "plain"}]},
                                                   {"id": "effort", "options": [{"id": "low", "icon": "SignalCellular1Bar"}]}])
        self.write({"extensions": [str(self.shared)]})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            agents = {a["id"]: a for a in live.json("api/info")[1]["agents"]}
            self.assertEqual([{k: v[k] for k in ("icon", "mark") if k in v} for v in agents["marked"]["variants"]], [{"icon": "Speed"}, {"mark": "Ne"}, {}])
            self.assertEqual([x["options"] for x in agents["crossed"]["axes"]],
                             [[{"id": "neon", "label": "neon", "mark": "Ne"}, {"id": "plain", "label": "plain"}], [{"id": "low", "label": "low", "icon": "SignalCellular1Bar"}]])   # no env to the shell
        finally:
            live.close()

    def test_settings_page_turns_off_and_adds_a_repository(self):
        src = Path(tempfile.mkdtemp()) / "src"
        agent_folder(src / "extensions", "from-git")
        run = lambda *a, cwd=src: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", "-b", "main"); run("add", "."); run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
        bare = Path(tempfile.mkdtemp()) / "shared.git"
        run("clone", "-q", "--bare", str(src), str(bare), cwd=src.parent)
        self.write({"extensions": [str(self.shared)]})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            core = live.srv.core
            code, r = live.json("api/settings", {"extensions": []})
            self.assertEqual(code, 403, r)   # only the page in a person's browser
            core.set_settings({"agent": {"id": "env-agent", "off": True}})
            a = next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "env-agent")
            self.assertTrue(a["off"] and a["disabled"])
            self.assertEqual(live.json("api/send", {"text": "x", "agent": "env-agent"})[0], 400)
            core.set_settings({"agent": {"id": "env-agent", "off": False}})
            self.assertFalse(next(a for a in live.json("api/info")[1]["agents"] if a["id"] == "env-agent")["off"])
            self.assertEqual(json.loads(self.file.read_text()).get("agents"), None)   # nothing left to say: the key goes
            with self.assertRaisesRegex(ValueError, "no such folder"):
                core.set_settings({"extensions": ["/no/such/folder"]})
            core.set_settings({"extensions": [str(self.shared), str(bare)]})
            for _ in range(100):
                st = core.settings_form()["extensions"][1]
                if st["state"] != "syncing":
                    break
                time.sleep(0.1)
            self.assertEqual((st["state"], st["message"]), ("ok", ""), st)
            self.assertIn("from-git", [a["id"] for a in live.json("api/info")[1]["agents"]])
            agent_folder(src / "extensions", "later")   # the shared repository moves on: Sync pulls it
            run("add", "."); run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "two"); run("push", "-q", str(bare), "main")
            self.assertEqual(core.sync_repos(wait=True)[next(iter(core.repo_state))]["message"], "")
            self.assertIn("later", [a["id"] for a in live.json("api/info")[1]["agents"]])
        finally:
            live.close()

    def test_locked_core_protects_the_file(self):
        self.write({})
        live = Live(Path(tempfile.mkdtemp()))
        try:
            self.assertIn(str(self.file.resolve()), live.srv.core.runner.protect)
        finally:
            live.close()


class Push(unittest.TestCase):
    """⚙ › Push: what changed in a repository's clone goes back to it; commits made here survive a Sync; a conflict pulls nothing."""

    def setUp(self):
        self.was = {k: os.environ.get(k) for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
        os.environ.update({k: "t@t" if k.endswith("EMAIL") else "t" for k in self.was})
        top = Path(tempfile.mkdtemp())
        self.other, self.bare, self.repos = top / "other", top / "shared.git", top / "data" / "repos"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True, capture_output=True)
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.other)], check=True, capture_output=True)
        self.commit(self.other, "a.txt", "one\n")
        self.spec = settings.repo_spec(str(self.bare))
        self.assertEqual(settings.sync_repo(self.spec, self.repos), "")
        self.clone = self.repos / self.spec["name"]

    def tearDown(self):
        for k, v in self.was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def git(self, cwd, *a):
        return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout

    def commit(self, cwd, name, text, push=True):
        (cwd / name).write_text(text)
        self.git(cwd, "add", "."); self.git(cwd, "commit", "-qm", name)
        if push:
            self.git(cwd, "push", "-q", "origin", "HEAD:main")

    def test_push_commits_and_sends(self):
        st = settings.repo_status(self.spec, self.repos)
        self.assertEqual((st["branch"], st["upstream"], st["ahead"], st["changed"]), ("main", "origin/main", 0, []))
        (self.clone / "a.txt").write_text("two\n")
        (self.clone / "new dir").mkdir(); (self.clone / "new dir" / "b.txt").write_text("b\n")
        self.assertEqual(sorted(settings.repo_status(self.spec, self.repos)["changed"]), ["a.txt", "new dir/b.txt"])
        with self.assertRaisesRegex(ValueError, "commit message"):
            settings.push_repo(self.spec, self.repos)
        self.assertEqual(settings.push_repo(self.spec, self.repos, message="from here"), {"committed": 2, "pushed": 1})
        self.assertEqual(self.git(self.bare, "log", "-1", "--format=%s", "main").strip(), "from here")
        st = settings.repo_status(self.spec, self.repos)
        self.assertEqual((st["ahead"], st["changed"]), (0, []))
        self.assertEqual(settings.push_repo(self.spec, self.repos), {"committed": 0, "pushed": 0})

    def test_sync_keeps_commits_made_here_and_push_waits_for_it(self):
        self.commit(self.clone, "mine.txt", "mine\n", push=False)
        self.git(self.other, "pull", "-q"); self.commit(self.other, "theirs.txt", "theirs\n")
        with self.assertRaisesRegex(ValueError, "Sync first"):
            settings.push_repo(self.spec, self.repos)
        self.assertEqual(settings.sync_repo(self.spec, self.repos), "")
        self.assertTrue((self.clone / "theirs.txt").is_file() and (self.clone / "mine.txt").is_file())
        self.assertEqual(settings.repo_status(self.spec, self.repos)["ahead"], 1)
        self.assertEqual(settings.push_repo(self.spec, self.repos)["pushed"], 1)

    def test_an_empty_repository_syncs_and_its_first_push_makes_the_branch(self):
        empty = self.bare.parent / "empty.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(empty)], check=True, capture_output=True)
        spec = settings.repo_spec("file://" + str(empty))   # file://: a real shallow clone, as from GitHub (a plain path is not shallow)
        self.assertEqual(settings.sync_repo(spec, self.repos), "")   # clone
        self.assertEqual(settings.sync_repo(spec, self.repos), "")   # pull: nothing there yet, not a failure
        (self.repos / spec["name"] / "a.txt").write_text("a\n")
        self.assertEqual(settings.push_repo(spec, self.repos, message="first"), {"committed": 1, "pushed": 1})
        self.assertEqual(self.git(empty, "log", "-1", "--format=%s", "main").strip(), "first")
        self.assertEqual(settings.repo_status(spec, self.repos)["upstream"], "origin/main")   # tracked from now on
        self.assertEqual(settings.sync_repo(spec, self.repos), "")
        (self.repos / spec["name"] / "b.txt").write_text("b\n")
        self.assertEqual(settings.push_repo(spec, self.repos, message="second"), {"committed": 1, "pushed": 1})
        self.assertEqual(settings.repo_status(spec, self.repos)["ahead"], 0)

    def test_a_conflict_pulls_nothing(self):
        self.commit(self.clone, "a.txt", "mine\n", push=False)
        self.git(self.other, "pull", "-q"); self.commit(self.other, "a.txt", "theirs\n")
        self.assertIn("same lines", settings.sync_repo(self.spec, self.repos))
        self.assertFalse((self.clone / ".git" / "rebase-merge").exists())
        self.assertEqual(((self.clone / "a.txt").read_text(), settings.repo_status(self.spec, self.repos)["ahead"]), ("mine\n", 1))

    def test_the_badge_counts_what_the_repository_has_and_sync_clears_it(self):
        os.environ["AETHER_SETTINGS"], was = str(Path(tempfile.mkdtemp()) / "settings.json"), os.environ.get("AETHER_SETTINGS")
        Path(os.environ["AETHER_SETTINGS"]).write_text(json.dumps({"extensions": ["file://" + str(self.bare)]}))
        live = Live(Path(tempfile.mkdtemp()))
        try:
            core = live.srv.core
            core.sync_repos(wait=True)
            self.assertEqual(core.updates(), 0)
            self.git(self.other, "pull", "-q"); self.commit(self.other, "b.txt", "b\n"); self.commit(self.other, "c.txt", "c\n")
            self.assertEqual(core.updates(), 0)   # nothing is asked between checks
            self.assertEqual(live.json("api/settings/check", {})[0], 403)   # the page's, as Sync
            news = core.check_repos()
            name = next(iter(news))
            self.assertEqual((news[name]["behind"], news[name]["error"]), (2, ""))
            self.assertEqual(live.json("api/poll")[1]["updates"], 2)
            row = core.settings_form()["extensions"][0]
            self.assertEqual((row["git"]["behind"], row["checked"]["behind"]), (2, 2))
            self.assertFalse((core.data / "repos" / name / "b.txt").exists())   # a check pulls nothing
            core.sync_repos(wait=True)
            self.assertEqual(live.json("api/poll")[1]["updates"], 0)
            self.assertTrue((core.data / "repos" / name / "c.txt").exists())
        finally:
            live.close()
            if was is None:
                os.environ.pop("AETHER_SETTINGS", None)
            else:
                os.environ["AETHER_SETTINGS"] = was

    def test_the_out_badge_counts_what_waits_for_push(self):
        os.environ["AETHER_SETTINGS"], was = str(Path(tempfile.mkdtemp()) / "settings.json"), os.environ.get("AETHER_SETTINGS")
        Path(os.environ["AETHER_SETTINGS"]).write_text(json.dumps({"extensions": ["file://" + str(self.bare)]}))
        live = Live(Path(tempfile.mkdtemp()))
        try:
            core = live.srv.core
            core.sync_repos(wait=True)
            self.assertEqual(live.json("api/poll")[1]["ext_outgoing"], 0)
            clone = next((core.data / "repos").iterdir())
            fresh = lambda: (setattr(core, "_out", (0, 0.0)), core.ext_outgoing())[1]   # past the 30 s it keeps a count
            (clone / "x.txt").write_text("x\n")
            self.assertEqual(fresh(), 1)   # a clone with edits: 1
            self.git(clone, "add", "."); self.git(clone, "commit", "-qm", "x")
            self.assertEqual(fresh(), 1)   # one commit not pushed
            (clone / "y.txt").write_text("y\n")
            self.assertEqual(fresh(), 2)   # and edits again
            self.assertEqual(live.json("api/poll")[1]["ext_outgoing"], 2)
            core.push_repo({"name": clone.name, "message": "y"})
            self.assertEqual(live.json("api/poll")[1]["ext_outgoing"], 0)   # read again at once after a Push
        finally:
            live.close()
            if was is None:
                os.environ.pop("AETHER_SETTINGS", None)
            else:
                os.environ["AETHER_SETTINGS"] = was

    def test_only_the_page_pushes(self):
        os.environ["AETHER_SETTINGS"], was = str(Path(tempfile.mkdtemp()) / "settings.json"), os.environ.get("AETHER_SETTINGS")
        Path(os.environ["AETHER_SETTINGS"]).write_text(json.dumps({"extensions": [str(self.bare)]}))
        live = Live(Path(tempfile.mkdtemp()))
        try:
            core = live.srv.core
            self.assertEqual(live.json("api/settings/push", {"name": self.spec["name"]})[0], 403)
            core.sync_repos(wait=True)
            (core.data / "repos" / self.spec["name"] / "c.txt").write_text("c\n")
            row = core.settings_form()["extensions"][0]
            self.assertEqual(row["git"]["changed"], ["c.txt"])
            self.assertEqual(row["git"]["commit_message"], "Add c.txt")
            r = core.push_repo({"name": self.spec["name"], "message": "c"})
            self.assertEqual((r["pushed"], r["extensions"][0]["git"]["changed"]), (1, []))
            with self.assertRaisesRegex(ValueError, "no repository"):
                core.push_repo({"name": "nope"})
        finally:
            live.close()
            if was is None:
                os.environ.pop("AETHER_SETTINGS", None)
            else:
                os.environ["AETHER_SETTINGS"] = was

    def test_repo_status_suggests_commit_message(self):
        self.assertEqual(settings.repo_status(self.spec, self.repos)["commit_message"], "")
        (self.clone / "b.txt").write_text("b\n")
        self.assertEqual(settings.repo_status(self.spec, self.repos)["commit_message"], "Add b.txt")
        (self.clone / "a.txt").write_text("two\n")
        self.assertEqual(settings.repo_status(self.spec, self.repos)["commit_message"], "Update a.txt, b.txt")
        (self.clone / "b.txt").unlink()
        (self.clone / "a.txt").unlink()
        self.assertEqual(settings.repo_status(self.spec, self.repos)["commit_message"], "Remove a.txt")
        self.assertEqual(settings.suggest_commit_message([("update", f"ext/my-ext/f{i}.py") for i in range(4)]), "Update ext/my-ext (4 files)")
        self.assertEqual(settings.suggest_commit_message([("add", f"f{i}.txt") for i in range(5)]), "Add f0.txt, f1.txt and 3 more")

class Writable(unittest.TestCase):
    """Writable extension repositories live under <workspace>/extensions/<name> so apps show in Files and changes can be pushed."""

    def setUp(self):
        self.was = {k: os.environ.get(k) for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
        os.environ.update({k: "t@t" if k.endswith("EMAIL") else "t" for k in self.was})
        self.was_settings = os.environ.get("AETHER_SETTINGS")
        self.settings_file = Path(tempfile.mkdtemp()) / "settings.json"
        self.settings_file.write_text("{}")
        os.environ["AETHER_SETTINGS"] = str(self.settings_file)

    def tearDown(self):
        for k, v in self.was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self.was_settings is None:
            os.environ.pop("AETHER_SETTINGS", None)
        else:
            os.environ["AETHER_SETTINGS"] = self.was_settings

    def _make_bare_app_repo(self, app_id: str):
        top = Path(tempfile.mkdtemp())
        src, bare = top / "src", top / f"{app_id}.git"
        (src / "index.html").parent.mkdir(parents=True)
        (src / "index.html").write_text("<h1>ok</h1>")
        (src / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": app_id, "label": app_id, "entry": "index.html"}))
        run = lambda *a, cwd=src: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", "-b", "main")
        run("add", ".")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        run("clone", "-q", "--bare", str(src), str(bare), cwd=top)
        return bare

    def test_a_listed_repository_moves_between_read_only_and_writable(self):
        bare = self._make_bare_app_repo("moving-app")
        ws = Path(tempfile.mkdtemp())
        live = Live(ws)
        try:
            core = live.srv.core
            self.assertEqual(live.json("api/settings/place", {"name": "x", "writable": True})[0], 403)   # only the page in a browser
            core.set_settings({"extensions": [str(bare)]})   # read-only, as a bare URL string
            core.sync_repos(wait=True)
            name = settings.repo_spec(str(bare))["name"]
            ro = core.data / "repos" / name
            (ro / "local.txt").write_text("not pushed yet")
            r = core.set_place({"name": name, "writable": True})
            rw = ws / "extensions" / name
            self.assertTrue(r["moved"])
            self.assertFalse(ro.exists())
            self.assertEqual((rw / "local.txt").read_text(), "not pushed yet")   # the change went with it
            self.assertEqual(json.loads(self.settings_file.read_text())["extensions"], [{"repo": str(bare), "writable": True}])
            row = core.settings_form()["extensions"][0]
            self.assertEqual((row["writable"], Path(row["folder"]).resolve()), (True, rw.resolve()))
            self.assertEqual(core.set_place({"name": name, "writable": True})["moved"], False)   # already there
            self.assertTrue(core.set_place({"name": name, "writable": False})["moved"])
            self.assertTrue((ro / "local.txt").is_file())
            self.assertEqual(json.loads(self.settings_file.read_text())["extensions"], [{"repo": str(bare)}])
            rw.mkdir(parents=True)   # something else sits where it would go: nothing moves
            with self.assertRaisesRegex(ValueError, "there already"):
                core.set_place({"name": name, "writable": True})
            self.assertTrue(ro.is_dir())
            rw.rmdir()   # a clone of the same repository sits there already (cloned by hand): it is used as it is, nothing moves
            subprocess.run(["git", "clone", "-q", str(bare), str(rw)], check=True, capture_output=True)
            r = core.set_place({"name": name, "writable": True})
            self.assertEqual((r["moved"], r["adopted"]), (False, True))
            self.assertTrue((ro / "local.txt").is_file())   # the read-only clone stays (an agent may run from it)
            self.assertFalse((rw / "local.txt").exists())
            self.assertEqual(json.loads(self.settings_file.read_text())["extensions"], [{"repo": str(bare), "writable": True}])
            self.assertEqual(Path(core.settings_form()["extensions"][0]["folder"]).resolve(), rw.resolve())
            with self.assertRaisesRegex(ValueError, "no repository"):
                core.set_place({"name": "nope", "writable": True})
        finally:
            live.close()

    def test_writable_repo_clones_into_workspace_extensions_and_pushes(self):
        bare = self._make_bare_app_repo("my-app")
        ws = Path(tempfile.mkdtemp())
        live = Live(ws)
        try:
            core = live.srv.core
            with self.assertRaisesRegex(ValueError, "writable must be true or false"):
                core.set_settings({"extensions": [{"repo": str(bare), "writable": "yes"}]})
            core.set_settings({"extensions": [{"repo": str(bare), "writable": True}]})
            for _ in range(100):
                row = core.settings_form()["extensions"][0]
                if row["state"] != "syncing":
                    break
                time.sleep(0.05)
            self.assertEqual((row["state"], row["writable"]), ("ok", True))
            spec = settings.repo_spec({"repo": str(bare), "writable": True})
            clone = ws / "extensions" / spec["name"]
            self.assertTrue((clone / ".git").is_dir())
            self.assertFalse((core.data / "repos" / spec["name"]).exists())
            self.assertEqual(Path(row["folder"]).resolve(), clone.resolve())
            items = {i["name"]: i for i in live.json("api/files?path=extensions")[1]["items"]}
            self.assertEqual(items[spec["name"]]["app"]["id"], "my-app")
            (clone / "notes.txt").write_text("edited in workspace\n")
            row2 = core.settings_form()["extensions"][0]
            self.assertEqual(row2["git"]["changed"], ["notes.txt"])
            res = core.push_repo({"name": spec["name"], "message": "add notes"})
            self.assertEqual((res["pushed"], res["committed"]), (1, 1))
        finally:
            live.close()

    def test_writable_sub_extensions_do_not_duplicate_and_respect_trust(self):
        top = Path(tempfile.mkdtemp())
        src, bare = top / "src", top / "bundle.git"
        agent_folder(src, "bundle-agent")
        run = lambda *a, cwd=src: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", "-b", "main")
        run("add", ".")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        run("clone", "-q", "--bare", str(src), str(bare), cwd=top)
        ws = Path(tempfile.mkdtemp())
        live = Live(ws, trust=False)
        try:
            core = live.srv.core
            core.set_settings({"extensions": [{"repo": str(bare), "writable": True}]})
            for _ in range(100):
                if core.settings_form()["extensions"][0]["state"] != "syncing":
                    break
                time.sleep(0.05)
            ext = core.ext()
            self.assertNotIn("bundle-agent", ext["agent"])   # untrusted workspace cannot run commands from ws/extensions/
            self.assertTrue(any("not trusted" in e for e in ext["errors"]))
            core.set_trust(str(ws), True)
            ext2 = core.ext()
            self.assertIn("bundle-agent", ext2["agent"])
            self.assertFalse(any("already taken" in e for e in ext2["errors"]))
        finally:
            live.close()


if __name__ == "__main__":
    unittest.main()

