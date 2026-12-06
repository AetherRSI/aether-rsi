"""An extension conforms when `aether.extensions.check` finds no problems (same as `python3 -m aether check <folder>`)."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from conformance.helpers import NO_SAMPLES, SAMPLES, Live
from aether import extensions


def make(m: dict, files=("index.html",)) -> Path:
    d = Path(tempfile.mkdtemp()) / "x"
    d.mkdir()
    (d / "aether.json").write_text(json.dumps(m))
    for f in files:
        (d / f).write_text("")
    return d


OK = {"aether": "0.1", "kind": "preview", "id": "x", "label": "X", "match": [".x"], "entry": "index.html"}


@unittest.skipUnless(SAMPLES, NO_SAMPLES)
class Samples(unittest.TestCase):
    def test_every_sample_conforms(self):
        folders = [*sorted((SAMPLES / "extensions").glob("*/*/aether.json")), SAMPLES / "apps/hello-app/aether.json"]
        folders = [f.parent for f in folders]
        self.assertEqual([f.name for f in folders], ["echo-agent", "json-preview", "hello-app"])
        for f in folders[:-1]:
            self.assertEqual(json.loads((f / "aether.json").read_text())["kind"], f.parent.name, f)   # preview/x, agent/x
        for f in folders:
            m, bad = extensions.check(f)
            self.assertEqual(bad, [], f.name)


class Rules(unittest.TestCase):
    def bad(self, m, files=("index.html",)):
        return extensions.check(make(m, files))[1]

    def test_minimal_preview(self):
        self.assertEqual(self.bad(OK), [])

    def test_protocol_version(self):
        self.assertTrue(self.bad({**OK, "aether": "0.2"}))
        self.assertTrue(self.bad({**OK, "aether": "1.0"}))
        self.assertTrue(self.bad({**OK, "aether": None}))

    def test_kind_id_label(self):
        self.assertTrue(self.bad({**OK, "kind": "plugin"}))
        self.assertTrue(self.bad({**OK, "id": "Has Space"}))
        self.assertEqual(self.bad({**OK, "id": "ada.md-preview"}), [])   # author.name
        for bad in ("ada..x", "a.b.c", ".x", "x.", "Ada.x"):
            self.assertTrue(self.bad({**OK, "id": bad}), bad)
        self.assertTrue(self.bad({**OK, "label": ""}))

    def test_an_apps_log_and_an_agent_that_learns_from_ratings(self):
        app = {"aether": "0.1", "kind": "app", "id": "a", "label": "A", "entry": "index.html"}
        self.assertEqual(self.bad({**app, "log": "logs/index.json"}), [])   # need not exist yet: 📊 shows once it does
        for bad in ("../x.json", "/etc/hosts", "", 3):
            self.assertTrue(self.bad({**app, "log": bad}), bad)
        agent = {"aether": "0.1", "kind": "agent", "id": "a", "label": "A", "command": ["{python}", "{dir}/a.py"]}
        self.assertEqual(self.bad({**agent, "rate": True}), [])
        self.assertTrue(self.bad({**agent, "rate": "yes"}))

    def test_entry_stays_inside(self):
        self.assertTrue(self.bad({**OK, "entry": "../index.html"}))
        self.assertTrue(self.bad({**OK, "entry": "/etc/hosts"}))
        self.assertTrue(self.bad({**OK, "entry": "missing.html"}))

    def test_preview_match(self):
        self.assertTrue(self.bad({**OK, "match": "md"}))
        self.assertTrue(self.bad({**OK, "match": ["md"]}))
        self.assertEqual(self.bad({**OK, "match": ["*"]}), [])   # fallback for types no other preview takes
        self.assertTrue(self.bad({**OK, "binary": "yes"}))
        self.assertTrue(self.bad({**OK, "stream": "yes"}))
        self.assertEqual(self.bad({**OK, "stream": True}), [])
        self.assertTrue(self.bad({**OK, "match": ["md"]}))

    def test_agent(self):
        a = {"aether": "0.1", "kind": "agent", "id": "a", "label": "A", "command": ["{python}", "{dir}/a.py"], "inject": True, "guard": True}
        self.assertEqual(self.bad(a), [])
        self.assertTrue(self.bad({**a, "command": "python a.py"}))
        self.assertTrue(self.bad({**a, "inject": "yes"}))

    def test_agent_icon(self):
        """icon: an .svg / .png inside the folder; the UI gets it as a data: URL (no route into the agent's folder)."""
        a = {"aether": "0.1", "kind": "agent", "id": "a", "label": "A", "command": ["{python}", "{dir}/a.py"], "icon": "icon.svg"}
        self.assertEqual(self.bad(a, ("icon.svg",)), [])
        self.assertTrue(self.bad(a, ()))   # missing
        self.assertTrue(self.bad({**a, "icon": "../icon.svg"}, ("icon.svg",)))
        self.assertTrue(self.bad({**a, "icon": "a.py"}, ("a.py",)))   # not an image
        f = make(a, ("icon.svg",))
        (f / "icon.svg").write_text("<svg/>")
        self.assertEqual(extensions.icon_url({**a, "dir": str(f)}), "data:image/svg+xml;base64,PHN2Zy8+")
        self.assertEqual(extensions.icon_url({**a, "icon": None, "dir": str(f)}), "")
        (f / "icon.svg").write_bytes(b"x" * (extensions.ICON_MAX + 1))
        self.assertTrue(extensions.check(f)[1])   # too big

    def test_app_rules_file(self):
        a = {"aether": "0.1", "kind": "app", "id": "a", "label": "A", "entry": "index.html", "agent_rules": "AGENTS.md"}
        self.assertTrue(self.bad(a))
        self.assertEqual(self.bad(a, ("index.html", "AGENTS.md")), [])

    def test_app_ports(self):
        """ports: the loopback servers an app may fetch through the shell ―― a list of port numbers, nothing else."""
        a = {"aether": "0.1", "kind": "app", "id": "a", "label": "A", "entry": "index.html"}
        self.assertEqual(self.bad({**a, "ports": [8771, 8781]}, ("index.html",)), [])
        for ports in (8771, ["8771"], [0], [70000], [True], [8771.0]):
            self.assertTrue(self.bad({**a, "ports": ports}, ("index.html",)), ports)

    def test_app_run(self):
        """run: the page may start a task of its own on the person's click (aether.run) ―― true or false, nothing else."""
        a = {"aether": "0.1", "kind": "app", "id": "a", "label": "A", "entry": "index.html"}
        for run in (True, False):
            self.assertEqual(self.bad({**a, "run": run}, ("index.html",)), [], run)
        for run in ("true", 1, None):
            self.assertTrue(self.bad({**a, "run": run}, ("index.html",)), run)

    def test_app_served_by_a_program_on_this_machine(self):
        """An app may give url (a loopback server's page) instead of entry; nothing else, nothing outside this machine."""
        a = {"aether": "0.1", "kind": "app", "id": "live", "label": "Live"}
        for url in ("http://127.0.0.1:8770/", "http://localhost:3000/view?x=1", "http://[::1]:8080/", "https://127.0.0.1/"):
            self.assertEqual(self.bad({**a, "url": url}, ()), [], url)
        for url in ("https://example.com/", "http://10.0.0.5:8770/", "file:///etc/passwd", "javascript:alert(1)", "http://127.0.0.1.evil.com/", 8770):
            self.assertTrue(self.bad({**a, "url": url}, ()), url)
        self.assertTrue(self.bad(a, ()))   # neither entry nor url

    def test_the_tree_tells_the_shell_an_apps_url(self):
        from aether import files
        ws = Path(tempfile.mkdtemp()).resolve()   # the core hands listing a resolved workspace
        d = ws / "live"
        d.mkdir()
        (d / "aether.json").write_text(json.dumps({"aether": "0.1", "kind": "app", "id": "live", "label": "Live", "url": "http://127.0.0.1:8770/"}))
        item = next(i for i in files.listing(ws, "")["items"] if i["name"] == "live")
        self.assertEqual((item["app"]["url"], item["app"]["entry"]), ("http://127.0.0.1:8770/", ""))
        self.assertEqual(files.listing(ws, "live")["app"]["url"], "http://127.0.0.1:8770/")

    def test_locked_core_turns_off_agents_without_guard(self):
        a = make({"aether": "0.1", "kind": "agent", "id": "a", "label": "A", "command": ["x"]})
        self.assertIn("disabled", extensions.scan([a.parent], locked=True)["agent"]["a"])
        self.assertNotIn("disabled", extensions.scan([a.parent], locked=False)["agent"]["a"])

    def test_broken_extensions_are_reported_not_loaded(self):
        d = make({**OK, "aether": "9.9"})
        s = extensions.scan([d.parent], locked=True)
        self.assertEqual(s["preview"], {})
        self.assertEqual(len(s["errors"]), 1)

    def test_group_folders(self):
        """extensions/preview/<folder>/ and extensions/<any group>/<folder>/ load; a kind folder only holds that kind."""
        root = Path(tempfile.mkdtemp())
        for rel, m in (("preview/p", OK), ("ada/q", {**OK, "id": "ada.q"}), ("agent/wrong", {**OK, "id": "w"}),
                       ("flat", {**OK, "id": "flat"})):
            d = root / rel
            d.mkdir(parents=True)
            (d / "aether.json").write_text(json.dumps(m))
            (d / "index.html").write_text("")
        s = extensions.scan([root], locked=True)
        self.assertEqual(sorted(s["preview"]), ["ada.q", "flat", "x"])
        self.assertEqual(len(s["errors"]), 1)
        self.assertIn("agent/wrong", s["errors"][0])
        self.assertIn("agent/ folder", s["errors"][0])

    def test_editing_a_manifest_or_its_icon_rescans(self):
        """A manifest edited in place (an icon added to an agent) or its icon replaced changes the stamp ―― not only adding or removing folders."""
        root = Path(tempfile.mkdtemp())
        d = root / "agent" / "a"
        d.mkdir(parents=True)
        m = {"aether": "0.1", "kind": "agent", "id": "a", "label": "A", "command": ["x"]}
        (d / "aether.json").write_text(json.dumps(m))
        s0 = extensions.stamp([root])
        self.assertEqual(extensions.stamp([root]), s0)   # nothing changed
        (d / "icon.png").write_bytes(b"\x89PNG")
        s1 = extensions.stamp([root])
        self.assertNotEqual(s1, s0)
        os.utime(d / "aether.json", ns=(1, 1))   # the manifest written again (an "icon" line added)
        self.assertNotEqual(extensions.stamp([root]), s1)



AGENT = {"aether": "0.1", "kind": "agent", "id": "claude-code", "label": "Mine", "command": ["x"], "guard": True}


class Spare(unittest.TestCase):
    """aether/fallback/ fills only an id nobody else has, so a workspace without extensions/ still has claude-code (spec/custom.md §2)."""

    def test_the_shipped_spares_conform(self):
        from aether.server import SPARE
        for folder in (SPARE / "agent" / "claude-code", SPARE / "preview" / "text-preview"):
            self.assertEqual(extensions.check(folder)[1], [], folder)

    def test_a_bare_workspace_still_shows_files(self):
        ws = Path(tempfile.mkdtemp())
        (ws / "note.txt").write_text("hello spare")
        bare = Live(ws)
        try:
            info = bare.json("api/info")[1]
            self.assertIn(("text-preview", True), [(p["id"], p["spare"]) for p in info["previews"]])
            code, _, body = bare.call("x/text-preview/index.html")   # its page is served from the core's folder
            self.assertEqual(code, 200)
            self.assertIn(b"<script>", body)   # aether-sdk.js inlined (bundle)
        finally:
            bare.close()

    def test_fills_only_what_is_missing(self):
        spare = make(AGENT, ()).parent
        alone = extensions.scan([Path(tempfile.mkdtemp())], locked=True, spare=[spare])
        self.assertTrue(alone["agent"]["claude-code"]["spare"])
        mine = make({**AGENT, "label": "Workspace"}, ()).parent
        both = extensions.scan([mine], locked=True, spare=[spare])
        self.assertEqual(both["agent"]["claude-code"]["label"], "Workspace")   # the workspace wins
        self.assertNotIn("spare", both["agent"]["claude-code"])
        self.assertEqual(both["errors"], [])   # and the spare it shadows is not a clash

    def test_a_workspace_without_extensions_gets_it_but_prefers_its_own(self):
        bare = Live(Path(tempfile.mkdtemp()))
        try:
            info = bare.json("api/info")[1]
            self.assertEqual([(a["id"], a["spare"]) for a in info["agents"]], [("claude-code", True), ("gemini", True)])
            self.assertEqual(info["agent"], "claude-code")
        finally:
            bare.close()
        ws = Path(tempfile.mkdtemp())
        d = ws / "extensions" / "agent" / "echo"
        d.mkdir(parents=True)
        (d / "aether.json").write_text(json.dumps({**AGENT, "id": "echo", "label": "Echo"}))
        own = Live(ws)
        try:
            self.assertEqual(own.json("api/info")[1]["agent"], "echo")   # "claude-code" sorts first, but a spare never becomes the default over the workspace's own
        finally:
            own.close()


def two_authors() -> Path:
    """A workspace with two previews for .md from different authors, plus one that copies an id."""
    ws = Path(tempfile.mkdtemp())
    for folder, pid in (("ada-md", "ada.md"), ("bob-md", "bob.md"), ("bob-md-copy", "ada.md")):
        d = ws / "extensions" / folder
        d.mkdir(parents=True)
        (d / "aether.json").write_text(json.dumps({**OK, "id": pid, "label": pid, "match": [".md"]}))
        (d / "index.html").write_text(f"<p>{pid}</p>")
    (ws / "a.md").write_text("# hi")
    return ws


class TwoAuthors(unittest.TestCase):
    """Extensions from different authors run side by side; the person decides what they would fight over (spec/custom.md §2.1)."""

    def setUp(self):
        self.ws = two_authors()
        self.live = Live(self.ws)

    def tearDown(self):
        self.live.close()

    def test_both_load_and_the_copy_names_the_winner(self):
        info = self.live.json("api/info")[1]
        self.assertEqual(sorted(p["id"] for p in info["previews"] if not p["spare"]), ["ada.md", "bob.md"])   # the core's text-preview fills "*" here
        self.assertEqual(len(info["errors"]), 1)
        self.assertIn("bob-md-copy", info["errors"][0])
        self.assertIn("extensions/ada-md", info["errors"][0])
        for pid in ("ada.md", "bob.md"):
            code, _, body = self.live.call(f"x/{pid}/index.html")
            self.assertEqual(code, 200)
            self.assertIn(pid.encode(), body)

    def test_the_person_picks_who_opens_md(self):
        self.assertEqual(self.live.json("api/info")[1]["open_with"], {})
        code, r = self.live.json("api/config", {"open_with": {".md": "bob.md"}})
        self.assertEqual((code, r["open_with"]), (200, {".md": "bob.md"}))
        self.assertEqual(self.live.json("api/info")[1]["open_with"], {".md": "bob.md"})
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["open_with"], {".md": "bob.md"})
        self.assertEqual(self.live.json("api/config", {"open_with": {".md": None}})[1]["open_with"], {})

    def test_favorites_are_kept_by_the_core(self):   # ★ the same on every device (2026-10-26)
        star = lambda path, on, d=False: self.live.json("api/config", {"favorite": {"path": path, "dir": d, "on": on}})
        self.assertEqual(self.live.json("api/info")[1]["favorites"], [])
        code, r = star("notes/a.md", True)
        self.assertEqual((code, r["favorites"]), (200, [{"path": "notes/a.md", "dir": False}]))
        star("notes", True, True)
        star("notes/a.md", True)   # already starred: keeps its place
        want = [{"path": "notes/a.md", "dir": False}, {"path": "notes", "dir": True}]
        self.assertEqual(self.live.json("api/info")[1]["favorites"], want)   # what another device reads
        ws = self.live.json("api/info")[1]["workspace_path"]
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["favorites"], {ws: want})
        self.assertEqual(star("notes/a.md", False)[1]["favorites"], [{"path": "notes", "dir": True}])
        self.assertEqual(star("notes", False)[1]["favorites"], [])
        self.assertNotIn(ws, json.loads((self.live.data / "config.json").read_text())["favorites"])
        for f in ({"path": "/etc/passwd", "on": True}, {"path": "../up", "on": True}, {"path": "", "on": True}, {"path": "a"}, "a", {"path": "a", "on": 1}):
            self.assertEqual(self.live.json("api/config", {"favorite": f})[0], 400, f)

    def test_only_shared_keys_and_only_real_choices(self):
        for body in ({"core_locked": False}, {"open_with": {".md": "nobody"}}, {"open_with": {".txt": "ada.md"}},
                     {"open_with": {"md": "ada.md"}}, {"agent": "nobody"}):
            self.assertEqual(self.live.json("api/config", body)[0], 400, body)
        cfg = self.live.data / "config.json"
        self.assertEqual(json.loads(cfg.read_text()) if cfg.exists() else {}, {"trusted": [str(self.ws)]})   # nothing but what the test set up
        self.assertTrue(self.live.json("api/info")[1]["locked"])

    def test_a_fallback_can_be_picked_only_where_it_opens(self):
        d = self.ws / "extensions" / "any"
        d.mkdir()
        (d / "aether.json").write_text(json.dumps({**OK, "id": "any", "match": ["*"]}))
        (d / "index.html").write_text("")
        self.assertIn("any", [p["id"] for p in self.live.json("api/info")[1]["previews"]])
        self.assertEqual(self.live.json("api/config", {"open_with": {".log": "any"}})[0], 200)
        self.assertEqual(self.live.json("api/config", {"open_with": {".md": "any"}})[0], 400)   # .md has its own previews

    def test_pages_cannot_change_settings(self):
        code, _ = self.live.json("api/config", {"open_with": {".md": "bob.md"}}, {"Origin": "null"})
        self.assertEqual(code, 403)
        code, _, _ = self.live.call("api/config", {"open_with": {".md": "bob.md"}}, {"X-Aether": ""})
        self.assertEqual(code, 403)


