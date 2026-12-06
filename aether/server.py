"""HTTP server (standard library only). Relative URLs everywhere, so it also works under a reverse proxy prefix.

  GET  /                      the shell (static/index.html)
  GET  /api/info              name, title (the header's name; "": not set), version, lock, workspace and the recent ones, settings file, agents (icon: a data: URL or ""), previews, extension and settings errors
  GET  /api/poll              {rev, reloading, updates, ext_updates, ext_outgoing, core_update} ―― rev grows on every change; the UI refetches when it moves.
                              reloading: --reload holds the queue to swap in new code. ext_updates: commits waiting in the listed Git repositories at the
                              last check (↓, Sync); ext_outgoing: commits not pushed + 1 per clone with changes not committed (↑, Push); updates: what
                              waits to come in (ext_updates and a core update) ―― the badges on ⚙ and its tabs
  GET  /api/tasks?all=1       tasks in progress (all=1: done ones too), each with the state of its latest job
  POST /api/tasks             {title, ref?}                   add a task (ref: where an app keeps it, e.g. "app/sessions/12#n3"; the shell bundles by session)
  POST /api/tasks/<id>        {title?, status?, ref?, outcome?}  rename / mark done / point at a session. outcome: why it was marked done
                              (good 👍 · bad 👎 · done · cancelled · duplicate; an agent may learn from it; marking it doing clears it.
                              good / bad: only a person, on the page (403 otherwise)). Each outcome given also stays as a line in GET /api/marks
  GET  /api/marks?since=      every mark-done with a reason, oldest first: [{ts, task, job (the task's latest job then), outcome}] ―― kept when the task reopens
  GET  /api/hold              {held, busy, taking, progress} ―― 🔒 settings.json hold: held = the hold file's words (null: not held), busy = the jobs
                              that run or wait (an agent's own job is left out when it asks with its AETHER_TOKEN), taking = a hold command runs,
                              progress = the tool's hold.progress file while a copy is under way (null otherwise)
  POST /api/hold/take         {force?, check?}  run settings.json hold.take (force: hold.force, check: hold.check) once, detached; the hold file says how it goes
                              While held, POST /api/send, /api/upload, /api/paste and a job's parallel / audio answer 423 {error, hold}
  POST /api/send              {text, task?, agent?, variant?, quotes?, inject?, first?, parallel?, ref?, confirm?}  queue a message (first: next in line; parallel: ⚡ if the task's
                              session is busy, it becomes a new task of its own and starts now; ref: for a new task) or inject into a running job
                              {text, quotes?, append|edit: <job id>, confirm?}  add to (append) or rewrite (edit) a message that still waits in the queue
                              409 {error, conflict: [{job, task, title, paths}]}: another session's running job is editing a file or folder it quotes ―― the person approves, then it is sent again with confirm: true
  GET  /api/jobs?task=        the conversation (last 40 jobs)
  GET  /api/queue             what runs and waits (running first, then queued with pos = place in its session), each with its task's title, ref and quotes [{n, label}]; text is the first line, full all of it (≤ 2,000)
  GET  /api/jobs/<id>         one job (its state, lines, reply, cost, rating) ―― what an agent that learns from the person's verdict reads
  POST /api/jobs/<id>/rate    {rating}  👍 1 / 👎 -1 / 0 (none) on a job that ended done (400 otherwise)
  POST /api/jobs/<id>/stop    stop a queued or running job
  POST /api/jobs/<id>/move    {before?}  a queued job moves just before another queued job of its session (before: its id), or last (none) ―― the order it runs in
                              (409 once it, or one it passes, runs or ended; 400 when before is not one of its session's queued jobs)
  POST /api/jobs/<id>/audio   → {ticket}: 🎙 single use, 30 s, for GET /api/jobs/<id>/audio?ticket= (Upgrade: websocket) ―― the person's voice to the
                              job's agent and its voice back (manifest audio: true, spec/agent.md §4.2; POST /api/send voice: true starts a job for it)
  POST /api/jobs/<id>/parallel  {confirm?}  ⚡ a queued job leaves its busy session for a new task of its own and starts now (409 once it runs or ended; 409 conflict as for send)
  POST /api/config            {agent?, variant?, open_with?, workspace?, favorite?, grant?, title?}  the person's choices (shared keys only; core_locked is not one)
                              variant: {agent, variant} the agent's setting picked under Send ▾ ("" = the agent as it is); a send without variant uses it
                              favorite: {path, dir, on} ★ one row of this workspace's explorer on or off → favorites: [{path, dir}] (also in /api/info)
                              grant: {id, file?, on} a preview's asks (near, ports, run) allowed for every file or one file → grants (also in /api/info).
                              Only the page in a person's browser (an agent's job is refused, as for /api/trust)
  GET  /api/files?path=       one folder of the workspace (409 until a workspace is set)
  GET  /api/read?path=        one text file of the workspace
  GET  /api/app?path=         🧩 an app with aether.json "start": {state: up | starting | down | failed, ports, owned, error?, log?} ―― whether its server answers
  POST /api/app/start         {path}  start it (its start command, once, in its folder, detached) unless it answers or a start is under way → the same.
                              Only in a trusted workspace (else {state: "untrusted"}): the shell calls it when the person opens the app
  POST /api/app/stop          {path}  stop it (its stop command, in its folder) when the person leaves the app and chooses to close it.
                              Only in a trusted workspace (else {state: "untrusted"})
  GET  /api/zip[/<name>]?path=  ⬇ a folder (or an app) of the workspace as "<folder>.folder.zip" ―― what the tree shows of it. <name>: anything (the shell puts
                              the file name there, so a proxy that drops Content-Disposition still saves it by that name). An app or an extension that
                              points at files outside its folder → 409 {error, deps} (files.deps), unless force=1. history=0 (an app): without its
                              past data (aether.json "history": left as empty folders). Venvs are always left out. Sent while it is made (chunked,
                              no Content-Length); already compressed files (png, pdf, mp4, zip …) are stored, not deflated again
  GET  /api/zipdeps?path=[&history=0]  {deps: [{target, file, ref, more}]} ―― what /api/zip would refuse for (the shell asks first, then the person decides)
  POST /api/upload?path=&name=  the raw body becomes a file of the workspace folder path (made when missing; a taken name becomes "name (2).ext") → {path}
                              a "<name>.folder.zip" (what ⬇ makes) is then unpacked there into the folder <name> and removed → {path: the folder, unzipped: true}
                              (a zip that cannot be unpacked stays as it is → {path, unzip_error})
                              &id=&offset=&total=: one piece of a file sent in pieces (an entrance refuses a large body: Cloud Run 32 MB): in order, each
                              → {received}, the last → {path}. Over 1 GB only with &big=1 (the person said yes to "send it anyway")
  POST /api/paste             the raw body (Content-Type image/png|jpeg|gif|webp) is an image pasted into ③, kept outside the workspace (paste.py) → {name, path}
  GET  /api/paste/<name>      that image (the chip's thumbnail) · POST /api/paste/<name>/drop  ✕ on its chip → {dropped} (false while a message quotes it)
  POST /api/render            {ext, path, force?, wait?, page?, width?}  pages a preview draws (manifest render, see render.py) → {state, running, error, key, dir, pages}
                              (page + width: that page drawn larger → {key, name, file}). wait: answer when the render ends
  GET  /api/render/img?ext=&path=&key=&name=  one drawn page (name p-N.png or wW/p-N.png)
  GET  /files/<path>          raw workspace file (apps run from here)
  GET  /x/<id>/<path>         raw extension file (previews run from here)
  GET  …/aether-sdk.js        the extension SDK, next to any entry
  GET  …/aether-icons.js      the shell's Material icons (mui("Name"), muiLead, muiText), next to any entry

GET  /api/vertex            {provider, project, region, auth, key, key_in_keys, keys, aistudio_key} ―― model access: names of key
                            files only, never contents; the AI Studio key as its last 4 characters only
POST /api/vertex            {provider: "vertex", project, region, key}  key: "" keeps it · "adc" your own sign-in · a name in <data>/keys
                            ―― what `aether setup vertex` does in a terminal (settings.json vertex) ·
                            {provider: "aistudio", api_key?}  a personal Google AI Studio key (settings.json env.GEMINI_API_KEY): the
                            vertex block is set aside (<data>/vertex.prev.json, put back when Vertex is chosen again) and the default
                            agent becomes gemini, unless an agent of the workspace was chosen (it stays). Only the page in a browser (as /api/trust)
GET  /api/vertex/models     {models: [{id, label}], current} ―― every model the AI Studio key may call generateContent on (asked of Google)
POST /api/vertex/models/test {model}  one tiny call to that model now, then to the agent's fallbacks until one answers → {ok, seconds,
                            model, message} (free-tier models are often busy; ok when any answers, model: the one that did)
POST /api/vertex/key?name=  the body is a key file the person brings in → <data>/keys/<name> (0600; never shown or served)
GET  /api/settings          {settings, extensions: [{entry, repo?, branch?, path?, auth?, folder, state, message}], agents: [{id, label, off, env,
                            variants, own}], previews: [{id, label, match, off}], tokens} ―― ⚙ Settings (token names only, never contents)
POST /api/settings          {extensions?: [...]} the whole list · {agent: {id, off?, env?, variants?}} · {preview: {id, off?}} → settings.json, then
                            GET's answer. A repository added is cloned in a thread (state "syncing"). Only the page in a browser (as /api/trust)
POST /api/settings/sync     {name?, wait?}  pull the Git repositories now (all, or one by name) → GET's answer. Commits made in a clone and
                            not pushed yet are put on top of what came (rebase); on a conflict nothing is pulled
POST /api/settings/check    {name?}  git fetch the Git repositories now (all, or one) → GET's answer; each row's checked: {behind, at, error}. Nothing is
                            pulled. The core also checks every AETHER_REPO_CHECK minutes (default 15, 0: never); GET /api/poll's updates = the commits waiting
POST /api/settings/push     {name, message?}  commit what changed in that clone (message needed then) and push its branch → GET's answer +
                            {committed, pushed}. Each repository row carries git: {branch, upstream, ahead, behind, changed}. Only the page in
                            a browser: agents never push (they never hold the token). The sign-in or token needs write access on GitHub
POST /api/settings/create   {account, name, private?, owner?, description?, source?, message?, move?}  a new GitHub repository for that
                            sign-in (owner: an organization), listed as writable (<workspace>/extensions/<owner>-<name>), cloned, and the
                            workspace folder source copied in and pushed (move: the source goes after the push) → GET's answer +
                            {created, html_url, committed, pushed, moved}. Only the page in a browser. Push refuses files that look like secrets
POST /api/settings/mirror   {path, op: "push"|"pull", message?}  a workspace folder remembered as a mirror (copied into a listed clone's
                            sub folder): push copies it again and pushes; pull refuses while it has changes not pushed, else pulls and
                            brings what changed back into the folder → GET's answer + {op, files, committed, pushed}. Browser only
POST /api/settings/place    {name, writable}  a listed repository read-only (<data>/repos/<name>) ⇄ writable (<workspace>/extensions/<name>):
                            the clone moves as it is (changes not pushed too); none yet: cloned there → GET's answer + {moved, folder}. Browser only
GET  /api/settings/where?path=  {path, accounts, name, repo?, github?, git?, state?, clone?, origin?, inside?} ―― the listed writable repository
                            whose clone holds that workspace folder (a folder's or an app's ⬇ ▾ Push / Pull), else name "" and: clone, a
                            clone of its own with an upstream that the folder is or sits in (gitdir.info + root: its folder), which
                            POST /api/git/pull and /api/git/push take as it is; else origin: its own Git remote when the folder is a
                            clone already (inside: the clone it sits in)
POST /api/git/pull {path}   the clone of its own that this workspace folder is or sits in: merge its upstream in (its own git settings and
                            credentials; nothing goes to settings.json) → {pull: {pulled, merged, files}, core: {changed, auto_reload,
                            can_restart}} ―― core.changed: the running core's Python came with it (Settings › Core › Restart runs it). Browser only
POST /api/git/push {path, message?}  … commit what changed and push the branch where git pushes it; a push URL turned off in the clone
                            (remote.<name>.pushurl "DISABLED-…") refuses → {push: {committed, pushed}}. Browser only
POST /api/settings/create   … url: an existing repository instead of a new one: a folder that is its clone is listed where it is
                            (folder), else it is cloned into extensions/<owner>-<repo>, the folder copied in and pushed
POST /api/settings/token?name=  the body is a private repository's token → <data>/keys/<name>.token (0600; never shown, served or given to agents)
GET  /api/settings/core     {install, news, update, can_restart, code_changed} ―― how the core was installed (git clone, PyPI, or pip install git+<repo>),
                            last update check, and upgrade progress. A git clone is updated in its folder, as any other
POST /api/settings/core/check  check PyPI or the installed Git repository for core updates now (browser only)
POST /api/settings/core/update {wait?}  upgrade a pip-installed core (PyPI or git+<repo>) via pip and restart with handoff (browser only)
POST /api/settings/core/restart  run the code on disk: GET's code_changed says a pip install or git pull in a terminal changed it while
                            this process ran (its page, read from disk, may then ask for what the old process does not have) (browser only)
GET  /api/github            {accounts, client_id, host, has_default} ―― signed-in GitHub accounts for private repositories (never tokens).
                            Without a Client ID of your own, sign-in uses the AetherRSI GitHub App (github.com only; AETHER_GITHUB_CLIENT_ID replaces it)
GET  /api/github/repos?account=  {account, repos: [{full_name, clone_url, default_branch, private}]} ―― repositories visible to that sign-in
POST /api/github/start      {client_id?, host?, scope?} → {flow, user_code, verification_uri, expires_in, interval} (browser only)
POST /api/github/poll       {flow} → {status: pending|slow_down|error|ok, account?, github?} (browser only)
POST /api/github/cancel     {flow} (browser only)
POST /api/github/logout     {account} → {github} (browser only)
GET  /api/trust             {trusted: [folders], workspace_trusted} ―― which folders' own code may run
POST /api/trust             {path, on}  the person allows (on: true) or stops (false) a folder's own code from running ―― what
                            `aether trust` does in a terminal. Only the page in a browser: refused with an agent's token, without the
                            browser's own Sec-Fetch-Site: same-origin, or from a process the core started (an agent's job)
POST /api/approval          {mode}  the person sets Gemini CLI's approval mode ("auto_edit" | "yolo" | "default" | "plan") in
                            settings.json env.AETHER_GEMINI_APPROVAL (only the page in a browser, as /api/trust)

POST needs the header `X-Aether: 1` (a cross-origin page or a sandboxed frame cannot send it without a preflight we never answer).
Files under /files and /x are served with `Content-Security-Policy: sandbox allow-scripts allow-modals` (modals: print), so they never run with the core's origin.
A sandboxed page has an opaque origin, so behind a cookie-authenticated proxy its own requests carry no cookie and fail. The core
therefore delivers every HTML page as one document (`bundle`): relative scripts, stylesheets and images are inlined.
"""

from __future__ import annotations

import base64
import errno
import gzip
import http.client
import json
import mimetypes
import ipaddress
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import PROTOCOL, VERSION, extensions, files, github, gitdir, launch, paste, reload, render, settings, update, voice
from .runner import Runner, append, compose, quotes_of
from .store import VERDICTS, Store, session_of

CORE = Path(__file__).resolve().parent
STATIC = CORE / "static"
PAGE_SHARED = {"aether-sdk.js": "aether-sdk.js", "aether-icons.js": "icons.js"}   # what any page may load from beside its entry (2026-10-24: the icons too, so a preview draws the same one-colour icons)
PORT_GZIP_MAX = 64 << 20   # api/port packs a body up to this size when the browser takes gzip
PACKED_TYPES = {"application/gzip", "application/x-gzip", "application/zip", "application/x-7z-compressed", "application/zstd", "application/pdf"}   # already packed: gzip gains nothing
SPARE = CORE / "fallback"   # extensions shipped with the core (claude-code, text-preview), used only for an id no other folder has
REPO = CORE.parent


TAG = re.compile(r"<script\b[^>]*\bsrc=\"([^\"]+)\"[^>]*>\s*</script>|<link\b[^>]*>|<img\b[^>]*>", re.I)
ATTR = re.compile(r"\b(src|href|rel)=\"([^\"]*)\"", re.I)


def bundle(html: str, find) -> str:
    """Inline what a page loads from its own folder. find(url) -> Path or None (None = leave the tag as it is)."""
    def local(url):
        if not url or re.match(r"^([a-z][a-z0-9+.-]*:|//|/|#)", url, re.I):
            return None
        try:
            return find(url.split("?")[0].split("#")[0])
        except (files.Outside, ValueError):
            return None

    def swap(m):
        tag = m.group(0)
        a = {k.lower(): v for k, v in ATTR.findall(tag)}
        if tag[:7].lower() == "<script":
            p = local(a.get("src"))
            if not p:
                return tag
            head = re.sub(r"\s+src=\"[^\"]*\"", "", tag[:tag.index(">")], flags=re.I)
            code = p.read_text(encoding="utf-8", errors="replace").replace("</script", "<\\/script")
            return head + ">" + code + "</script>"
        if tag[:5].lower() == "<link":
            p = local(a.get("href")) if a.get("rel", "").lower() == "stylesheet" else None
            return f"<style>{p.read_text(encoding='utf-8', errors='replace')}</style>" if p else tag
        p = local(a.get("src"))
        if not p or p.stat().st_size > files.MAX_READ:
            return tag
        uri = f"data:{mimetypes.guess_type(p.name)[0] or 'application/octet-stream'};base64,{base64.b64encode(p.read_bytes()).decode()}"
        return tag.replace(f'src="{a["src"]}"', f'src="{uri}"', 1)

    return TAG.sub(swap, html)


SHARED = ("agent", "variant", "open_with", "workspace", "favorite", "grant", "title")   # keys the shell may write. Extensions never write them (spec/custom.md §2.1)
FAV_MAX = 200   # ★ per workspace
TITLE_MAX = 40   # config `title`: the header's name
RECENT = 10   # config `recent`: the workspaces used last, newest first. The core writes it when the workspace changes; the shell only reads it


class Started(Exception):
    """The message to edit has left the queue (it runs or ended): nothing was changed (409)."""


class Forbidden(Exception):
    """An agent's dispatch the core refuses (spec/agent.md §4.3): 403."""


DISPATCH_MAX = 20   # sends per job (spec/agent.md §4.3)


class Conflict(Exception):
    """Another session's running job is editing what this message quotes: nothing was sent until the person approves (409, confirm: true)."""

    def __init__(self, hits: list):
        self.hits = hits
        super().__init__("another task is editing " + ", ".join(p for h in hits for p in h["paths"]) + " right now: approve to send anyway")



SRC = re.compile(r"^(?:📄|📁|🧩) (.+?)/?(?: · .*)?$")   # a quote of the file tree: "📄 a/b.md · Intro", "📁 a/", "🧩 app/"


def paths_of(prompt: str) -> set:
    """The workspace files and folders a message quotes (what it may change)."""
    return {m.group(1).strip("/") for q in quotes_of(prompt) if (m := SRC.match(q["label"]))}


def overlap(a: str, b: str) -> bool:
    """The same file, or one inside the other ("" is the whole workspace)."""
    return a == b or not a or not b or a.startswith(b + "/") or b.startswith(a + "/")


def peer_pid(port: int):
    """The pid of the process at the other end of a loopback TCP connection whose local port is `port` (None when it cannot be told)."""
    me = os.getpid()
    if Path("/proc/net/tcp").exists():   # Linux / WSL: the socket's inode, then which process holds it
        want = set()
        for f in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                for line in Path(f).read_text().splitlines()[1:]:
                    c = line.split()
                    if int(c[1].rsplit(":", 1)[1], 16) == port:
                        want.add(f"socket:[{c[9]}]")
            except (OSError, ValueError, IndexError):
                pass
        for d in Path("/proc").iterdir():
            if not d.name.isdigit() or int(d.name) == me:
                continue
            try:
                if any(os.readlink(fd) in want for fd in (d / "fd").iterdir()):
                    return int(d.name)
            except OSError:
                continue
        return None
    try:   # macOS: lsof lists both ends; the client is the one whose own address ends with :port
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:ESTABLISHED", "-Fpn"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    pid = None
    for line in out.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and pid != me and line[1:].split("->")[0].endswith(f":{port}"):
            return pid
    return None


def descends_from(pid: int, root: int) -> bool:
    """Whether `pid` is `root` or one of its children's children… (an agent's job, a render: anything the core started)."""
    for _ in range(64):
        if pid == root:
            return True
        if pid <= 1:
            return False
        try:
            if Path(f"/proc/{pid}/stat").exists():
                pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
            else:
                pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip() or 0)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return False
    return False


VERTEX_KEY_TYPES = {"service_account", "authorized_user", "external_account", "impersonated_service_account"}   # as `aether setup vertex`


AISTUDIO_FALLBACK = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")   # as the gemini agent: tried in this order after the one picked
# (2026-11-22: the free tier's 3.8-flash answered in 45–76 s or 503 while 3.6-flash and 3.5-flash-lite answered in 1–3 s; 3.7-flash and 3.5-flash are retired)


def aistudio_refuses(api_key: str) -> str:
    """'' when Google AI Studio takes the key (or cannot be reached: then it is kept, and the agent says so on its first task),
    else the reason in a person's words. The key goes in a header, not the URL, so no log along the way holds it."""
    import urllib.error
    import urllib.request
    base = (os.environ.get("AETHER_AISTUDIO_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    req = urllib.request.Request(f"{base}/models?pageSize=1", headers={"x-goog-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=8):
            return ""
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}").get("error") or {}
        except ValueError:
            body = {}
        if e.code in (400, 401, 403):
            return f"Google did not take this key ({body.get('status') or e.code}): check it on https://aistudio.google.com/app/apikey"
        return ""   # 429 / 5xx: the key may be fine; the agent's first task tells
    except (OSError, ValueError):
        return ""