if __name__ == "__main__":
    unittest.main()


ASKING = {**OK, "id": "plan", "label": "Plan", "match": [".plan.md"], "near": True, "ports": [59998], "run": True, "agent_rules": "RULES.md"}


def asking_workspace() -> Path:
    """A workspace with md-preview-like "md", a "plan" preview that asks for near, ports, run and builds on "md" through a link base/ → ../md,
    and a.plan.md / b.plan.md / c.md to open."""
    ws = Path(tempfile.mkdtemp()).resolve()
    md, st = ws / "extensions/preview/md", ws / "extensions/preview/plan"
    md.mkdir(parents=True)
    st.mkdir(parents=True)
    (md / "aether.json").write_text(json.dumps({**OK, "id": "md", "label": "Markdown", "match": [".md"]}))
    (md / "index.html").write_text("<p>md</p>")
    (md / "view.js").write_text("window.MD = 1;")
    (st / "aether.json").write_text(json.dumps(ASKING))
    (st / "index.html").write_text('<script src="base/view.js"></script><p>state</p>')
    (st / "RULES.md").write_text("rules")
    os.symlink("../md", st / "base")
    (ws / "notes").mkdir()
    for f in ("notes/a.plan.md", "notes/b.plan.md", "c.md"):
        (ws / f).write_text("# hi")
    return ws