def aistudio_get(path: str, api_key: str, body: dict | None = None, timeout: float = 20):
    """One call to the AI Studio API with the key in a header → (status, json). Network trouble → (0, {"error": {"message": …}})."""
    import urllib.error
    import urllib.request
    base = (os.environ.get("AETHER_AISTUDIO_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{base}/{path}", data=data, method="POST" if data else "GET",
                                 headers={"x-goog-api-key": api_key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"error": {"message": f"{type(e).__name__}: {e}"}}


class NoWorkspace(LookupError):
    """Started with no workspace (a fresh install): the shell asks for one before the file tree and agents work."""


def check_workspace(path) -> Path:
    """A folder the person may hand to agents: it exists, and it is not the home folder or a disk root (agents could touch everything)."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("enter the path of a folder")
    p = Path(path.strip()).expanduser()
    if not p.is_absolute():
        raise ValueError("use an absolute path (or ~/…)")
    p = p.resolve()
    if not p.is_dir():
        raise ValueError(f"no such folder: {p}")
    if p in (Path.home().resolve(), Path(p.anchor)):
        raise ValueError(f"refusing {p} as the workspace (agents could touch everything). Pick a project folder")
    return p


def source_checkout(repo: Path = REPO) -> bool:
    """A git clone of aether-rsi (spec/ and conformance/ beside the package), not a pip install in site-packages."""
    return (repo / "spec").is_dir() and (repo / "conformance").is_dir() and not {"site-packages", "dist-packages"} & set(repo.parts)


def lock_state(setting, ws, repo: Path = REPO):
    """(locked, reason). Opening a folder that holds the core's own clone is how the person says \"I am working on the core\"."""
    if not source_checkout(repo):   # a pip install: config.json cannot unlock it either
        return True, "the core here is an installed package (open a git clone to edit it)"
    if setting is False:
        return False, "config.json: core_locked is false"
    if setting is True:
        return True, "config.json: core_locked is true"
    if ws and (ws == repo or ws in repo.parents):
        return False, f"the workspace contains the core ({repo.name})"
    return True, "the core is outside the workspace" if ws else "no workspace yet"


class Core:
    def __init__(self, workspace, data):
        """workspace: the --workspace flag or AETHER_WORKSPACE (fixed for this run), else config.json `workspace`, else None (the shell asks)."""
        self.data = Path(data).expanduser().resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        self.cfg = self.data / "config.json"
        self.config = json.loads(self.cfg.read_text()) if self.cfg.is_file() else {}
        self._cfg_lock = threading.Lock()   # two devices may star at once: each change reads and writes config.json whole
        self.fixed = bool(workspace)
        self.ws, self.ws_error = None, ""
        try:
            want = workspace or self.config.get("workspace")
            self.ws = check_workspace(str(want)) if want else None
        except ValueError as e:
            if self.fixed:
                raise
            self.ws_error = f"the saved workspace is not usable: {e}"   # moved or deleted: ask again instead of failing to start
        self.store = Store(self.data / "aether.db")
        self.settings = settings.Settings(settings.where(REPO, self.data, source_checkout()), data_dir=self.data, workspace=self.ws)
        self._ext, self._ext_at = None, None
        self.runner = Runner(self.store, lambda: self.ext()["agent"], self.ws, [], self.data / "logs")
        self.runner.env = self.agent_env
        self.runner.job_env = self.job_env
        self.repo_state, self._sync_lock = {}, threading.Lock()   # extensions from Git repositories: name -> {state, message, at}
        self._out = (0, 0.0)   # ext_outgoing's count and when it was read
        self.repo_news = {}   # name -> {behind, at, error}: what the last check (git fetch) found in the repository and the clone does not have yet
        self.core_source, self.core_direct_url, self.core_python = source_checkout(), None, sys.executable
        self.boot = time.time()
        self.core_news = {}   # {kind, available, behind, latest_version, remote_commit, commits, at, error} (a git clone: + ahead, changed, upstream)
        self.auto_reload, self.core_repo, self._git_lock = False, REPO, threading.Lock()   # auto_reload: --reload swaps in changed code by itself
        self.code_stamp, self._code_seen = reload.stamp(), (False, 0.0)   # the core's Python as it started: a pip install or git pull in a terminal changes it under us
        self.core_update_state, self._core_lock = {"state": "idle", "message": "", "log": "", "at": 0}, threading.Lock()
        self.restart_argv, self.on_restart, self.execv = None, None, os.execv
        self.gh_pending, self._gh_lock = {}, threading.Lock()   # GitHub Device Flow sessions in memory (device_code never leaves the core)
        self.renders = render.Renders(self.data / "render", lambda: self.ext()["preview"], lambda rel: files.resolve(self.need_ws(), rel, self.deny()),
                                      lambda: self.settings.get()[0]["env"])
        self.runner.title = self.titled
        self.runner.after = self.drawn_ahead
        self.voice = voice.Voice()   # 🎙 the shell's mic ⇄ an agent with audio: true (spec/agent.md §4.2)
        self.runner.voice_out, self.runner.voice_end = self.voice.out, self.voice.ended
        self.runner.voice_ui = self.voice.ui
        self.pastes = paste.Pastes(self.data / "paste", lambda: [j["prompt"] for j in self.store.queue()])
        self.pastes.sweep()
        self.starts = launch.Starts(self.data / "logs")
        self._take, self._hold_at, self._hold = None, None, None
        self.runner.paused = lambda: self.held() is not None
        self.relock()

    def relock(self):
        """Locked unless the person unlocked it: config `core_locked` (true or false wins), else a workspace that contains this clone of the core."""
        self.locked, self.lock_reason = lock_state(self.config.get("core_locked"), self.ws)
        self.protect = [CORE, self.data, self.settings.path.resolve()] if self.locked else []   # settings.json sits beside the core: an agent must not repoint the credentials
        self.runner.protect = [str(p) for p in self.protect]
        self._ext_at = None   # agents without guard are enabled only while unlocked

    def ext(self) -> dict:
        """Rescanned when an extensions folder changes (git clone / rm -rf, then reload the page)."""
        s, bad = self.settings.get()
        dirs = ([self.ws / "extensions"] if self.ws else []) + s["extensions"] + [self.data / "extensions"]   # settings.json extensions: always, whatever the workspace
        seen = set()   # one folder twice (the workspace's own extensions/ is also in settings) would clash with itself: keep the first
        dirs = [d for d in dirs if not (str(d.resolve()) in seen or seen.add(str(d.resolve())))]
        trusted, ws_ext = self.trusted(), (self.ws / "extensions").resolve() if self.ws else None
        per = json.dumps([s.get("agents"), s.get("previews")], sort_keys=True, default=str)   # ⚙ Settings › Agents / Previews: off, variants
        stamp = (extensions.stamp([*dirs, SPARE]), tuple(bad), trusted, per)
        if stamp != self._ext_at:
            ext = extensions.scan(dirs, self.locked, [SPARE])
            if ws_ext and not trusted:   # an untrusted workspace's own extensions/ (and writable repos inside it) may not run commands, nor take the id of a trusted one
                safe = extensions.scan([d for d in dirs if d.resolve() != ws_ext and ws_ext not in d.resolve().parents], self.locked, [SPARE])
                for kind in ("agent", "preview"):
                    for k, m in list(ext[kind].items()):
                        if Path(m["dir"]).is_relative_to(ws_ext) and (kind != "preview" or m.get("render")):
                            ext["errors"].append(f"{k}: not run ― the workspace is not trusted to run its own commands (trust it with: aether trust {self.ws})")
                            if k in safe[kind]:
                                ext[kind][k] = safe[kind][k]
                            else:
                                del ext[kind][k]
            ext["off"] = {"preview": {}}
            for k, o in (s.get("agents") or {}).items():   # turned off on this machine: kept (⚙ lists it) but never picked or run
                if o["off"] and k in ext["agent"]:
                    ext["agent"][k] = {**ext["agent"][k], "off": True, "disabled": "turned off in ⚙ Settings › Agents"}
            for k, o in (s.get("previews") or {}).items():   # turned off: no file opens with it (the next preview that matches does)
                if o["off"] and k in ext["preview"]:
                    ext["off"]["preview"][k] = ext["preview"].pop(k)
            self._ext, self._ext_at = ext, stamp
            self._ext["errors"] = [*bad, *self._ext["errors"]]
        return self._ext

    def trusted(self) -> bool:
        """Whether the person trusts the workspace's own code. config.json `trusted` lists folders (a workspace inside one counts), added
        by the person with `aether trust <folder>` or `aether init`. Untrusted: the workspace's extensions/ may not run commands (agents,
        render) and agents start without its settings, hooks and MCP servers (they would run before anyone looks)."""
        if not self.ws:
            return False
        try:
            listed = json.loads(self.cfg.read_text()).get("trusted") if self.cfg.is_file() else None
        except (OSError, ValueError, AttributeError):
            listed = None
        for t in listed if isinstance(listed, list) else []:
            try:
                p = Path(str(t)).expanduser().resolve()
            except (OSError, RuntimeError):
                continue
            if self.ws == p or p in self.ws.parents:
                return True
        return False

    def vertex_state(self) -> dict:
        """What the page may show about model access: project, region and how agents sign in ("key": a key file, "adc": the person's own
        sign-in, "none"). Never the key's path or contents; set with `aether setup vertex` in a terminal, not from the page."""
        env = self.settings.get()[0]["env"]
        project = env.get("ANTHROPIC_VERTEX_PROJECT_ID") or env.get("GOOGLE_CLOUD_PROJECT") or ""
        auth = "key" if env.get("GOOGLE_APPLICATION_CREDENTIALS") else ("adc" if project else "none")
        return {"project": project, "region": env.get("CLOUD_ML_REGION") or "", "auth": auth}

    def deny(self) -> list:
        """What the file tree never shows, reads, serves or writes: the locked core and data (self.protect) and, always, the Vertex
        key ―― kept inside the workspace it would otherwise be one /api/read away from any page or agent (curl skips their tool deny)."""
        key = self.settings.get()[0]["env"].get("GOOGLE_APPLICATION_CREDENTIALS")
        return [*self.protect, *([Path(key).expanduser().resolve()] if key else []), self.keys_dir().resolve(), *(Path(t).resolve() for t in self.token_files())]

    def agent_env(self) -> dict:
        """settings.json env, plus what an agent must know: AETHER_WORKSPACE_TRUSTED ("1" only when the person trusts the workspace: an
        adapter may then load its settings, hooks and MCP servers), AETHER_SECRETS (files its own tools must not read: the Vertex key,
        os.pathsep-joined) and AETHER_AGENT=1 (`aether trust` refuses to run under it)."""
        env = dict(self.settings.get()[0]["env"])
        secrets = [*([env["GOOGLE_APPLICATION_CREDENTIALS"]] if env.get("GOOGLE_APPLICATION_CREDENTIALS") else []), str(self.keys_dir()), *self.token_files()]
        return {**env, "AETHER_WORKSPACE_TRUSTED": "1" if self.trusted() else "0", "AETHER_SECRETS": os.pathsep.join(secrets), "AETHER_AGENT": "1"}

    def peer_ok(self, addr) -> bool:
        """Only this machine reaches the core (a proxy in front runs on it too), unless settings.json allow_remote is true."""
        try:
            a = ipaddress.ip_address(str(addr).split("%")[0])
            if (a.ipv4_mapped if a.version == 6 and a.ipv4_mapped else a).is_loopback:
                return True
        except ValueError:
            pass
        return bool(self.settings.get()[0].get("allow_remote"))

    def token_files(self) -> list:
        """The token files of private extension repositories (settings.json extensions token_file): secrets, as the Vertex key."""
        return [str(Path(r["token_file"]).expanduser()) for r in self.settings.get()[0].get("repos") or [] if r.get("token_file")]

    def variants(self, a: dict) -> list:
        """One agent, several settings: the manifest's variants, then this machine's (settings.json agents.<id>.variants; the same id wins)."""
        own = {v["id"]: v for v in (self.settings.get()[0].get("agents") or {}).get(a["id"], {}).get("variants") or []}
        return [own.pop(v["id"], v) for v in a.get("variants") or []] + list(own.values())

    def variant_of(self, agent: str, want=None) -> str:
        """The variant a send uses: the one asked for, else the one last picked under Send ▾ (config.json variant), else the one marked default,
        else "" (the agent as it is)."""
        a = self.ext()["agent"].get(agent)
        ids = [v["id"] for v in self.variants(a)] if a else []
        if want is not None:
            want = str(want or "")
            if want and want not in ids:
                raise ValueError(f"{a['label'] if a else agent} has no setting {want!r}")
            return want
        cur = (self.config.get("variant") or {}).get(agent, "")
        return cur if cur in ids else next((v["id"] for v in self.variants(a) if v.get("default")), "") if a else ""

    def job_env(self, agent: str, variant: str) -> dict:
        """What one job of this agent adds to agent_env: settings.json agents.<id>.env, then its variant's env (the core's own names never)."""
        a = self.ext()["agent"].get(agent)
        env = dict((self.settings.get()[0].get("agents") or {}).get(agent, {}).get("env") or {})
        for v in self.variants(a) if a and variant else []:
            if v["id"] == variant:
                env |= v["env"]
        return {k: x for k, x in env.items() if k not in settings.RESERVED_ENV}

    # ---- ⚙ Settings: extensions (folders and Git repositories), agents, previews ―― the person's, on the page ----
    def github_state(self) -> dict:
        raw = self._settings_raw()
        gh = raw.get("github") if isinstance(raw.get("github"), dict) else {}
        return {
            "accounts": github.list_accounts(self.keys_dir()),
            "client_id": str(gh.get("client_id") or github.DEFAULT_CLIENT_ID or ""),
            "host": str(gh.get("host") or "github.com"),
            "has_default": bool(github.DEFAULT_CLIENT_ID),
        }

    def github_start(self, b: dict) -> dict:
        st = self.github_state()
        cid = str(b.get("client_id") or "").strip() or st["client_id"]
        host = str(b.get("host") or "").strip() or st["host"] or "github.com"
        scope = str(b["scope"]).strip() if "scope" in b and b["scope"] is not None else None
        flow = github.start_device_flow(cid, host, scope)
        now = time.time()
        with self._gh_lock:
            self.gh_pending = {k: v for k, v in self.gh_pending.items() if v["expires_at"] > now}
            self.gh_pending[flow["flow"]] = flow
        return {
            "flow": flow["flow"],
            "user_code": flow["user_code"],
            "verification_uri": flow["verification_uri"],
            "expires_in": max(1, int(flow["expires_at"] - now)),
            "interval": flow["interval"],
            "client_id": flow["client_id"],
            "host": flow["host"],
        }

    def github_poll(self, b: dict) -> dict:
        fid = str(b.get("flow") or "").strip()
        with self._gh_lock:
            flow = self.gh_pending.get(fid)
        if not flow:
            return {"status": "error", "error": "no pending GitHub sign-in (start again)"}
        r = github.poll_device_flow(flow)
        if r["status"] == "error":
            with self._gh_lock:
                self.gh_pending.pop(fid, None)
            return r
        if r["status"] != "ok":
            return {"status": r["status"], "interval": r["interval"]}
        with self._gh_lock:
            self.gh_pending.pop(fid, None)
        r["record"]["id"] = github.account_slot(self.keys_dir(), r["record"])   # a GitHub App's and an OAuth App's sign-in of one person sit side by side
        info = github.save_account(self.keys_dir(), r["record"])
        with self._cfg_lock:
            raw = self._settings_raw()
            gh = dict(raw.get("github") or {}) if isinstance(raw.get("github"), dict) else {}
            if flow["client_id"] != github.DEFAULT_CLIENT_ID or gh.get("client_id"):
                gh["client_id"] = flow["client_id"]
            if flow["host"] != "github.com" or gh.get("host"):
                gh["host"] = flow["host"]
            if gh:
                raw["github"] = gh
                self._write_settings(raw)
        print(f"[github] signed in on the page as @{info['login']} ({info['host']})", flush=True)
        return {"status": "ok", "account": info, "github": self.github_state()}

    def github_cancel(self, b: dict) -> dict:
        fid = str(b.get("flow") or "").strip()
        with self._gh_lock:
            self.gh_pending.pop(fid, None)
        return {"ok": True}

    def github_logout(self, b: dict) -> dict:
        acc = str(b.get("account") or "").strip()
        if not acc:
            raise ValueError("account is required")
        github.remove_account(self.keys_dir(), acc)
        print(f"[github] signed out on the page: {acc}", flush=True)
        return {"github": self.github_state()}

    def github_repos(self, account: str) -> dict:
        acc = str(account or "").strip()
        if not acc:
            accs = github.list_accounts(self.keys_dir())
            if not accs:
                raise ValueError("sign in to GitHub first")
            acc = accs[0]["id"]
        return {"account": acc, "repos": github.list_repos(self.keys_dir(), acc)}

    def settings_form(self) -> dict:
        """What ⚙ Settings shows: each extensions entry with its state, and every agent and preview found (turned off ones too)."""
        raw, s = self._settings_raw(), self.settings.get()[0]
        repos, e = self.data / "repos", self.ext()
        rows = []
        for x in raw.get("extensions") or [] if isinstance(raw.get("extensions"), list) else []:
            r = settings.repo_spec(x)
            if r:
                st = self.repo_state.get(r["name"]) or {}
                root = settings.repo_root(r, repos, self.ws)
                cloned = bool(root and (root / ".git").is_dir())
                ext_dir = settings.repo_dir(r, repos, self.ws) if cloned else None
                auth = ("github" if r.get("github") else "token_env" if r.get("token_env") else "token_file" if r.get("token_file")
                        else "ssh" if r["url"].startswith(("git@", "ssh://")) else "none")
                rows.append({"entry": x, "name": r["name"], "repo": r["url"], "branch": r.get("branch", ""), "path": r.get("path", ""),
                             "writable": bool(r.get("writable")),
                             "auth": auth, "github": r.get("github", ""), "token_env": r.get("token_env", ""),
                             "token": Path(r["token_file"]).name if r.get("token_file") else "",
                             "folder": str(ext_dir) if ext_dir else "",
                             "state": st.get("state") or ("ok" if cloned else "waiting"), "message": st.get("message", ""), "at": st.get("at", 0),
                             "git": settings.repo_status(r, repos, workspace=self.ws), "checked": self.repo_news.get(r["name"], {})})
            else:
                p = Path(str(x)).expanduser()
                rows.append({"entry": x, "folder": str(p), "state": "ok" if p.is_dir() else "failed", "message": "" if p.is_dir() else "no such folder"})
        per = {"agents": s.get("agents") or {}, "previews": s.get("previews") or {}}
        ag = [{"id": a["id"], "label": a["label"], "icon": extensions.icon_url(a), "folder": str(a["dir"]), "spare": bool(a.get("spare")),
               "off": bool(a.get("off")), "disabled": "" if a.get("off") else a.get("disabled", ""),
               "env": per["agents"].get(a["id"], {}).get("env") or {}, "variants": self.variants(a),
               "own": [v["id"] for v in per["agents"].get(a["id"], {}).get("variants") or []]}   # own: the ones this machine added (the rest come with the agent)
              for a in e["agent"].values()]
        pv = [{"id": p["id"], "label": p["label"], "match": p["match"], "folder": str(p["dir"]), "spare": bool(p.get("spare")), "off": off}
              for off, group in ((False, e["preview"]), (True, e["off"]["preview"])) for p in group.values()]
        return {"settings": str(self.settings.path), "workspace": str(self.ws or ""), "extensions": rows, "agents": ag, "previews": sorted(pv, key=lambda p: p["label"].lower()),
                "tokens": sorted(p.name for p in self.keys_dir().glob("*.token")) if self.keys_dir().is_dir() else [],
                "github": self.github_state(), "errors": e["errors"]}

    def _write_settings(self, raw: dict):
        path = self.settings.path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def set_settings(self, b: dict) -> dict:
        """The person, on the page: settings.json extensions (folders and Git repositories, whole list), agents.<id> / previews.<id>
        (off, env, variants; one extension at a time). Checked as the core reads it: an entry it would skip is refused here."""
        bad_keys = sorted(set(b) - {"extensions", "agent", "preview"})
        if bad_keys:
            raise ValueError(f"not a setting this page changes: {', '.join(bad_keys)}")
        with self._cfg_lock:
            raw = self._settings_raw()
            if "extensions" in b:
                ext = b["extensions"]
                if not isinstance(ext, list):
                    raise ValueError("extensions must be a list")
                for x in ext:
                    if isinstance(x, dict) and x.get("token_file") and not Path(str(x["token_file"])).is_absolute():   # a token brought in on the page: by name
                        x["token_file"] = str(self.keys_dir() / Path(str(x["token_file"])).name)
                bad = settings.parse({"extensions": [x for x in ext if not settings.repo_spec(x)]})[1]
                names = set()
                for x in ext:
                    if isinstance(x, dict) and "writable" in x and not isinstance(x["writable"], bool):
                        bad.append("extensions: writable must be true or false")
                    if isinstance(x, dict) and x.get("folder") is not None:
                        bad += settings.parse({"extensions": [x]}, workspace=self.ws)[1]
                    r = settings.repo_spec(x)
                    if r and r["name"] in names:
                        bad.append(f"extensions: {r['url']} is in the list twice")
                    if r:
                        names.add(r["name"])
                    if isinstance(x, dict) and not r:
                        bad.append(f"extensions: {x!r} needs repo (a Git URL)")
                    if r and r.get("token_env") and not settings.ENV_NAME.fullmatch(r["token_env"]):
                        bad.append(f"extensions: token_env {r['token_env']!r} is not an environment variable name")
                    if r and r.get("token_file") and not Path(r["token_file"]).expanduser().is_file():
                        bad.append(f"extensions: no token file {Path(r['token_file']).name}")
                    if r and r.get("github") and not github.has_account(self.keys_dir(), r["github"]):
                        bad.append(f"extensions: GitHub account {r['github']!r} is not signed in")
                if bad:
                    raise ValueError("; ".join(bad))
                raw["extensions"] = ext
            for kind, key in (("agent", "agents"), ("preview", "previews")):
                if kind not in b:
                    continue
                x = b[kind]
                if not (isinstance(x, dict) and isinstance(x.get("id"), str) and extensions.ID.match(x["id"])):
                    raise ValueError(f'{kind} must be {{"id": "…", "off"?: true, …}}')
                cur = dict((raw.get(key) or {}).get(x["id"]) or {})
                for k in ("off", *(("env", "variants") if kind == "agent" else ())):
                    if k in x:
                        cur[k] = x[k]
                if not cur.get("off"):
                    cur.pop("off", None)
                for k in ("env", "variants"):
                    if k in cur and not cur[k]:
                        cur.pop(k)
                bad = settings.parse({key: {x["id"]: cur}})[1]
                if bad:
                    raise ValueError("; ".join(bad))
                group = {**(raw.get(key) or {}), x["id"]: cur}
                raw[key] = {k: v for k, v in group.items() if v}
                if not raw[key]:
                    raw.pop(key)
            self._write_settings(raw)
        if "extensions" in b:
            self.sync_repos(wait=False)   # a repository just added is cloned beside the requests; the page polls the state
        return self.settings_form()

    def add_token(self, name: str, body: bytes) -> dict:
        """A token for a private repository, pasted on the page → <data>/keys/<name>.token (0600; never shown, served or given to agents)."""
        name = re.sub(r"\.token$", "", Path(str(name or "")).name)
        if not re.fullmatch(r"[\w.-]{1,60}", name):
            raise ValueError("the token's name: letters, digits, . _ -")
        tok = body.decode("utf-8", "replace").strip()
        if not tok or len(tok) > 1000 or any(c.isspace() or not c.isprintable() for c in tok):
            raise ValueError("paste the token alone (one line, no spaces)")
        kd = self.keys_dir()
        kd.mkdir(parents=True, exist_ok=True)
        os.chmod(kd, 0o700)
        f = kd / f"{name}.token"
        tmp = kd / f".{name}.token.tmp"
        handle = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w") as fh:
            fh.write(tok + "\n")
        tmp.replace(f)
        return {**self.settings_form(), "token_saved": f.name}

    def sync_repos(self, wait: bool = True, only: str = "") -> dict:
        """Clone or pull every Git repository in settings.json extensions (only: one by name). wait=False: in a thread, the state in settings_form."""
        specs = [r for r in self.settings.get()[0].get("repos") or [] if not only or r["name"] == only]
        if not specs:
            return {}
        for r in specs:
            self.repo_state[r["name"]] = {**self.repo_state.get(r["name"], {}), "state": "syncing"}

        def go():
            with self._sync_lock:   # one git at a time per repository folder
                env, ws = self.settings.get()[0]["env"], self.ws
                for r in specs:
                    msg = settings.sync_repo(r, self.data / "repos", env, data_dir=self.data, workspace=ws)
                    self.repo_state[r["name"]] = {"state": "failed" if msg else "ok", "message": msg, "at": time.time()}
                    self.repo_news[r["name"]] = {**self.repo_news.get(r["name"], {}), "behind": settings.repo_status(r, self.data / "repos", workspace=ws).get("behind", 0)}
                    if msg:
                        print(f"[extensions] {r['url']}: {msg}", flush=True)
                self.settings.invalidate()
                self._ext_at = None
                self._out = (0, 0.0)   # what waits to go out is read again
        if wait:
            go()
        else:
            threading.Thread(target=go, daemon=True).start()
        return dict(self.repo_state)

    def check_repos(self, only: str = "") -> dict:
        """⚙ Settings' badge: git fetch every Git repository (only: one by name) and count the commits its clone does not have yet.
        Nothing in the clone changes ―― Sync pulls them. → {name: {behind, at, error}}"""
        specs = [r for r in self.settings.get()[0].get("repos") or [] if not only or r["name"] == only]
        with self._sync_lock:
            env, ws = self.settings.get()[0]["env"], self.ws
            for r in specs:
                err = settings.fetch_repo(r, self.data / "repos", env, data_dir=self.data, workspace=ws)
                self.repo_news[r["name"]] = {"behind": settings.repo_status(r, self.data / "repos", workspace=ws).get("behind", 0), "at": time.time(), "error": err}
        known = {r["name"] for r in self.settings.get()[0].get("repos") or []}
        self.repo_news = {k: v for k, v in self.repo_news.items() if k in known}   # a repository taken off the list counts no more
        self._out = (0, 0.0)
        return dict(self.repo_news)

    def ext_outgoing(self) -> int:
        """What waits to go out of the clones: commits not pushed, plus 1 for a clone with changes not committed (Push sends both).
        Read again at most every 30 s (/api/poll asks every few seconds), and at once after a Push, a Sync, a check or a settings change."""
        now = time.time()
        if now - self._out[1] < 30:
            return self._out[0]
        repos = self.data / "repos"
        n = 0
        for r in self.settings.get()[0].get("repos") or []:
            st = settings.repo_status(r, repos)
            n += int(st.get("ahead") or 0) + (1 if st.get("changed") else 0)
        self._out = (n, now)
        return n

    def ext_updates(self) -> int:
        """Commits waiting in the listed repositories, from the last check (cheap: /api/poll asks it every few seconds)."""
        known = {r["name"] for r in self.settings.get()[0].get("repos") or []}
        return sum(int(v.get("behind") or 0) for k, v in self.repo_news.items() if k in known)

    def core_install(self) -> dict:
        return update.detect_install(self.core_source, direct_url=self.core_direct_url, python=self.core_python)

    def core_updates(self) -> int:
        n = self.core_news or {}
        return max(1, int(n.get("behind") or 0)) if n.get("available") else 0

    def code_changed(self) -> bool:
        """The core's Python on disk is not what this process runs (a pip install or git pull from a terminal while it ran): a restart
        runs it. --reload swaps it in by itself. Read again at most every 30 s (/api/poll asks every few seconds)."""
        now = time.time()
        if now - self._code_seen[1] >= 30:
            self._code_seen = (not self.auto_reload and reload.stamp() != self.code_stamp, now)
        return self._code_seen[0]

    def restart_core(self) -> dict:
        """The person's Restart on Settings › Core: run the code on disk, the running jobs handed over (as Update & restart)."""
        if self.restart_argv is None and self.execv is os.execv:
            raise ValueError("this AetherRSI cannot restart itself: stop it and start it again")
        with self._core_lock:
            if self.core_update_state.get("state") in ("updating", "restarting"):
                return self.core_state()
            self.core_update_state = {"state": "restarting", "message": "Restarting AetherRSI…", "log": "", "at": time.time()}
        threading.Thread(target=self._restart_core, args=("",), daemon=True).start()
        return self.core_state()

    def core_update_badge(self) -> dict:
        n = self.core_news or {}
        with self._core_lock:
            st = str(self.core_update_state.get("state") or "idle")
        return {
            "available": bool(n.get("available")),
            "behind": self.core_updates(),
            "version": str(n.get("latest_version") or ""),
            "commit": str(n.get("remote_commit") or "")[:7],
            "kind": str(n.get("kind") or ("source" if self.core_source else self.core_install().get("kind")) or ""),
            "state": st,
            "restart": self.code_changed(),
        }

    def core_state(self) -> dict:
        with self._core_lock:
            st = dict(self.core_update_state)
        return {
            "install": self.core_install(),
            "news": dict(self.core_news),
            "update": st,
            "can_restart": self.restart_argv is not None or self.execv is not os.execv,
            "boot": self.boot,
            "code_changed": self.code_changed(),
        }

    def check_core(self) -> dict:
        """Check PyPI or the installed pip Git repository for core updates without modifying anything."""
        inst = self.core_install()
        self.core_news = update.check_core(inst)
        return self.core_state()

    def _restart_core(self, tail: str, wait: bool = False):
        """execv the core again with the running jobs handed over (AETHER_HANDOFF), after an Update or a Pull that brought new code."""
        if not wait:
            time.sleep(0.35)
        hand = None
        for _ in range(10):
            try:
                hand = self.runner.handoff()
                break
            except TimeoutError:
                time.sleep(0.5)
        if hand is None:
            with self._core_lock:
                self.core_update_state = {"state": "restarted", "message": "Updated, but a running job did not pause. Restart AetherRSI manually.", "log": tail, "at": time.time()}
            return
        os.environ["AETHER_HANDOFF"] = json.dumps(hand)
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        if self.on_restart:
            try:
                self.on_restart()
            except OSError:
                pass
        try:
            self.execv(self.core_python, [self.core_python, "-m", "aether", *(self.restart_argv or [])])
        except OSError as e:
            os.environ.pop("AETHER_HANDOFF", None)
            self.runner.release()
            with self._core_lock:
                self.core_update_state = {"state": "failed", "message": f"Updated, but restart failed: {e}", "log": tail, "at": time.time()}

    def update_core(self, wait: bool = False) -> dict:
        """Upgrade a pip-installed core (PyPI or git+<repo>) and execv-restart with running-job handoff."""
        inst = self.core_install()
        if not inst.get("updatable"):
            raise ValueError(inst.get("reason") or "core update is not available for this install")
        with self._core_lock:
            if self.core_update_state.get("state") in ("updating", "restarting"):
                return self.core_state()
            self.core_update_state = {"state": "updating", "message": "Running pip install…", "log": "", "at": time.time()}

        def go():
            try:
                ok, tail = update.run_upgrade(inst, python=self.core_python)
            except Exception as e:
                with self._core_lock:
                    self.core_update_state = {"state": "failed", "message": str(e), "log": "", "at": time.time()}
                return
            if not ok:
                with self._core_lock:
                    self.core_update_state = {"state": "failed", "message": "pip install failed", "log": tail, "at": time.time()}
                print(f"[core-update] pip failed:\n{tail}", flush=True)
                return
            if self.restart_argv is None and self.execv is os.execv:
                with self._core_lock:
                    self.core_update_state = {"state": "restarted", "message": "Updated. Restart AetherRSI to use the new version.", "log": tail, "at": time.time()}
                return
            with self._core_lock:
                self.core_update_state = {"state": "restarting", "message": "Updated. Restarting AetherRSI…", "log": tail, "at": time.time()}
            self._restart_core(tail, wait)

        if wait:
            go()
        else:
            threading.Thread(target=go, daemon=True).start()
        return self.core_state()

    def updates(self) -> int:
        """Extension commits waiting + core update indicator (cheap: /api/poll asks it every few seconds)."""
        return self.ext_updates() + self.core_updates()

    def check_loop(self, minutes: float):
        """Check extension repositories and pip-installed core every `minutes` (AETHER_REPO_CHECK, default 15; 0: never)."""
        if minutes <= 0:
            return

        def go():
            time.sleep(60)
            while True:
                try:
                    self.check_repos()
                except Exception as e:  # noqa: BLE001 ―― a failed check must not end the loop
                    print(f"[extensions] check failed: {e!r}", flush=True)
                try:
                    self.check_core()
                except Exception as e:  # noqa: BLE001 ―― a failed check must not end the loop
                    print(f"[core-update] check failed: {e!r}", flush=True)
                time.sleep(minutes * 60)
        threading.Thread(target=go, daemon=True).start()

    def push_repo(self, b: dict) -> dict:
        """The person's Push on ⚙ Settings: commit what changed in one clone (message) and push it → GET's answer + {pushed, committed}."""
        name = str(b.get("name") or "")
        spec = next((r for r in self.settings.get()[0].get("repos") or [] if r["name"] == name), None)
        if not spec:
            raise ValueError(f"no repository {name!r} in the list")
        with self._sync_lock:
            try:
                done = settings.push_repo(spec, self.data / "repos", self.settings.get()[0]["env"], str(b.get("message") or ""), data_dir=self.data, workspace=self.ws)
            except ValueError as e:
                self.repo_state[name] = {**self.repo_state.get(name, {}), "state": "failed", "message": f"push: {e}", "at": time.time()}
                print(f"[extensions] push {spec['url']}: {e}", flush=True)
                raise
            self.repo_state[name] = {"state": "ok", "message": "", "at": time.time()}
            self._out = (0, 0.0)
        print(f"[extensions] pushed {spec['url']}: {done['pushed']} commit(s)", flush=True)
        return {**self.settings_form(), **done}

    def set_place(self, b: dict) -> dict:
        """⚙ › a repository's row: read-only (<data>/repos/<name>) ⇄ writable (<workspace>/extensions/<name>). The clone moves as it is
        (commits and changes not pushed go with it); none yet: it is cloned where it now belongs. → GET's answer + {moved, folder}"""
        name, want = str(b.get("name") or ""), b.get("writable")
        if not isinstance(want, bool):
            raise ValueError("writable must be true or false")
        ws = self.need_ws()
        with self._sync_lock, self._cfg_lock:
            raw = self._settings_raw()
            ext = list(raw.get("extensions") or [])
            k = next((i for i, x in enumerate(ext) if (settings.repo_spec(x) or {}).get("name") == name), None)
            if k is None:
                raise ValueError(f"no repository {name!r} in the list")
            x = ext[k]
            entry = dict(x) if isinstance(x, dict) else {"repo": settings.repo_spec(x)["url"], **({"branch": settings.repo_spec(x)["branch"]} if settings.repo_spec(x).get("branch") else {})}
            if entry.get("folder"):
                raise ValueError("it is linked where it is in the workspace (folder): take it off the list instead")
            old = settings.repo_root(settings.repo_spec(entry), self.data / "repos", ws)
            if want:
                entry["writable"] = True
            else:
                entry.pop("writable", None)
            new = settings.repo_root(settings.repo_spec(entry), self.data / "repos", ws)
            if old == new:
                return {**self.settings_form(), "moved": False, "folder": str(new)}
            adopted = new.exists()
            if adopted and not settings.same_repo(settings.clone_of(new), entry["repo"]):
                raise ValueError(f"{new} is there already and is not a clone of {entry['repo']}: move it away first")
            moved = False   # a clone of this repository there already: it is used as it is; the other clone stays where it was
            if old.exists() and not adopted:
                new.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(new))
                moved = True
            ext[k] = entry
            raw["extensions"] = ext
            self._write_settings(raw)
        self.settings.invalidate()
        self._ext_at = None
        print(f"[extensions] {entry['repo']}: {'writable' if want else 'read-only'} now ({new}{', the clone there already' if adopted else ''})", flush=True)
        if not moved:
            self.sync_repos(wait=False, only=name)
        return {**self.settings_form(), "moved": moved, "adopted": adopted, "folder": str(new)}

    def repo_where(self, rel: str) -> dict:
        """An app's ⬇ ▾ Push / Pull: the listed repository this workspace folder goes to ―― the writable clone that holds it, or a mirror
        (the folder copied into a clone's sub folder and pushed) → {name, repo, github, git, mirror?}; else {name: ""} with what helps link it:
        origin (the folder's own Git remote, without credentials), inside (the clone it sits in), candidates (listed repositories, empty first)."""
        ws = self.need_ws()
        p = files.resolve(ws, rel, self.deny())
        out = {"path": rel, "accounts": len(github.list_accounts(self.keys_dir()))}
        specs = self.settings.get()[0].get("repos") or []
        best = None
        for r in specs:
            root = settings.repo_root(r, self.data / "repos", ws)
            if root and r.get("writable") and (root.resolve() == p or root.resolve() in p.parents):
                if not best or len(str(root)) > len(str(best[1])):
                    best = (r, root)
        mirror = None
        if not best:
            for r in specs:
                for m in r.get("mirror") or []:
                    f = (ws / m["from"]).resolve()
                    if f == p or f in p.parents:
                        mirror, best = m, (r, None)
        if best:
            r = best[0]
            return {**out, "name": r["name"], "repo": r["url"], "github": r.get("github", ""), "git": settings.repo_status(r, self.data / "repos", workspace=ws),
                    "state": self.repo_state.get(r["name"], {}).get("state", ""), **({"mirror": mirror} if mirror else {})}
        root = gitdir.clone_root(p, ws)
        g = gitdir.info(root) if root else {}
        if g.get("upstream"):   # a clone of its own that knows where it pulls from: Pull / Push take it as it is (what links it stays below)
            out["clone"] = {"root": "" if root == ws else str(root.relative_to(ws)), **g}
        origin = ""
        for d in (p, *p.parents):
            if d != ws and ws not in d.parents:
                break
            if (d / ".git").exists():
                if d == p:
                    url = subprocess.run(["git", "-C", str(d), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
                    origin = re.sub(r"^(\w+://)[^/@]*@", r"\1", url)   # never a token someone put in the URL
                else:
                    out["inside"] = str(d.relative_to(ws))   # a folder inside another clone: link that clone instead
                break
        cands = []
        for r in specs:
            if r.get("folder"):
                continue
            root = settings.repo_root(r, self.data / "repos", ws)
            cloned = bool(root and (root / ".git").is_dir())
            cands.append({"name": r["name"], "repo": r["url"], "github": r.get("github", ""), "writable": bool(r.get("writable")),
                          "empty": cloned and not settings.head_of(root)})
        cands.sort(key=lambda c: (not c["empty"], c["name"]))
        return {**out, "name": "", "origin": origin, "candidates": cands}

    def _clone_of(self, rel: str) -> tuple:
        ws = self.need_ws()
        root = gitdir.clone_root(files.resolve(ws, rel, self.deny()), ws)
        if not root:
            raise ValueError(f"{rel or 'the workspace'} is not in a Git clone: make or link a repository for it first")
        return root, gitdir.info(root)

    def git_pull(self, b: dict) -> dict:
        """⬇ ▾ Pull of a folder that is (or sits in) a clone of its own: merge its upstream in. The running core's Python among what came:
        code_changed is read again at once (Settings › Core › Restart), --reload swaps it in by itself."""
        root, g = self._clone_of(str(b.get("path") or ""))
        with self._git_lock:
            done = gitdir.pull(root, g)
        core = self.core_repo.resolve()
        changed = any(f.endswith(".py") and (root / f).resolve().is_relative_to(core / "aether") for f in done["files"])
        if changed:
            self._code_seen = (False, 0.0)
        print(f"[git] pulled {g['upstream']} into {root}: {done['pulled']} commit(s){' (merged)' if done['merged'] else ''}", flush=True)
        return {"pull": done, "core": {"changed": changed, "auto_reload": self.auto_reload,
                                        "can_restart": self.restart_argv is not None or self.execv is not os.execv}}

    def git_push(self, b: dict) -> dict:
        """⬇ ▾ Push of a folder that is (or sits in) a clone of its own: commit what changed (message) and push its branch."""
        root, g = self._clone_of(str(b.get("path") or ""))
        with self._git_lock:
            done = gitdir.push(root, g, str(b.get("message") or ""))
        print(f"[git] pushed {root} to {g['push_to']}: {done['pushed']} commit(s)", flush=True)
        return {"push": done}

    def _fill(self, name: str, src: Path, sub: str, message: str, move: bool, keep: bool = True) -> dict:
        """A workspace folder into a listed clone (<clone>/<sub>) and pushed. keep: the folder stays and is remembered (mirror: Push / Pull
        from its ⬇ ▾ copy it again); move: it goes once pushed (its clone of its own cannot go: its history would be lost) → {committed, pushed, moved, files}"""
        ws = self.need_ws()
        spec = next((r for r in self.settings.get()[0].get("repos") or [] if r["name"] == name), None)
        root = settings.repo_root(spec, self.data / "repos", ws) if spec else None
        if not root or not (root / ".git").is_dir():
            raise ValueError("the repository is not cloned yet: Sync it first")
        if root == src or root in src.parents or src in root.parents:
            raise ValueError("the folder and the clone hold one another: choose the app's own folder")
        if move and (src / ".git").exists():
            raise ValueError("that folder is a Git clone of its own: it cannot be moved (its history would be lost) ―― leave Move unticked")
        n = settings.mirror_in(src, root, sub)
        rel = str(src.relative_to(ws))
        if keep and not move:
            with self._cfg_lock:
                raw = self._settings_raw()
                ext = list(raw.get("extensions") or [])
                for i, x in enumerate(ext):
                    r = settings.repo_spec(x)
                    if r and r["name"] == name:
                        e = dict(x) if isinstance(x, dict) else {"repo": r["url"], **({"branch": r["branch"]} if r.get("branch") else {})}
                        e["mirror"] = [*(m for m in (e.get("mirror") or []) if isinstance(m, dict) and m.get("from") != rel), {"from": rel, "to": sub}]
                        ext[i] = e
                raw["extensions"] = ext
                self._write_settings(raw)
            self.settings.invalidate()
        if not settings.mirror_dirty(root, sub) and not (settings.repo_status(spec, self.data / "repos", workspace=ws).get("ahead")):
            return {"committed": 0, "pushed": 0, "moved": False, "files": n}
        try:
            done = self.push_repo({"name": name, "message": message})
        except ValueError:
            settings.mirror_undo(root, sub)   # what was copied in does not linger in the clone: the folder is as it was, the next Push copies again
            raise
        out = {"committed": done["committed"], "pushed": done["pushed"], "moved": False, "files": n}
        if move and done["pushed"]:
            shutil.rmtree(src)
            out["moved"] = True
        return out

    def mirror_repo(self, b: dict) -> dict:
        """An app's ⬇ ▾ Push / Pull for a folder remembered as a mirror: Push copies it into its clone's sub folder and pushes; Pull refuses
        while the folder has changes not pushed, else pulls and brings what changed there back into the folder → GET's answer + {op, files, pushed, committed}"""
        op, rel = str(b.get("op") or ""), str(b.get("path") or "")
        if op not in ("push", "pull"):
            raise ValueError('op is "push" or "pull"')
        w = self.repo_where(rel)
        if not w.get("mirror"):
            raise ValueError(f"{rel} is not linked to a repository: link it in ⚙ › Extensions › New repo")
        ws, m, name = self.need_ws(), w["mirror"], w["name"]
        src = files.resolve(ws, m["from"], self.deny())
        spec = next(r for r in self.settings.get()[0].get("repos") or [] if r["name"] == name)
        root = settings.repo_root(spec, self.data / "repos", ws)
        if op == "push":
            msg = str(b.get("message") or "").strip() or f"Update {src.name}"
            return {**self.settings_form(), "op": op, **self._fill(name, src, m["to"], msg, move=False, keep=False)}
        with self._sync_lock:
            settings.mirror_in(src, root, m["to"])
            dirty = settings.mirror_dirty(root, m["to"])
            settings.mirror_undo(root, m["to"])
            if dirty:
                raise ValueError(f"{m['from']} has {len(dirty)} change(s) not pushed yet ({', '.join(dirty[:3])}{'…' if len(dirty) > 3 else ''}): Push first, then Pull")
            old = settings.head_of(root)
            msg = settings.sync_repo(spec, self.data / "repos", self.settings.get()[0]["env"], data_dir=self.data, workspace=ws)
            self.repo_state[name] = {"state": "failed" if msg else "ok", "message": msg, "at": time.time()}
            if msg:
                raise ValueError(msg)
            new = settings.head_of(root)
            n = settings.mirror_out(root, m["to"], src, old, new) if new and new != old else 0
        self._ext_at = None
        return {**self.settings_form(), "op": op, "files": n, "pushed": 0, "committed": 0}

    def create_repo(self, b: dict) -> dict:
        """⚙ › New repo: GitHub makes an empty repository for the sign-in (owner: an organization), the list gets it as writable
        (<workspace>/extensions/<owner>-<name>), it is cloned, and a folder of the workspace (source) is copied in (sub: a folder in the
        repository, "" its top) and pushed; the folder is remembered (its ⬇ ▾ Push / Pull copy again), or with move it goes once pushed.
        url: an existing repository instead (link_repo). → GET's answer + {created, html_url, committed, pushed, moved}"""
        if str(b.get("url") or "").strip():
            return self.link_repo(b)
        bad_keys = sorted(set(b) - {"account", "name", "private", "owner", "description", "source", "message", "move", "url", "sub"})
        if bad_keys:
            raise ValueError(f"not a field of a new repository: {', '.join(bad_keys)}")
        ws, kd = self.need_ws(), self.keys_dir()
        acc, name, owner = (str(b.get(k) or "").strip() for k in ("account", "name", "owner"))
        sub = settings.safe_rel(str(b.get("sub") or ""))
        if not acc or not github.has_account(kd, acc):
            raise ValueError("sign in to GitHub first (⚙ Settings › Extensions)")
        if not github.REPO_NAME_RE.fullmatch(name) or name in (".", ".."):
            raise ValueError("the repository's name: letters, digits, . _ - (up to 100)")
        src = None
        if b.get("source"):
            src = files.resolve(ws, str(b["source"]), self.deny())
            if src == ws or not src.is_dir():
                raise ValueError("what goes in: one folder of the workspace (not the workspace itself)")
            if b.get("move") is True and (src / ".git").exists():
                raise ValueError("that folder is a Git clone of its own: it cannot be moved (its history would be lost) ―― leave Move unticked")
        rec = github.load_account(kd, acc)
        planned = settings.repo_spec({"repo": f"https://{rec.get('host') or 'github.com'}/{owner or rec.get('login') or acc}/{name}.git", "writable": True})
        target = settings.repo_root(planned, self.data / "repos", ws)
        if target.exists():
            raise ValueError(f"extensions/{planned['name']} is there already: move it away or choose another name")
        if src and src in target.parents:
            raise ValueError("the clone would land inside that folder: choose the app's own folder")
        created = github.create_repo(kd, acc, name, private=b.get("private") is not False, owner=owner, description=str(b.get("description") or ""))
        print(f"[extensions] created {created['full_name']} for @{acc}", flush=True)
        entry = {"repo": created["clone_url"], "github": acc, "writable": True}
        spec = settings.repo_spec(entry)
        with self._cfg_lock:
            raw = self._settings_raw()
            ext = list(raw.get("extensions") or [])
            if not any((settings.repo_spec(x) or {}).get("name") == spec["name"] for x in ext):
                ext.append(entry)
            raw["extensions"] = ext
            self._write_settings(raw)
        self.settings.invalidate()
        out = {"created": created["full_name"], "html_url": created["html_url"], "committed": 0, "pushed": 0, "moved": False}
        self.sync_repos(wait=True, only=spec["name"])
        st = self.repo_state.get(spec["name"]) or {}
        if st.get("state") == "failed":
            raise ValueError(f"created {created['full_name']}, but not cloned: {st.get('message')} (Sync it in the list)")
        if src:
            try:
                out |= self._fill(spec["name"], src, sub, str(b.get("message") or "").strip() or "Initial commit", move=b.get("move") is True)
            except ValueError as e:
                raise ValueError(f"created {created['full_name']}, but not pushed: {e}") from e
        self._ext_at = None
        return {**self.settings_form(), **out}

    def link_repo(self, b: dict) -> dict:
        """⚙ › New repo with an existing repository (url). A workspace folder that is a clone of it already is listed where it is (folder),
        nothing copied. Else the repository ―― one in the list already, or added now (writable, cloned into extensions/<owner>-<repo>) ――
        gets the folder copied into its sub folder and pushed, and the folder is remembered (mirror) unless move.
        → GET's answer + {linked, committed, pushed, moved, in_place}"""
        bad_keys = sorted(set(b) - {"account", "url", "source", "message", "move", "name", "owner", "private", "description", "sub"})
        if bad_keys:
            raise ValueError(f"not a field of a repository to link: {', '.join(bad_keys)}")
        ws, kd = self.need_ws(), self.keys_dir()
        url, acc = str(b.get("url") or "").strip(), str(b.get("account") or "").strip()
        sub = settings.safe_rel(str(b.get("sub") or ""))
        listed = next((r for r in self.settings.get()[0].get("repos") or [] if settings.same_repo(r["url"], url)), None)
        if not listed and not url.startswith(settings.REPO_SCHEMES) and not url.endswith(".git"):
            raise ValueError("the repository: its URL (https://github.com/owner/repo, git@github.com:owner/repo.git)")
        src = files.resolve(ws, str(b.get("source") or ""), self.deny()) if b.get("source") else None
        if src is not None and (src == ws or not src.is_dir()):
            raise ValueError("what goes in: one folder of the workspace (not the workspace itself)")
        origin = settings.clone_of(src) if src is not None else ""
        if settings.same_repo(origin, url):   # the folder is that repository's clone: listed where it is
            if listed:
                raise ValueError(f"{url} is in the list already (as {listed['name']}): take that one off first to link this clone instead")
            entry = {"repo": url, **({"github": acc} if acc else {}), "writable": True, "folder": str(src.relative_to(ws))}
            with self._cfg_lock:
                raw = self._settings_raw()
                raw["extensions"] = [*(raw.get("extensions") or []), entry]
                self._write_settings(raw)
            self.settings.invalidate()
            self._ext_at = None
            return {**self.settings_form(), "linked": url, "committed": 0, "pushed": 0, "moved": False, "in_place": True}
        if listed:
            spec = listed
        else:
            if acc and not github.has_account(kd, acc):
                raise ValueError(f"GitHub account {acc!r} is not signed in")
            if not acc and url.startswith(("https://", "http://")) and github.list_accounts(kd):
                raise ValueError("choose the GitHub sign-in to use")
            entry = {"repo": url, **({"github": acc} if acc else {}), "writable": True}
            spec = settings.repo_spec(entry)
            target = settings.repo_root(spec, self.data / "repos", ws)
            if target.exists():
                raise ValueError(f"extensions/{spec['name']} is there already: move it away first")
            if src and src in target.parents:
                raise ValueError("the clone would land inside that folder: choose the app's own folder")
            with self._cfg_lock:
                raw = self._settings_raw()
                raw["extensions"] = [*(raw.get("extensions") or []), entry]
                self._write_settings(raw)
            self.settings.invalidate()
        root = settings.repo_root(spec, self.data / "repos", ws)
        if not (root and (root / ".git").is_dir()):
            self.sync_repos(wait=True, only=spec["name"])
            st = self.repo_state.get(spec["name"]) or {}
            if st.get("state") == "failed":
                raise ValueError(f"listed {url}, but not cloned: {st.get('message')} (Sync it in the list)")
        out = {"linked": url, "committed": 0, "pushed": 0, "moved": False, "in_place": False}
        if src:
            try:
                out |= self._fill(spec["name"], src, sub, str(b.get("message") or "").strip() or f"Add {src.name}", move=b.get("move") is True)
            except ValueError as e:
                raise ValueError(f"{url} is listed and cloned, but not pushed: {e}") from e
        self._ext_at = None
        return {**self.settings_form(), **out}

    def default_agent(self) -> str:
        agents = {k: a for k, a in self.ext()["agent"].items() if not a.get("disabled")}
        want = self.config.get("agent")
        return want if want in agents else (min(agents, key=lambda k: (bool(agents[k].get("spare")), k)) if agents else "")   # the workspace's own agents before a spare

    def drawn_ahead(self, jid: str):
        """A job ended: the files it quoted that their preview draws (manifest `render`) are drawn now, before anyone opens them ――
        the agent probably changed them. Only what is not drawn for the file as it is now. And the pasted images nothing needs any more go."""
        try:
            self.pastes.sweep()
        except OSError:
            pass
        j = self.store.job(jid)
        if not j or not self.ws:
            return
        previews, ow = self.ext()["preview"], self.config.get("open_with") or {}
        for rel in paths_of(j["prompt"]):
            x = Path(rel).suffix.lower()
            pid = ow[x] if ow.get(x) in previews else next((k for k, p in previews.items() if x in p["match"]), None)
            if pid and previews[pid].get("render"):
                try:
                    self.renders.request(pid, rel)
                except (ValueError, OSError):   # a folder, gone, outside the workspace: nothing to draw
                    pass

    def host_ok(self, host, origin) -> bool:
        """DNS rebinding: a page of another site whose name now resolves to 127.0.0.1 sends that name as Host (and Origin), and
        X-Aether no longer stops it (it is same-origin to the browser). Only names nobody can rebind pass ―― an IP address,
        localhost ―― and the ones settings.json `hosts` / AETHER_HOSTS add for a proxy in front."""
        extra = set(self.settings.get()[0].get("hosts", [])) | {h.strip().lower() for h in os.environ.get("AETHER_HOSTS", "").split(",") if h.strip()}
        web = os.environ.get("WEB_HOST", "").strip().lower()   # Google Cloud Shell: its web preview is https://<port>-$WEB_HOST (the proxy rewrites Host, not Origin)
        return all(allowed_host(n, extra) or bool(web and n.endswith("-" + web)) for n in (hostname(host), hostname(origin, url=True)) if n is not None)

    def need_ws(self) -> Path:
        if not self.ws:
            raise NoWorkspace("no workspace yet: set the folder in the shell first")
        return self.ws

    def keys_dir(self) -> Path:
        return self.data / "keys"   # key files the person brought in on the page

    def _settings_raw(self) -> dict:
        p = self.settings.path
        try:
            raw = json.loads(p.read_text()) if p.is_file() else {}
        except ValueError as e:
            raise ValueError(f"{p.name} is not JSON ({e}); fix it first")
        return raw if isinstance(raw, dict) else {}

    def vertex_form(self) -> dict:
        """The page's model-access form: which provider, project, region, the key in use (file name only), the key files brought in
        (names only) and the AI Studio key (its last 4 characters only)."""
        raw = self._settings_raw()
        cur = str((raw.get("vertex") or {}).get("credentials") or "")
        gk = str((raw.get("env") or {}).get("GEMINI_API_KEY") or "")
        kd = self.keys_dir()
        provider = "vertex" if raw.get("vertex") else ("aistudio" if gk else "none")
        model = str((raw.get("env") or {}).get("AETHER_AISTUDIO_MODEL") or "")
        return {**self.vertex_state(), "provider": provider, "aistudio_key": f"…{gk[-4:]}" if gk else "", "aistudio_model": model,
                "agent": self.default_agent(),
                "key": Path(cur).name if cur else "",
                "key_in_keys": bool(cur) and Path(cur).expanduser().resolve().parent == kd.resolve(),
                "keys": sorted(p.name for p in kd.glob("*.json")) if kd.is_dir() else []}

    def _aistudio_key(self) -> str:
        k = str((self._settings_raw().get("env") or {}).get("GEMINI_API_KEY") or "")
        if not k:
            raise ValueError("no AI Studio key yet: paste it and Save first")
        return k

    def aistudio_models(self) -> dict:
        """Every model this key may call generateContent on, as Google lists them (names only; the key stays here)."""
        code, j = aistudio_get("models?pageSize=200", self._aistudio_key())
        if code != 200:
            raise ValueError(f"Google did not list the models ({code}: {str((j.get('error') or {}).get('message') or '')[:200]})")
        out = [{"id": m["name"].split("/", 1)[-1], "label": m.get("displayName") or ""} for m in j.get("models") or []
               if "generateContent" in (m.get("supportedGenerationMethods") or [])]
        cur = str((self._settings_raw().get("env") or {}).get("AETHER_AISTUDIO_MODEL") or "")
        return {"models": sorted(out, key=lambda m: m["id"]), "current": cur}

    def aistudio_test(self, model: str) -> dict:
        """One tiny call now, to the model picked and then to the ones the agent falls back to (AISTUDIO_FALLBACK) until one answers:
        free-tier models are often busy (503), out of quota (429) or slow. ok when any answers, as the agent then works
        (2026-11-22 "say OK when any of them answers"); model: the one that answered."""
        model = str(model or "").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{1,80}", model):
            raise ValueError("pick a model from the list")
        key, missed = self._aistudio_key(), []
        for m in dict.fromkeys([model, *AISTUDIO_FALLBACK]):
            t = time.time()
            code, j = aistudio_get(f"models/{m}:generateContent", key,
                                   {"contents": [{"role": "user", "parts": [{"text": "Reply with the one word: OK"}]}]}, timeout=20)
            sec = round(time.time() - t, 1)
            if code == 200:
                return {"ok": True, "seconds": sec, "model": m,
                        "message": f"{m} answered in {sec} s" + (f" ({'; '.join(missed)}: the agent falls back to {m} while busy)" if missed else "")}
            msg = str((j.get("error") or {}).get("message") or "no answer")
            missed.append(f"{m} {code}: {msg[:80]}" if code else f"{m} no answer in {sec} s")
        return {"ok": False, "seconds": sec, "model": "", "message": "none answered: " + "; ".join(missed)}

    def set_aistudio(self, b: dict) -> dict:
        """The person, on the page: agents reach Gemini with a personal Google AI Studio key (free tier), not a cloud project.
        The vertex block is set aside so nothing goes to a company project by mistake; the default agent becomes gemini."""
        api_key = str(b.get("api_key") or "").strip().strip("\"'")
        if api_key.upper().startswith("GEMINI_API_KEY="):   # pasted as the whole line of an .env
            api_key = api_key.split("=", 1)[1].strip().strip("\"'")
        if api_key:   # the key's shape is Google's to decide (it has changed): only what cannot be a key is refused here, then Google is asked
            if not api_key.isascii() or any(c.isspace() or not c.isprintable() for c in api_key):
                raise ValueError("the key has a space or a character that is not plain ASCII: copy it again with the copy button on the AI Studio page")
            if not 20 <= len(api_key) <= 200:
                raise ValueError(f"the key is {len(api_key)} characters long: copy the whole key again")
            why = aistudio_refuses(api_key)
            if why:
                raise ValueError(why)
        with self._cfg_lock:
            raw = self._settings_raw()
            env = dict(raw.get("env") or {})
            if api_key:
                env["GEMINI_API_KEY"] = api_key
            if not env.get("GEMINI_API_KEY"):
                raise ValueError("paste your AI Studio key the first time")
            model = str(b.get("model") or "").strip()
            if model:
                if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{1,80}", model):
                    raise ValueError("pick a model from the list")
                env["AETHER_AISTUDIO_MODEL"] = model
            raw["env"] = env
            if raw.get("vertex"):
                prev = self.data / "vertex.prev.json"
                self.data.mkdir(parents=True, exist_ok=True)
                prev.write_text(json.dumps(raw.pop("vertex"), ensure_ascii=False, indent=2) + "\n")
                os.chmod(prev, 0o600)
            path = self.settings.path
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            os.chmod(tmp, 0o600)
            tmp.replace(path)
        agents, want = self.ext()["agent"], self.config.get("agent")
        if "gemini" in agents and not (want in agents and not agents[want].get("spare")):   # an agent of the workspace chosen (a bundle's guide) stays
            self.set_config({"agent": "gemini"})
        print("[models] AI Studio on the page" + (" (a new key)" if api_key else "") + "; vertex set aside", flush=True)
        return self.vertex_form()

    def set_vertex(self, b: dict) -> dict:
        """The person, on the page: the same as `aether setup vertex --project P --region R [--key FILE | --adc]` (settings.json)."""
        if b.get("provider") == "aistudio":
            return self.set_aistudio(b)
        project, region, key = str(b.get("project") or "").strip(), str(b.get("region") or "").strip() or "global", str(b.get("key") or "")
        if project and not re.fullmatch(r"[a-z][a-z0-9-]{4,29}", project):
            raise ValueError("project: a Google Cloud project id (lowercase letters, digits and -)")
        if not re.fullmatch(r"[a-z0-9-]{2,30}", region):
            raise ValueError("region: like global or us-central1")
        with self._cfg_lock:
            raw = self._settings_raw()
            v = dict(raw.get("vertex") or {})
            prev = self.data / "vertex.prev.json"
            if not v and prev.is_file():   # back from AI Studio: what was set aside
                try:
                    v = dict(json.loads(prev.read_text()) or {})
                except (OSError, ValueError, TypeError):
                    v = {}
            if key == "adc":
                v.pop("credentials", None)
            elif key:
                p = (self.keys_dir() / Path(key).name).resolve()
                if p.parent != self.keys_dir().resolve() or not p.is_file():
                    raise ValueError(f"no such key file: {key}")
                v["credentials"] = str(p)
            if project:
                v["project"] = project
            v["region"] = region
            if not v.get("project"):
                raise ValueError("the project is needed the first time")
            raw["vertex"] = v
            path = self.settings.path
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            tmp.replace(path)
        print(f"[vertex] set on the page: project={v['project']} region={v['region']} "
              f"sign-in={'key ' + Path(v['credentials']).name if v.get('credentials') else 'ADC'}", flush=True)
        return self.vertex_form()

    def add_key(self, name: str, body: bytes) -> dict:
        """A key file the person brings in on the page → <data>/keys/<name>, 0600. Checked like `aether setup vertex --key`; never replaced."""
        name = Path(str(name or "")).name
        if not re.fullmatch(r"[\w.-]{1,80}\.json", name):
            raise ValueError("the key file's name: letters, digits, . _ - ending in .json")
        if len(body) > 64 * 1024:
            raise ValueError("too big for a key file")
        try:
            kind = json.loads(body).get("type")
        except (ValueError, AttributeError):
            raise ValueError("not a JSON key file")
        if kind not in VERTEX_KEY_TYPES:
            raise ValueError(f"not a Google credentials file (type {kind!r})")
        kd = self.keys_dir()
        kd.mkdir(parents=True, exist_ok=True)
        os.chmod(kd, 0o700)
        try:
            handle = os.open(str(kd / name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise ValueError(f"{name} is already there: rename the file first")
        with os.fdopen(handle, "wb") as f:
            f.write(body)
        print(f"[vertex] key file brought in on the page: {name}", flush=True)
        return self.vertex_form()

    def trust_state(self) -> dict:
        try:
            listed = json.loads(self.cfg.read_text()).get("trusted") if self.cfg.is_file() else []
        except (OSError, ValueError, AttributeError):
            listed = []
        return {"trusted": [t for t in listed or [] if isinstance(t, str)], "workspace_trusted": self.trusted()}

    def set_trust(self, path, on: bool) -> dict:
        """The person, on the page: the same as `aether trust <folder> [--remove]` (config.json `trusted`). Home and / are refused:
        trusting them would let any folder's code run."""
        folder = Path(str(path or "")).expanduser()
        if not folder.is_absolute():
            raise ValueError("give the folder as an absolute path")
        folder = folder.resolve()
        if on and not folder.is_dir():
            raise ValueError(f"no such folder: {folder}")
        if on and folder in (Path.home().resolve(), Path("/")):
            raise ValueError("trust a project folder, not your home or /")
        with self._cfg_lock:
            try:
                conf = json.loads(self.cfg.read_text()) if self.cfg.is_file() else {}
            except ValueError:
                conf = {}
            have = [t for t in (conf.get("trusted") or []) if isinstance(t, str) and Path(t).expanduser().resolve() != folder]
            self.config["trusted"] = [*have, str(folder)] if on else have
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = self.cfg.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.config, ensure_ascii=False, indent=2))
            tmp.replace(self.cfg)
            self._ext_at = None   # rescan: the workspace's own extensions/ may run now (or not)
        print(f"[trust] {'trusted' if on else 'no longer trusted'} on the page: {folder}", flush=True)
        return self.trust_state()

    def folder_of(self, d) -> str:
        """An extension's folder as a path in the workspace (the agent menu's 📁 shows it in Files); "" when it lives elsewhere (the core's spare copies…)."""
        if not self.ws or not d:
            return ""
        try:
            return Path(d).resolve().relative_to(self.ws.resolve()).as_posix()
        except (ValueError, OSError):
            return ""

    def gemini_approval(self) -> str:
        """Current Gemini CLI approval mode (settings.json env.AETHER_GEMINI_APPROVAL, then env, else auto_edit)."""
        return str(self.settings.get()[0]["env"].get("AETHER_GEMINI_APPROVAL") or os.environ.get("AETHER_GEMINI_APPROVAL") or "auto_edit")

    def set_approval(self, b: dict) -> dict:
        """The person, on the page: write settings.json env.AETHER_GEMINI_APPROVAL (e.g. "yolo" for AUTO). Effective on the next job without restart."""
        mode = str(b.get("mode") or "").strip()
        if mode not in ("default", "auto_edit", "yolo", "plan"):
            raise ValueError("mode must be one of: default, auto_edit, yolo, plan")
        with self._cfg_lock:
            raw = self._settings_raw()
            env = dict(raw.get("env") or {})
            env["AETHER_GEMINI_APPROVAL"] = mode
            raw["env"] = env
            path = self.settings.path
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            os.chmod(tmp, 0o600)
            tmp.replace(path)
        print(f"[approval] AETHER_GEMINI_APPROVAL={mode} set on the page", flush=True)
        return {"gemini_approval": mode}

    def info(self) -> dict:
        e = self.ext()
        return {"name": "AetherRSI", "title": self.config.get("title") or "", "version": VERSION, "protocol": PROTOCOL, "locked": self.locked, "lock_reason": self.lock_reason,
                "workspace": self.ws.name if self.ws else "", "workspace_path": str(self.ws or ""), "workspace_real": str(self.ws.resolve()) if self.ws else "",
                "workspace_fixed": self.fixed, "workspace_error": self.ws_error,
                "settings": str(self.settings.path) if self.settings.path.is_file() else "",
                "vertex": self.vertex_state(),
                "gemini_approval": self.gemini_approval(),
                "recent": [p for p in self.config.get("recent") or [] if isinstance(p, str) and Path(p).is_dir()],   # moved or deleted ones drop out of the list, not out of the file
                "agent": self.default_agent(),
                "agents": [{"id": a["id"], "label": a["label"], "icon": extensions.icon_url(a), "inject": bool(a.get("inject")), "rate": bool(a.get("rate")), "audio": bool(a.get("audio")), "dispatch": bool(a.get("dispatch")), "disabled": a.get("disabled", ""), "spare": bool(a.get("spare")), "folder": self.folder_of(a["dir"]),
                            "off": bool(a.get("off")), "variants": [{"id": v["id"], "label": v["label"], **({"default": True} if v.get("default") else {}), **settings.badge_of(v)} for v in self.variants(a)], "variant": self.variant_of(a["id"]),
                            **({"axes": a["axes"]} if a.get("axes") else {})}
                           for a in e["agent"].values()],
                "previews": [{"id": p["id"], "label": p["label"], "match": p["match"], "entry": p["entry"], "binary": bool(p.get("binary")), "stream": bool(p.get("stream")), "render": bool(p.get("render")), "spare": bool(p.get("spare")),
                              "asks": extensions.asks(p), "near": bool(p.get("near")), "ports": p.get("ports") or [], "run": bool(p.get("run")), "rules": self.rules_of(p)}
                             for p in e["preview"].values()],
                "open_with": self.config.get("open_with") or {}, "favorites": self.favorites(), "grants": self.grants(), "errors": e["errors"]}

    def ext_roots(self, p: dict) -> tuple:
        """Where a preview's files may come from: its own folder, then the folders of the other previews found (a link `base/` →
        `../md-preview` builds on another preview, spec/preview.md §1). Those are served from x/<their id>/ anyway."""
        own = Path(p["dir"])
        return (own, *(Path(x["dir"]) for x in self.ext()["preview"].values() if Path(x["dir"]) != own))

    def ext_file(self, p: dict, rest: str) -> Path:
        """x/<id>/<rest>: a file of the preview's folder, or one a link in it points to inside another preview's folder."""
        roots = self.ext_roots(p)
        f = files.resolve(roots[0], rest) if not rest or ".." in rest.split("/") else (roots[0] / rest).resolve()
        if any(f == r or r in f.parents for r in roots):
            return f
        raise files.Outside("outside the extension")

    def rules_of(self, p: dict) -> str:
        """A preview's agent_rules as a path in the workspace (the agent reads it there), or "" when the preview sits outside it."""
        if not p.get("agent_rules") or not self.ws:
            return ""
        f = (Path(p["dir"]) / p["agent_rules"]).resolve()
        ws = self.ws.resolve()
        return str(f.relative_to(ws)) if ws in f.parents else ""

    def grants(self) -> dict:
        """What the person allowed previews to do beyond showing a file (spec/preview.md §1.1): {id: {all?: true, files?: [absolute paths]}}"""
        g = self.config.get("grants")
        return {k: v for k, v in g.items() if isinstance(v, dict)} if isinstance(g, dict) else {}

    def granted(self, pid: str, rel: str) -> bool:
        """The preview pid may use its asks on the workspace file rel."""
        g = self.grants().get(pid) or {}
        if g.get("all") is True:
            return True
        try:
            f = str(files.resolve(self.need_ws(), rel, self.deny()))
        except (files.Outside, NoWorkspace, ValueError):
            return False
        return f in (g.get("files") or [])

    # ── 🔒 hold (spec/custom.md §6.1): another tool (e.g. a sync between two machines) puts a file; while it is there nothing new runs ──
    def hold_cfg(self):
        return self.settings.get()[0].get("hold")

    def held(self):
        """The hold file's words, or None. Re-read when the file changes. A file that cannot be read still holds (with plain words)."""
        h = self.hold_cfg()
        if not h:
            return None
        try:
            at = os.stat(h["file"]).st_mtime_ns
        except OSError:
            self._hold_at, self._hold = None, None
            return None
        if at != self._hold_at:
            try:
                raw = json.loads(Path(h["file"]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            raw = raw if isinstance(raw, dict) else {}
            words = lambda k, d="": str(raw.get(k) or d)[:500]
            sub = lambda k: {kk: str(v)[:500] for kk, v in raw[k].items()} if isinstance(raw.get(k), dict) else None
            self._hold_at, self._hold = at, {"title": words("title", "On hold"), "text": words("text"), "since": words("since"), "owner": words("owner"),
                                             "take_label": words("take_label", "Take over"), "force_label": words("force_label", "Force"), "check_label": words("check_label", "Check now"),
                                             "view_label": words("view_label", "View only"), "force_note": words("force_note"), "taking": sub("taking"), "failed": sub("failed"), "stamp": at}
        return self._hold

    def taking(self) -> bool:
        return self._take is not None and self._take.poll() is None

    HOLD_PROGRESS_KEYS = ("op", "phase", "files_done", "files_total", "bytes_done", "bytes_total", "current", "error", "started", "updated", "finished")

    def hold_progress(self):
        """The tool's progress file (settings.json hold.progress) while a copy is under way, or its error for 10 minutes after; else None.
        A file left half way by a tool that died is dropped once it has not changed for 45 minutes."""
        p = (self.hold_cfg() or {}).get("progress")
        try:
            age = time.time() - os.stat(p).st_mtime if p else None
            raw = json.loads(Path(p).read_text(encoding="utf-8")) if p else None
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or raw.get("phase") == "done" or age > (600 if raw.get("phase") == "error" else 2700):
            return None
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None
        return {k: (num(raw.get(k)) if k.startswith(("files_", "bytes_")) else (str(raw[k])[:300] if raw.get(k) is not None else None))
                for k in self.HOLD_PROGRESS_KEYS}

    def hold_state(self, by=None) -> dict:
        h, c = self.held(), self.hold_cfg() or {}
        busy = [j["id"] for j in self.store.queue() if j["id"] != by]
        return {"held": h and {**h, "can_take": bool(c.get("take")), "can_force": bool(c.get("force")), "can_check": bool(c.get("check"))},
                "busy": busy, "taking": self.taking(), "progress": self.hold_progress() if h else None}

    def take(self, kind: str = "take") -> dict:
        """The person asks for the work back: settings.json hold.take (hold.force, or hold.check: look again now), once at a time, detached from the core."""
        c = self.hold_cfg() or {}
        cmd = c.get(kind)
        if not self.held():
            raise ValueError("not held")
        if not cmd:
            raise ValueError(f"settings.json hold.{kind} is not set")
        if self.taking():
            return {"started": False, "taking": True}
        log = open(c["log"], "ab")
        try:
            log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(cmd)}\n".encode())
            log.flush()
            self._take = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        finally:
            log.close()
        self.store.bump()
        return {"started": True, "taking": True}

    def app_env(self, folder: Path, app: dict) -> dict:
        """Environment for an app's start/stop command: settings.json env plus the workspace and its visible outputs/ folder."""
        env = dict(self.settings.get()[0]["env"])
        if self.ws:
            ws = self.ws.resolve()
            out_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(app.get("id") or folder.name)) or "app"
            env |= {
                "AETHER_WORKSPACE": str(ws),
                "AETHER_EXTENSIONS_DIR": str(ws / "extensions"),
                "AETHER_OUTPUT_DIR": str(ws / "extensions" / "outputs" / out_id),
            }
        return env

    def app_start(self, rel: str, start: bool = False) -> dict:
        """🧩 The app at rel that starts on first use (aether.json "start"): whether it answers, and with start, start it. Its script is the
        workspace's own code: only when the person trusts the workspace (as an agent's or a preview's command)."""
        folder = files.resolve(self.need_ws(), rel, self.deny())
        app = extensions.app_of(folder)
        if not app or not app.get("start"):
            raise ValueError('not an app with "start" in its aether.json')
        s = self.starts.state(folder, app)
        if not start or s["state"] in ("up", "starting"):
            return s
        if not self.trusted():
            return {**s, "state": "untrusted", "error": f"the workspace is not trusted to run its own code (trust it with: aether trust {self.ws})"}
        return self.starts.state(folder, app, launch=True, env=self.app_env(folder, app))

    def app_stop(self, rel: str) -> dict:
        """🧩 Stop an app with aether.json "stop", only in a trusted workspace."""
        folder = files.resolve(self.need_ws(), rel, self.deny())
        app = extensions.app_of(folder)
        if not app or not app.get("stop"):
            raise ValueError('not an app with "stop" in its aether.json')
        if not self.trusted():
            return {**self.starts.state(folder, app), "state": "untrusted",
                    "error": f"the workspace is not trusted to run its own code (trust it with: aether trust {self.ws})"}
        return self.starts.stop(folder, app, env=self.app_env(folder, app))

    def favorites(self) -> list:
        """★ of this workspace's explorer, [{path, dir}] in the order starred. The core keeps them, so the phone and the desktop see the same stars"""
        return list((self.config.get("favorites") or {}).get(str(self.ws or ""), []))

    def set_config(self, b: dict) -> dict:
        with self._cfg_lock:
            res = self._set_config(b)
        if "workspace" in b and self.ws:
            ws = self.ws
            if any(r.get("writable") and not (ws / "extensions" / r["name"] / ".git").is_dir()
                   for r in self.settings.get()[0].get("repos") or []):
                self.sync_repos(wait=False)
        return res

    def _set_config(self, b: dict) -> dict:
        """The person picks the default agent or which preview opens a file type, or stars a row. Other keys are refused, so the lock stays put."""
        bad = sorted(set(b) - set(SHARED))
        if bad:
            raise ValueError(f"not a setting the shell may change: {', '.join(bad)}")
        if "workspace" in b:
            if self.fixed:
                raise ValueError("the workspace was given at start (--workspace / AETHER_WORKSPACE); restart without it to change it here")
            ws = check_workspace(b["workspace"])
            was = [self.config.get("workspace") or "", *(self.config.get("recent") or [])]   # the folder left keeps its place right after the new one
            self.config["recent"] = list(dict.fromkeys(p for p in [str(ws), *was] if isinstance(p, str) and p))[:RECENT]
            self.config["workspace"] = str(ws)
            self.ws = self.runner.ws = self.settings.workspace = ws
            self.settings.invalidate()
            self.ws_error, self._ext_at = "", None   # rescan: the new folder has its own extensions/
            self.relock()
        if "agent" in b:
            if b["agent"] not in self.ext()["agent"]:
                raise ValueError(f"no agent {b['agent']!r}")
            self.config["agent"] = b["agent"]
        if "variant" in b:   # {agent, variant}: the setting picked under Send ▾ for that agent ("" = the agent as it is)
            v = b["variant"]
            if not (isinstance(v, dict) and isinstance(v.get("agent"), str)):
                raise ValueError('variant must be {"agent": "id", "variant": "id" or ""}')
            vid = self.variant_of(v["agent"], v.get("variant") or "")
            cur = {k: x for k, x in (self.config.get("variant") or {}).items() if k != v["agent"]}
            self.config["variant"] = {**cur, **({v["agent"]: vid} if vid else {})}
        if "open_with" in b:
            ow, previews = b["open_with"], self.ext()["preview"]
            if not isinstance(ow, dict):
                raise ValueError('open_with must be {".ext": "preview id" or null}')
            cur = dict(self.config.get("open_with") or {})
            for ext, pid in ow.items():
                if not (isinstance(ext, str) and ext.startswith(".")):
                    raise ValueError(f"not a file type: {ext!r}")
                if pid is None:
                    cur.pop(ext.lower(), None)
                elif pid in previews and (ext.lower() in previews[pid]["match"] or "*" in previews[pid]["match"]
                                          and not any(ext.lower() in p["match"] for p in previews.values())):   # "*" only where nobody else opens
                    cur[ext.lower()] = pid
                else:
                    raise ValueError(f"no preview {pid!r} for {ext}")
            self.config["open_with"] = cur
        if "grant" in b:   # a preview's asks (near, ports, run) allowed for every file or for one file; on: false takes it back
            g = b["grant"]
            pid, rel, on = (g.get("id"), g.get("file"), g.get("on")) if isinstance(g, dict) else (None, None, None)
            if not isinstance(on, bool) or not isinstance(pid, str) or (rel is not None and not isinstance(rel, str)):
                raise ValueError('grant must be {"id": "preview id", "file": "a/path/in/the/workspace" (or none: every file), "on": true|false}')
            grants = self.grants()
            cur = dict(grants.get(pid) or {})
            if on:
                p = self.ext()["preview"].get(pid)
                if not p or not extensions.asks(p):
                    raise ValueError(f"no preview {pid!r} that asks for more than showing a file")
                if rel is None:
                    cur = {"all": True}
                else:
                    f = str(files.resolve(self.need_ws(), rel, self.deny()))
                    if not Path(f).is_file():
                        raise ValueError(f"no such file: {rel}")
                    cur["files"] = list(dict.fromkeys([*(cur.get("files") or []), f]))
            elif rel is None:
                cur = {}
            else:
                try:
                    f = str(files.resolve(self.need_ws(), rel, self.deny()))
                except files.Outside:
                    f = rel
                cur["files"] = [x for x in cur.get("files") or [] if x not in (f, rel)]   # rel: an absolute path from the list in ⚙
                cur = {k: v for k, v in cur.items() if v}
            if cur:
                grants[pid] = cur
            else:
                grants.pop(pid, None)
            self.config["grants"] = grants
        if "title" in b:   # the name in the header and the tab (2026-11-21): empty or null brings back "Your project name"
            t = b["title"]
            if t is not None and not isinstance(t, str):
                raise ValueError("title must be a string")
            t = " ".join((t or "").split())
            if len(t) > TITLE_MAX:
                raise ValueError(f"title: {TITLE_MAX} characters at most")
            if t:
                self.config["title"] = t
            else:
                self.config.pop("title", None)
        if "favorite" in b:   # one star at a time, not the whole list: a device that loaded earlier cannot drop the stars another one added since
            f, ws = b["favorite"], str(self.need_ws())
            path = f.get("path") if isinstance(f, dict) else None
            if not (isinstance(path, str) and 0 < len(path) <= 1024 and isinstance(f.get("on"), bool)) or path.startswith("/") or "\0" in path or ".." in path.split("/"):
                raise ValueError('favorite must be {"path": "a/path/in/the/workspace", "dir": true|false, "on": true|false}')
            favs = dict(self.config.get("favorites") or {})
            cur = list(favs.get(ws, []))
            had = any(x.get("path") == path for x in cur)
            if f["on"] and not had:
                if len(cur) >= FAV_MAX:
                    raise ValueError(f"{FAV_MAX} favorites at most: unstar one first")
                cur.append({"path": path, "dir": bool(f.get("dir"))})
            elif not f["on"]:
                cur = [x for x in cur if x.get("path") != path]
            if cur:
                favs[ws] = cur
            else:
                favs.pop(ws, None)
            self.config["favorites"] = favs
        try:   # `aether trust` in a terminal writes the file too: keep its list, not the one read at start
            disk = json.loads(self.cfg.read_text()) if self.cfg.is_file() else {}
            if isinstance(disk, dict) and "trusted" in disk:
                self.config["trusted"] = disk["trusted"]
        except (OSError, ValueError):
            pass
        tmp = self.cfg.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.config, ensure_ascii=False, indent=2))
        tmp.replace(self.cfg)
        return {**{k: self.config.get(k) for k in SHARED if k not in ("favorite", "grant")}, "favorites": self.favorites() if self.ws else [], "grants": self.grants()}

    def conflicts(self, prompt: str, sess: str) -> list:
        """The running jobs of other sessions that quote a file or folder this prompt quotes: a task is editing it now.
        The same session never runs two at once, so only another session can be in the way."""
        mine = paths_of(prompt)
        out = []
        for j in self.store.running() if mine else []:
            if session_of(j["ref"], j["task"]) == sess:
                continue
            hit = sorted(p for p in paths_of(j["prompt"]) if any(overlap(p, m) for m in mine))
            if hit:
                out.append({"job": j["id"], "task": j["task"], "title": j["title"], "paths": hit})
        return out

    def check(self, prompt: str, task, ref: str = "", confirm=False):
        if confirm is True:
            return
        t = self.store.task(task) if task else None
        hits = self.conflicts(prompt, session_of(t["ref"] if t else ref, t["id"] if t else "(new)"))
        if hits:
            raise Conflict(hits)

    def send(self, b: dict, by: str = None) -> dict:
        """by: the running job of an agent with dispatch: true that sends it with its AETHER_TOKEN (spec/agent.md §4.3)."""
        text = str(b.get("text") or "").strip()
        if not text:
            raise ValueError("nothing to send")
        if by:
            return self.dispatch(b, text, by)
        for how in ("append", "edit"):
            if b.get(how):
                return self.rewrite(how, str(b[how]), text, b.get("quotes"), b.get("confirm"))
        if b.get("inject"):
            j = self.store.job(str(b["inject"]))
            if not j:
                raise ValueError("no such job to inject into")
            if self.runner.inject(j["id"], text):
                return {"injected": True, "job": j["id"]}
            nj = self.store.add_job(j["task"], text, text, j["agent"], first=True, variant=j.get("variant") or "")   # too late: next in the same conversation
            self.runner.wake.set()
            return {"injected": False, "job": nj["id"], "note": "the job had ended; queued next in the same conversation"}
        self.need_ws()
        agent = str(b.get("agent") or "") or self.default_agent()
        a = self.ext()["agent"].get(agent)
        if not a:
            raise ValueError(f"no agent {agent!r}")
        if a.get("disabled"):
            raise ValueError(a["disabled"])
        if b.get("voice") and not a.get("audio"):
            raise ValueError(f"{a['label']} does not take voice (its manifest has no audio: true)")
        variant = self.variant_of(agent, b["variant"] if "variant" in b else None)   # none given: the one picked under Send ▾ for this agent
        task = self.store.task(str(b.get("task") or ""))
        if b.get("task") and not task:
            raise ValueError("no such task")
        first, par = bool(b.get("first")), bool(b.get("parallel"))
        if first and par:
            raise ValueError("priority send or parallel send, not both")
        prompt = compose(text, b.get("quotes"))
        if par and task and self.busy(task):   # ⚡ parallel send: rather than wait behind its session's task, a new task (a session of its own) that starts now
            self.check(prompt, None, confirm=b.get("confirm"))   # every running job counts then, the busy session's included
            t = self.store.add_task(text.splitlines()[0])
            j = self.store.add_job(t["id"], text, prompt, agent, variant=variant)
            self.voiced(j, b)
            self.runner.wake.set()
            return {"job": j["id"], "task": t, "parallel": True}
        self.check(prompt, task and task["id"], str(b.get("ref") or ""), b.get("confirm"))
        if not task:   # no task: a new one ―― a parallel send is that already
            task = self.store.add_task(text.splitlines()[0], str(b.get("ref") or ""))
        j = self.store.add_job(task["id"], text, prompt, agent, first=first, variant=variant)
        self.voiced(j, b)
        self.runner.wake.set()
        return {"job": j["id"], "task": task}

    def dispatch(self, b: dict, text: str, by: str) -> dict:
        """An agent hands work to another agent (spec/agent.md §4.3): as the person would send it, minus voice and the approval (a conflict is
        the agent's to report, 409). Not to an agent that dispatches too (no chains), and up to DISPATCH_MAX sends per job."""
        if b.get("append") or b.get("edit") or b.get("voice") or b.get("confirm"):
            raise Forbidden("an agent may send, or inject into a running job; not append, edit, voice or confirm")
        me = self.store.job(by)
        mine = me and session_of((self.store.task(me["task"]) or {}).get("ref", ""), me["task"])   # its own session waits for it to end
        if b.get("inject"):
            j = self.store.job(str(b["inject"]))
            if j and session_of((self.store.task(j["task"]) or {}).get("ref", ""), j["task"]) == mine:
                raise Forbidden("not into a job of its own session: it would wait for this job to end")
            target = j and self.ext()["agent"].get(j["agent"])
        else:
            t = self.store.task(str(b.get("task") or ""))
            if t and session_of(t["ref"], t["id"]) == mine:   # queued behind itself it would not run until the talk ends: a task of its own
                b = {k: v for k, v in b.items() if k not in ("task", "parallel", "first")}
            target = self.ext()["agent"].get(str(b.get("agent") or "") or self.default_agent())
        if target and target.get("dispatch"):
            raise Forbidden(f"{target['label']} dispatches too: no chains of agents sending to agents")
        n = self.runner.sends.get(by, 0)
        if n >= DISPATCH_MAX:
            raise Forbidden(f"this job has sent {DISPATCH_MAX} messages already")
        r = self.send({k: v for k, v in b.items() if k in ("text", "agent", "variant", "task", "quotes", "inject", "first", "parallel")})
        self.runner.sends[by] = n + 1
        label = target["label"] if target else str(b.get("agent") or "")
        try:
            self.store.add_line(by, f"📨 {label}: {text[:200]}", f"📨 {label}: {text}" if len(text) > 200 else None)
        except Exception:  # noqa: BLE001 ―― the step is a courtesy
            pass
        return r

    def voiced(self, j: dict, b: dict):
        """Sent from 🎙 (voice: true): its agent hears in start that the person is about to speak (spec/agent.md §4.2)."""
        if b.get("voice"):
            self.runner.voiced.add(j["id"])

    def mic_ticket(self, jid: str) -> dict:
        """🎙 A single-use ticket for the WebSocket of one job's mic (a page cannot set X-Aether on a WebSocket; this POST needs it)."""
        if not self.store.job(jid):
            raise LookupError("no such job")
        if not self.runner.hears(jid):
            raise Started("this job does not take voice now (it has ended, or its agent has no audio: true)")
        return {"ticket": self.voice.ticket(jid)}

    def titled(self, tid: str, title: str):
        """An agent's heading for its task (a {"title"} line, spec/agent.md §4): taken while the task still carries the first line of its
        first message ―― one the person (or an earlier heading) renamed stays. The core asks no model for it."""
        t, title = self.store.task(tid), " ".join(str(title or "").split())[:80]
        jobs = self.store.jobs(tid, 40) if t and title else []
        first = jobs[0]["text"].strip().splitlines()[0] if jobs and jobs[0]["text"].strip() else ""
        if jobs and t["title"] == (first.strip()[:80] or "Untitled") and title != t["title"]:
            self.store.update_task(tid, title=title)

    def busy(self, task: dict) -> bool:
        """Its session runs or queues a job, so a message sent there would wait (one task per session)."""
        s = session_of(task["ref"], task["id"])
        return any(session_of(q["ref"], q["task"]) == s for q in self.store.queue())

    def move(self, jid: str, before=None) -> dict:
        """Drag a waiting message up or down in its session (📋 Tasks): it runs in the new order. Other sessions run beside it anyway, so
        only the order inside a session means anything."""
        if not self.store.job(jid):
            raise LookupError("no such job")
        if before is not None and not isinstance(before, str):
            raise ValueError("before must be a job id")
        if not self.store.move_queued(jid, before):
            raise Started("it, or one it passes, has started: nothing was changed")
        return {"job": jid, "pos": self.store.queued_before(jid) + 1}

    def parallel(self, jid: str, confirm=False) -> dict:
        """⚡ Parallel send of a waiting message. It waits only because its session runs another task (one task per session), so it
        moves to a new task ―― a session of its own ―― and starts now, beside that one. The conflict check sees every running job
        then, its old session's included."""
        j = self.store.job(jid)
        if not j:
            raise LookupError("no such job")
        if j["state"] != "queued":
            raise Started(f"it {'is running' if j['state'] == 'running' else 'has ended'}: nothing was changed")
        if not self.store.queued_before(jid) and not any(session_of(r["ref"], r["task"]) == session_of((self.store.task(j["task"]) or {}).get("ref", ""), j["task"])
                                                          for r in self.store.running()):
            return {"job": jid, "task": self.store.task(j["task"]), "note": "its session is free: it starts now as it is"}
        self.check(j["prompt"], None, confirm=confirm)
        t = self.store.add_task(j["text"].strip().splitlines()[0] if j["text"].strip() else "Untitled")
        if not self.store.move_job(jid, t["id"]):   # it started meanwhile
            self.store.update_task(t["id"], status="done")
            raise Started("it started meanwhile: nothing was changed")
        self.runner.wake.set()
        return {"job": jid, "task": t}

    def rewrite(self, how: str, jid: str, text: str, quotes, confirm=False) -> dict:
        """➕ append to / ✎ edit a message that still waits in the queue (it keeps its place). Once it has started, an append goes in
        like an inject (next in the same conversation when it ended); an edit changes nothing (Started) ―― the shell keeps the text."""
        for _ in range(3):   # another edit, or the start, may come between the read and the write: read again
            j = self.store.job(jid)
            if not j:
                raise LookupError("no such job")
            if j["state"] != "queued":
                break
            new = append(j["text"], j["prompt"], text, quotes) if how == "append" else (text, compose(text, quotes))
            self.check(compose(text, quotes), j["task"], confirm=confirm)   # what this send adds (the message's own quotes were checked when it was sent)
            if self.store.edit_job(jid, *new, was=(j["text"], j["prompt"])):
                t, first = self.store.task(j["task"]), j["text"].strip().splitlines()[0]
                if how == "edit" and t and t["title"] == (first.strip()[:80] or "Untitled"):   # the task was named after this message: follow it
                    self.store.update_task(t["id"], title=new[0].splitlines()[0])
                return {"job": jid, how: True}
        if how == "edit":
            raise Started(f"it {'is running' if j['state'] == 'running' else 'has ended'}: nothing was changed (your text stays in ③)")
        prompt = compose(text, quotes)
        if self.runner.inject(jid, prompt):
            return {"job": jid, "injected": True, "note": "it had started: injected into the running conversation"}
        nj = self.store.add_job(j["task"], text, prompt, j["agent"], first=True, variant=j.get("variant") or "")
        self.runner.wake.set()
        return {"job": nj["id"], "injected": False, "note": "it had ended: queued next in the same conversation"}


def hostname(value, url: bool = False):
    """The name in a Host header (url: in an Origin), lower case, without port or brackets. None: nothing to check."""
    if not value or value == "null":
        return None
    v = (urlparse(value).netloc if url else value).strip().lower()
    if v.startswith("["):
        return v[1:v.find("]")] if "]" in v else v
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def allowed_host(name: str, extra=()) -> bool:
    """extra: names, or ".example.com" for that domain and every name under it (a proxy's own domain: only it answers for those names)."""
    if name == "localhost" or name in extra or any(e.startswith(".") and (name.endswith(e) or name == e[1:]) for e in extra):
        return True
    try:
        ipaddress.ip_address(name)   # a page can only send an IP as Host when it was opened by that IP: nothing to rebind
        return True
    except ValueError:
        return False


class _Chunked:
    """A stream that sends what is written to it as HTTP chunks of about 256 KB (zipfile writes many small pieces). It cannot seek
    or tell, so zipfile writes each size after its data."""

    def __init__(self, raw):
        self.raw, self.buf = raw, bytearray()

    def write(self, b) -> int:
        self.buf += b
        if len(self.buf) >= 1 << 18:
            self.flush()
        return len(b)

    def flush(self):
        if self.buf:
            self.raw.write(b"%x\r\n%s\r\n" % (len(self.buf), self.buf))
            self.buf.clear()


def handler(core: Core):
    class H(BaseHTTPRequestHandler):
        server_version = "AetherRSI"

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, sandbox: bool = False):
            # Compress large text/JSON/JS/SVG responses for clients that accept gzip (speeds up proxy/tunnel transfers).
            base_ct = ctype.split(";", 1)[0].strip().lower()
            compressible = base_ct.startswith("text/") or base_ct in ("application/json", "application/javascript", "image/svg+xml")
            ae = (self.headers.get("Accept-Encoding") or "").lower()
            use_gzip = len(body) >= 2048 and compressible and "gzip" in ae
            if use_gzip:
                body = gzip.compress(body, 5)
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if sandbox:
                self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-modals")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _file(self, p: Path, sandbox: bool, root=None, deny=()):
            """root: inline what an HTML page loads from inside root (see bundle) ―― a Path, or a tuple of them (a preview and the previews it builds on)."""
            if not p.is_file():
                return self._json({"error": "not found"}, 404)
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if not ctype.startswith("text/") and ctype not in ("application/javascript", "application/json"):
                return self._ranged(p, ctype, sandbox)
            body = p.read_bytes()
            if root is not None and ctype == "text/html":
                def near(url):
                    q = (p.parent / url).resolve()
                    if not q.is_file() and q.name in PAGE_SHARED:
                        return STATIC / PAGE_SHARED[q.name]
                    roots = root if isinstance(root, tuple) else (root,)
                    inside = any(q == r or r in q.parents for r in roots) and not any(q == d or d in q.parents for d in deny)
                    return q if inside and q.is_file() else None
                body = bundle(body.decode("utf-8", errors="replace"), near).encode()
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            self._send(200, body, ctype, sandbox)

        def _ranged(self, p: Path, ctype: str, sandbox: bool):
            """A binary file (video, image, pdf…) in chunks, honouring one Range: Safari / iPhone play no <video> without 206, and a 66 MB
            mp4 read whole broke the pipe mid-download (2026-10-30 "can't download? won't play?"). Open-ended ranges (bytes=start-) are
            capped at 8 MiB so relays that reject large responses (Cloud Run 32 MiB) keep streaming."""
            size = p.stat().st_size
            start, end, code = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
            if m and (m[1] or m[2]):
                if m[1]:
                    start = int(m[1])
                    end = min(int(m[2]), size - 1) if m[2] else min(size - 1, start + (8 << 20) - 1)
                else:
                    start = max(0, size - int(m[2]))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if sandbox:
                self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-modals")
            self.end_headers()
            if self.command == "HEAD":
                return
            with p.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                try:
                    while left > 0 and (chunk := f.read(min(left, 1 << 20))):
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass   # the player moved on (a seek, a closed tab): normal for media

        def _zip(self, rel: str, force: bool, history: bool = True):
            """⬇ GET /api/zip: what goes in is picked first (a refusal is still a JSON answer), then the zip is sent while it is made ――
            the browser shows the download, growing, at once instead of after the whole zip is built (2026-11-23 "why the wait after ⬇").
            Chunked, so a zip cut short by an error has no last chunk and the browser sees a failed download, not a broken file."""
            if not force and (d := files.deps(core.need_ws(), rel, core.deny(), history=history)):
                return self._json({"error": f"{len(d)} files outside this folder are used by it: the zip would not hold them (force=1 makes it anyway)", "deps": d}, 409)
            name, picked, empty = files.zip_pick(core.need_ws(), rel, core.deny(), history=history)
            self.protocol_version = "HTTP/1.1"   # chunked needs it; Connection: close keeps one answer per connection, as for the rest
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
            self.send_header("Content-Disposition", f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            out = _Chunked(self.wfile)
            try:
                files.zip_write(picked, empty, out)
                out.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass   # the person cancelled the download
            except Exception as e:
                self.log_message("zip of %s stopped: %s", rel, e)   # no last chunk: the browser marks the download failed

        def _port(self, path: str, method: str):
            """GET|POST /api/port/<port>/<rest>: the core fetches http://127.0.0.1:<port>/<rest> for an app's page (spec/app.md fetch). The shell uses it
            when the browser cannot reach this machine's loopback ―― the page is on another host (Google Cloud Shell's web preview, a tunnel) and
            127.0.0.1 there is the person's own machine (and Chrome refuses a public page's requests to loopback). Only from the shell
            (X-Aether: 1, not a sandboxed frame) and only to a port the app's aether.json (X-Aether-App: its folder) names in "ports"."""
            if self.headers.get("X-Aether") != "1" or self.headers.get("Origin") == "null":
                return self._json({"error": "forbidden"}, 403)
            port_s, _, rest = path[len("/api/port/"):].partition("/")
            if not port_s.isdigit() or not 0 < int(port_s) < 65536:
                return self._json({"error": "no such port"}, 400)
            port = int(port_s)
            if self.headers.get("X-Aether-Preview"):   # a preview the person allowed (spec/preview.md §1.1), for the file it shows
                pv = core.ext()["preview"].get(self.headers["X-Aether-Preview"])
                rel = unquote(self.headers.get("X-Aether-File", ""))
                ok = pv and port in (pv.get("ports") or []) and core.granted(pv["id"], rel)
            else:
                app = extensions.app_of(files.resolve(core.need_ws(), self.headers.get("X-Aether-App", ""), core.deny()))
                ok = app and port in (app.get("ports") or [])
            if not ok or port == self.server.server_address[1]:
                return self._json({"error": "apps (and previews the person allowed) may fetch only from the ports their aether.json names"}, 403)
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if method == "POST" and n else None
            q = urlparse(self.path).query
            head = {"Content-Type": self.headers["Content-Type"]} if body is not None and self.headers.get("Content-Type") else {}
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
            try:
                c.request(method, "/" + quote(rest, safe="/%:@!$&'()*+,;=-._~") + (f"?{q}" if q else ""), body=body, headers=head)
                r = c.getresponse()
            except OSError as e:
                c.close()
                return self._json({"error": f"nothing answers on 127.0.0.1:{port} ({e.__class__.__name__})"}, 502)
            try:
                size, ctype = int(r.getheader("Content-Length") or -1), (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
                packed = (0 < size <= PORT_GZIP_MAX and not r.getheader("Content-Encoding") and "gzip" in (self.headers.get("Accept-Encoding") or "")
                          and not ctype.startswith(("image/", "video/", "audio/")) and ctype not in PACKED_TYPES)
                body = gzip.compress(r.read(), 5) if packed else None   # a page far away (Cloud Shell's web preview moves ~0.5 MB/s): meshes and JSON shrink 3-5x
                self.send_response(r.status, r.reason)
                for k in ("Content-Type", "Content-Length", "Content-Encoding", "Content-Disposition"):
                    if r.getheader(k) and not (packed and k == "Content-Length"):
                        self.send_header(k, r.getheader(k))
                if packed:
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if size < 0:
                    self.close_connection = True   # no length: the end of the body is the end of the connection
                self.end_headers()
                if packed:
                    self.wfile.write(body)
                while not packed and (chunk := r.read(1 << 16)):
                    self.wfile.write(chunk)
            finally:
                c.close()

        def _down(self, e: Exception):
            """The core's database or its disk failed: said in one line, not a dropped connection the page cannot explain (2026-10-25: a full
            disk made every read fail with "disk I/O error", the thread died before answering, the proxy in front said 503 and the tasks lost their titles)."""
            full = isinstance(e, OSError) and e.errno == errno.ENOSPC or any(w in str(e) for w in ("disk I/O", "disk is full"))
            try:
                print(f"[error] {self.command} {self.path[:80]}: {e.__class__.__name__}: {e}", flush=True)
            except OSError:
                pass   # the log is on the same disk
            return self._json({"error": f"the core could not use its data ({e}){': the disk is full ― free some space and reload' if full else ''}", "down": True}, 503)

        def _mic(self, jid: str, ticket: str):
            """🎙 GET /api/jobs/<id>/audio?ticket= with Upgrade: websocket → 101, then the mic runs on this thread (voice.py)."""
            key = self.headers.get("Sec-WebSocket-Key", "")
            if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
                return self._json({"error": "a WebSocket upgrade is needed"}, 400)
            if self.headers.get("Origin") == "null" or not core.voice.redeem(jid, ticket):
                return self._json({"error": "forbidden"}, 403)
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", voice.accept(key))
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            core.voice.serve(voice.Socket(self.rfile, self.wfile), jid, core.runner, core.store)

        def _not_person(self) -> str:
            """'' when the request is the page in a person's browser, else why not. An agent's job may call the API too (its curl can
            send X-Aether): it carries its token, or lacks the browser's own Sec-Fetch-Site (a page cannot set it), or comes from a
            process the core started. Same strength as `aether trust` refusing under AETHER_AGENT: it stops an agent, not a person's
            own programs (they can write config.json anyway)."""
            if self.headers.get("Authorization"):
                return "an agent's token"
            if self.headers.get("Sec-Fetch-Site") != "same-origin" or not self.headers.get("Origin"):
                return "not sent by the page in a browser"
            try:
                loop = ipaddress.ip_address(self.client_address[0]).is_loopback
            except ValueError:
                loop = False
            if loop:
                pid = peer_pid(self.client_address[1])
                if pid and descends_from(pid, os.getpid()):
                    return "sent by a process the core started (an agent's job)"
            return ""

        def _host_ok(self) -> bool:
            if not core.peer_ok(self.client_address[0]):
                print(f"[refused] peer {self.client_address[0]} (allow_remote is off)  host={self.headers.get('Host')!r}  {self.command} {self.path[:80]}", flush=True)
                self._json({"error": "forbidden: only this machine may connect (settings.json allow_remote lets others in)"}, 403)
                return False
            if core.host_ok(self.headers.get("Host"), self.headers.get("Origin")):
                return True
            print(f"[refused] host={self.headers.get('Host')!r} origin={self.headers.get('Origin')!r} peer {self.client_address[0]}  {self.command} {self.path[:80]}", flush=True)   # add the name to settings.json hosts if it is yours
            self._json({"error": "forbidden host: open the page by 127.0.0.1 or localhost, or add the name to settings.json hosts"}, 403)
            return False

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host_ok():
                return
            u = urlparse(self.path)
            path, q = unquote(u.path), {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if path.startswith("/api/jobs/") and path.endswith("/audio"):
                    return self._mic(path.split("/")[3], q.get("ticket", ""))
                if path.startswith("/api/port/"):
                    return self._port(path, "GET")
                if path.rsplit("/", 1)[-1] in PAGE_SHARED and (path.startswith("/x/") or path.startswith("/files/")):
                    return self._file(STATIC / PAGE_SHARED[path.rsplit("/", 1)[-1]], False)
                if path == "/":
                    return self._file(STATIC / "index.html", False)
                if path.startswith("/static/"):
                    return self._file(files.resolve(STATIC, path[len("/static/"):]), False)
                if path.startswith("/files/"):
                    ws = core.need_ws()
                    return self._file(files.resolve(ws, path[len("/files/"):], core.deny()), True, ws, core.deny())
                if path.startswith("/x/"):
                    xid, _, rest = path[3:].partition("/")
                    p = core.ext()["preview"].get(xid)
                    if not p:
                        return self._json({"error": "no such extension"}, 404)
                    return self._file(core.ext_file(p, rest), True, core.ext_roots(p))
                if path == "/api/trust":
                    return self._json(core.trust_state())
                if path == "/api/vertex":
                    return self._json(core.vertex_form())
                if path == "/api/settings":
                    return self._json(core.settings_form())
                if path == "/api/settings/core":
                    return self._json(core.core_state())
                if path == "/api/github":
                    return self._json(core.github_state())
                if path == "/api/settings/where":
                    return self._json(core.repo_where(q.get("path", "")))
                if path == "/api/github/repos":
                    return self._json(core.github_repos(q.get("account", "")))
                if path == "/api/vertex/models":
                    return self._json(core.aistudio_models())
                if path == "/api/info":
                    return self._json(core.info())
                if path == "/api/poll":
                    h = core.held()
                    return self._json({"rev": core.store.rev(), "reloading": core.runner.hold, "hold": h["stamp"] if h else 0, "taking": core.taking(),
                                       "updates": core.updates(), "ext_updates": core.ext_updates(), "ext_outgoing": core.ext_outgoing(),
                                       "core_update": core.core_update_badge()})
                if path == "/api/hold":
                    tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                    return self._json(core.hold_state(core.runner.bearer(tok) if tok else None))
                if path == "/api/tasks":
                    return self._json(core.store.tasks(None if q.get("all") else "doing"))
                if path == "/api/marks":
                    try:
                        since = float(q.get("since") or 0)
                    except ValueError:
                        return self._json({"error": "since must be a number (epoch seconds)"}, 400)
                    return self._json(core.store.marks(since))
                if path == "/api/queue":
                    q = core.store.queue()
                    for j in q:
                        j["quotes"] = quotes_of(j.pop("prompt"))   # the labels only: a quote's text can be long
                    return self._json(q)
                if path == "/api/jobs":
                    jobs = core.store.jobs(q.get("task") or None)
                    for j in jobs:
                        if j["state"] == "queued":
                            j["pos"] = core.store.queued_before(j["id"]) + 1
                    return self._json({"jobs": jobs, "task": core.store.task(q.get("task") or "")})
                if path.startswith("/api/jobs/") and path.count("/") == 3:
                    j = core.store.job(path.split("/")[3])
                    if not j:
                        return self._json({"error": "no such job"}, 404)
                    if q.get("brief") == "1":
                        j = {"id": j["id"], "task": j["task"], "state": j["state"], "lines": j["lines"]}
                    return self._json(j)
                if path == "/api/files":
                    return self._json(files.listing(core.need_ws(), q.get("path", ""), core.deny()))
                if path == "/api/upload":
                    return self._json({"received": files.upload_status(core.need_ws(), q.get("path", ""), q.get("name", ""), q.get("id", ""), core.deny())})
                if path == "/api/zip" or path.startswith("/api/zip/"):
                    return self._zip(q.get("path", ""), q.get("force") == "1", q.get("history") != "0")
                if path == "/api/zipdeps":
                    return self._json({"deps": files.deps(core.need_ws(), q.get("path", ""), core.deny(), history=q.get("history") != "0")})
                if path.startswith("/api/paste/"):
                    return self._file(core.pastes.path(path.rsplit("/", 1)[1]), False)
                if path == "/api/render/img":
                    return self._file(core.renders.image(q.get("ext", ""), q.get("path", ""), q.get("key", ""), q.get("name", "")), False)
                if path == "/api/read":
                    return self._json({"path": q.get("path", ""), "text": files.read(core.need_ws(), q.get("path", ""), core.deny())})
                if path == "/api/app":
                    return self._json(core.app_start(q.get("path", "")))
                return self._json({"error": "not found"}, 404)
            except NoWorkspace as e:
                return self._json({"error": str(e)}, 409)
            except files.Outside as e:
                return self._json({"error": str(e)}, 403)
            except FileNotFoundError:
                return self._json({"error": "not found"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except sqlite3.Error as e:
                return self._down(e)
            except OSError as e:
                if e.errno != errno.ENOSPC:
                    raise
                return self._down(e)

        def do_POST(self):
            if not self._host_ok():
                return
            u = urlparse(self.path)
            path, by = u.path, None
            if path.startswith("/api/port/"):
                try:
                    return self._port(unquote(path), "POST")
                except NoWorkspace as e:
                    return self._json({"error": str(e)}, 409)
                except (files.Outside, ValueError) as e:
                    return self._json({"error": str(e)}, 403)
            if self.headers.get("X-Aether") != "1" or self.headers.get("Origin") == "null":
                tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()   # an agent's AETHER_TOKEN (spec/agent.md §4.3)
                by = core.runner.bearer(tok) if tok and self.headers.get("Origin") is None else None
                if not by or not (path == "/api/send" or (path.startswith("/api/jobs/") and path.endswith("/stop"))):
                    return self._json({"error": "forbidden"}, 403)
            if core.held() and (path in ("/api/send", "/api/upload", "/api/mkdir", "/api/paste") or
                                (path.startswith("/api/jobs/") and path.endswith(("/parallel", "/audio")))):
                h = core.held()
                return self._json({"error": h["title"] + (f": {h['text']}" if h["text"] else ""), "hold": True}, 423)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if path == "/api/upload/abort":
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    return self._json({"aborted": files.upload_abort(core.need_ws(), q.get("path", ""), q.get("name", ""), q.get("id", ""), core.deny())})
                if path == "/api/upload":   # a file dropped on the explorer: the body is the file, not JSON
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    name = q.get("name", "")
                    part = (q.get("id", ""), int(q.get("offset", 0)), int(q.get("total", 0))) if "id" in q else None
                    ws, deny = core.need_ws(), core.deny()
                    saved = files.upload(ws, q.get("path", ""), name, self.rfile, n, deny, part, q.get("big") == "1")
                    if saved is None:   # a piece of a file sent in pieces: more to come
                        return self._json({"received": files.upload_status(ws, q.get("path", ""), name, part[0], deny)})
                    if not name.lower().endswith(files.FOLDER_ZIP) or name.lower() == files.FOLDER_ZIP:
                        return self._json({"path": saved})
                    try:
                        return self._json({"path": files.unzip_folder(ws, saved, name[:-len(files.FOLDER_ZIP)], deny), "unzipped": True})
                    except (ValueError, OSError) as e:
                        return self._json({"path": saved, "unzip_error": str(e)})
                if path in ("/api/vertex", "/api/vertex/key", "/api/vertex/models/test", "/api/trust", "/api/approval",
                            "/api/settings", "/api/settings/sync", "/api/settings/check", "/api/settings/push", "/api/settings/create", "/api/settings/place", "/api/settings/mirror", "/api/settings/token",
                            "/api/settings/core/check", "/api/settings/core/update", "/api/settings/core/restart", "/api/git/pull", "/api/git/push",
                            "/api/github/start", "/api/github/poll", "/api/github/cancel", "/api/github/logout"):   # the person's own settings: only the page in a browser
                    why = self._not_person()
                    if why:
                        print(f"[refused] {path}: {why}  peer {self.client_address}", flush=True)
                        return self._json({"error": f"refused: {why}. Only a person changes this, on the page or in a terminal"}, 403)
                if path == "/api/settings/token":   # a private repository's token the person pastes: the body is the token
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    if n > 4096:
                        return self._json({"error": "too long for a token"}, 413)
                    return self._json(core.add_token(q.get("name", ""), self.rfile.read(n)))
                if path == "/api/vertex/key":   # a key file the person brings in: the body is the file
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    return self._json(core.add_key(q.get("name", ""), self.rfile.read(n)))
                if path == "/api/paste":   # an image pasted into ③: the body is the image
                    return self._json(core.pastes.add(self.rfile, n, self.headers.get("Content-Type", "")))
                b = json.loads(self.rfile.read(n) or b"{}") if n else {}
                if not isinstance(b, dict):
                    raise ValueError("body must be an object")
                if path == "/api/mkdir":
                    return self._json({"path": files.mkdir(core.need_ws(), str(b.get("path") or ""), str(b.get("name") or ""), core.deny())})
                if path == "/api/send":
                    return self._json(core.send(b, by))
                if path == "/api/render":
                    a = (str(b.get("ext") or ""), str(b.get("path") or ""))
                    return self._json(core.renders.request(*a, force=b.get("force") is True, wait=b.get("wait") is True,
                                                           page=int(b.get("page") or 0), width=int(b.get("width") or 0)))
                if path == "/api/config":
                    why = self._not_person() if "grant" in b else ""   # what a preview may do: the person's own choice, as /api/trust
                    if why:
                        print(f"[refused] /api/config grant: {why}  peer {self.client_address}", flush=True)
                        return self._json({"error": f"refused: {why}. Only a person allows a preview, on the page"}, 403)
                    return self._json(core.set_config(b))
                if path == "/api/trust":   # the person allows a folder's own code to run (what `aether trust` does in a terminal)
                    return self._json(core.set_trust(b.get("path"), b.get("on") is not False))
                if path == "/api/approval":
                    return self._json(core.set_approval(b))
                if path == "/api/settings":   # ⚙ Settings: extensions (folders, Git repositories), agents, previews
                    return self._json(core.set_settings(b))
                if path == "/api/settings/check":   # ask the repositories what is new now (the badge), without pulling
                    core.check_repos(only=str(b.get("name") or ""))
                    return self._json(core.settings_form())
                if path == "/api/settings/push":   # the person sends what changed in one clone to its repository
                    return self._json(core.push_repo(b))
                if path == "/api/settings/mirror":   # an app's ⬇ ▾ Push / Pull for a folder copied into a repository
                    return self._json(core.mirror_repo(b))
                if path == "/api/settings/place":   # the person makes a listed repository writable (in the workspace) or read-only (in the data folder)
                    return self._json(core.set_place(b))
                if path == "/api/settings/create":   # the person makes a new GitHub repository and pushes a folder of the workspace to it
                    return self._json(core.create_repo(b))
                if path == "/api/settings/sync":   # pull the Git repositories now (name: one of them)
                    core.sync_repos(wait=b.get("wait") is True, only=str(b.get("name") or ""))
                    return self._json(core.settings_form())
                if path == "/api/settings/core/check":   # check PyPI or the installed pip Git repository for core updates now
                    return self._json(core.check_core())
                if path == "/api/settings/core/update":   # upgrade a pip-installed core and restart with handoff
                    return self._json(core.update_core(wait=b.get("wait") is True))
                if path == "/api/settings/core/restart":   # run the code on disk (changed by a pip install or git pull in a terminal)
                    return self._json(core.restart_core())
                if path == "/api/git/pull":   # a folder's clone of its own: merge its upstream in
                    return self._json(core.git_pull(b))
                if path == "/api/git/push":   # a folder's clone of its own: commit and push
                    return self._json(core.git_push(b))
                if path == "/api/github/start":
                    return self._json(core.github_start(b))
                if path == "/api/github/poll":
                    return self._json(core.github_poll(b))
                if path == "/api/github/cancel":
                    return self._json(core.github_cancel(b))
                if path == "/api/github/logout":
                    return self._json(core.github_logout(b))
                if path == "/api/vertex":   # the person sets model access (what `aether setup vertex` does in a terminal)
                    return self._json(core.set_vertex(b))
                if path == "/api/vertex/models/test":   # the person tries a model before choosing it (spends one tiny call of their quota)
                    return self._json(core.aistudio_test(b.get("model")))
                if path == "/api/app/start":
                    return self._json(core.app_start(str(b.get("path") or ""), start=True))
                if path == "/api/app/stop":
                    return self._json(core.app_stop(str(b.get("path") or "")))
                if path == "/api/hold/take":
                    if by:
                        return self._json({"error": "forbidden"}, 403)
                    return self._json(core.take("force" if b.get("force") is True else "check" if b.get("check") is True else "take"))
                if path == "/api/tasks":
                    return self._json(core.store.add_task(str(b.get("title") or ""), b.get("ref") or ""))
                if path.startswith("/api/tasks/"):
                    tid = path.rsplit("/", 1)[1]
                    if not core.store.task(tid):
                        return self._json({"error": "no such task"}, 404)
                    why = b.get("outcome") in VERDICTS and self._not_person()
                    if why:
                        print(f"[refused] {path}: {why}  peer {self.client_address}", flush=True)
                        return self._json({"error": f"refused: {why}. Only a person says good or bad"}, 403)
                    return self._json(core.store.update_task(tid, b.get("title"), b.get("status"), b.get("ref"), b.get("outcome")))
                if path.startswith("/api/paste/") and path.endswith("/drop"):
                    return self._json({"dropped": core.pastes.drop(path.split("/")[3])})
                if path.startswith("/api/jobs/") and path.endswith("/stop"):
                    return self._json({"state": core.runner.stop(path.split("/")[3])})
                if path.startswith("/api/jobs/") and path.endswith("/rate"):
                    why = self._not_person()
                    if why:
                        print(f"[refused] {path}: {why}  peer {self.client_address}", flush=True)
                        return self._json({"error": f"refused: {why}. Only a person rates a reply"}, 403)
                    return self._json(core.store.rate(path.split("/")[3], b.get("rating")))
                if path.startswith("/api/jobs/") and path.endswith("/move"):
                    return self._json(core.move(path.split("/")[3], b.get("before") or None))
                if path.startswith("/api/jobs/") and path.endswith("/parallel"):
                    return self._json(core.parallel(path.split("/")[3], b.get("confirm")))
                if path.startswith("/api/jobs/") and path.endswith("/audio"):
                    return self._json(core.mic_ticket(path.split("/")[3]))
                return self._json({"error": "not found"}, 404)
            except Conflict as e:
                return self._json({"error": str(e), "conflict": e.hits}, 409)
            except (NoWorkspace, Started) as e:
                return self._json({"error": str(e)}, 409)
            except Forbidden as e:
                return self._json({"error": str(e)}, 403)
            except files.Outside as e:
                return self._json({"error": str(e)}, 403)
            except (LookupError, FileNotFoundError) as e:
                return self._json({"error": str(e)}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except sqlite3.Error as e:
                return self._down(e)
            except OSError as e:
                if e.errno != errno.ENOSPC:
                    raise
                return self._down(e)

    return H


class _HTTPServer(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True


def serve(workspace, data, host="127.0.0.1", port=8030, worker=True):
    core = Core(workspace, data)
    if worker:
        core.runner.start()
        core.sync_repos(wait=False)   # extensions from Git repositories: pulled at each start, cloned the first time
        core.check_loop(float(os.environ.get("AETHER_REPO_CHECK", "15") or 0))   # then asked now and then what is new (the badge on ⚙)
    srv = _HTTPServer((host, port), handler(core))
    core.runner.api = f"http://{'127.0.0.1' if host in ('', '0.0.0.0', '::') else host}:{srv.server_address[1]}/"   # for agents with dispatch: true
    srv.core = core
    return srv


def serve_in_thread(*a, **kw):
    srv = serve(*a, **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