class Asks(unittest.TestCase):
    """A preview may ask for what an app may do (near, ports, run); the person allows it per preview or per file (spec/preview.md §1.1)."""

    def setUp(self):
        self.ws = asking_workspace()
        self.live = Live(self.ws)
        self.core = self.live.srv.core

    def tearDown(self):
        self.live.close()

    def test_manifest_fields(self):
        bad = lambda m: extensions.check(make(m, ("index.html", "RULES.md")))[1]
        self.assertEqual(bad(ASKING), [])
        self.assertEqual(extensions.asks(ASKING), ["near", "ports", "run"])
        self.assertEqual(extensions.asks(OK), [])
        for k, v in (("near", "yes"), ("ports", ["59998"]), ("run", 1), ("agent_rules", "nope.md")):
            self.assertTrue(bad({**ASKING, k: v}), k)

    def test_info_tells_the_shell_what_it_asks(self):
        p = {x["id"]: x for x in self.live.json("api/info")[1]["previews"]}
        self.assertEqual(p["plan"]["asks"], ["near", "ports", "run"])
        self.assertEqual((p["plan"]["ports"], p["plan"]["run"], p["plan"]["near"]), ([59998], True, True))
        self.assertEqual(p["plan"]["rules"], "extensions/preview/plan/RULES.md")   # the agent reads it in the workspace
        self.assertEqual((p["md"]["asks"], p["md"]["rules"]), ([], ""))
        self.assertEqual(self.live.json("api/info")[1]["grants"], {})

    def test_a_link_into_another_preview_is_served_and_inlined(self):
        code, _, body = self.live.call("x/plan/index.html")
        self.assertEqual(code, 200)
        self.assertIn(b"window.MD = 1;", body)   # base/view.js inlined from md's folder
        self.assertEqual(self.live.call("x/plan/base/view.js")[0], 200)
        self.assertEqual(self.live.call("x/plan/base/../../../../notes/a.plan.md")[0], 403)
        out = self.ws / "outside.js"
        out.write_text("x")
        os.symlink("../../../outside.js", self.ws / "extensions/preview/plan/out.js")   # a link out of every preview: not served
        self.assertNotEqual(self.live.call("x/plan/out.js")[0], 200)

    def test_grant_every_file_one_file_and_take_back(self):
        g = lambda **k: self.core.set_config({"grant": k})["grants"]
        self.assertFalse(self.core.granted("plan", "notes/a.plan.md"))
        self.assertEqual(g(id="plan", file="notes/a.plan.md", on=True), {"plan": {"files": [str(self.ws / "notes/a.plan.md")]}})
        self.assertTrue(self.core.granted("plan", "notes/a.plan.md"))
        self.assertFalse(self.core.granted("plan", "notes/b.plan.md"))
        self.assertEqual(json.loads((self.live.data / "config.json").read_text())["grants"], {"plan": {"files": [str(self.ws / "notes/a.plan.md")]}})
        self.assertEqual(g(id="plan", file=str(self.ws / "notes/a.plan.md"), on=False), {})   # ⚙ takes back by the absolute path it lists
        self.assertEqual(g(id="plan", on=True), {"plan": {"all": True}})
        self.assertTrue(self.core.granted("plan", "notes/b.plan.md"))
        self.assertEqual(self.live.json("api/info")[1]["grants"], {"plan": {"all": True}})
        self.assertEqual(g(id="plan", on=False), {})
        self.assertFalse(self.core.granted("plan", "notes/b.plan.md"))

    def test_only_real_grants(self):
        for k in ({"id": "md", "on": True}, {"id": "nobody", "on": True}, {"id": "plan", "file": "nope.plan.md", "on": True},
                  {"id": "plan", "file": "../x", "on": True}, {"id": "plan", "on": "yes"}, {"id": 1, "on": True}):
            with self.assertRaises(Exception, msg=k):
                self.core.set_config({"grant": k})
        self.assertEqual(self.core.grants(), {})

    def test_an_agent_cannot_grant(self):
        """Only the page in a person's browser: a curl with X-Aether (no Sec-Fetch-Site, which a page cannot fake) or an agent's token is refused."""
        for h in ({}, {"Origin": f"http://127.0.0.1:{self.live.port}"}, {"Authorization": "Bearer x"}):
            code, r = self.live.json("api/config", {"grant": {"id": "plan", "on": True}}, h)
            self.assertEqual(code, 403, h)
            self.assertIn("Only a person", r["error"])
        self.assertEqual(self.core.grants(), {})
        self.assertEqual(self.live.json("api/config", {"open_with": {".md": "md"}})[0], 200)   # other choices stay as they were

    def test_port_relay_needs_the_grant(self):
        h = {"X-Aether": "1", "X-Aether-Preview": "plan", "X-Aether-File": "notes/a.plan.md"}
        self.assertEqual(self.live.call("api/port/59998/ping", headers=h)[0], 403)   # not allowed yet
        self.core.set_config({"grant": {"id": "plan", "file": "notes/a.plan.md", "on": True}})
        self.assertEqual(self.live.call("api/port/59998/ping", headers=h)[0], 502)   # allowed: relayed (nothing answers there)
        self.assertEqual(self.live.call("api/port/59999/ping", headers=h)[0], 403)   # a port it did not name
        self.assertEqual(self.live.call("api/port/59998/ping", headers={**h, "X-Aether-File": "notes/b.plan.md"})[0], 403)
