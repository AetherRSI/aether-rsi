"""Gemini through the Gemini API (Google AI Studio) as an AetherRSI agent ― Python's standard library only, nothing to install.

- The key is GEMINI_API_KEY. A free key from https://aistudio.google.com/app/apikey works (the free tier: rate limits, and Google may
  use what is sent to improve its products). The model is gemini-3.8-flash, which the free tier serves; set AETHER_AISTUDIO_MODEL for another.
- The model gets four tools, all inside the workspace (the working directory): list_files, read_file, write_file, replace_in_file.
  There is no shell. Paths outside the workspace, in `protect` or in AETHER_SECRETS are refused.
- One conversation per task: the history is kept in ~/.cache/aether-rsi/gemini/<session>.json and the core hands the session back.
- ↪ Inject: text that arrives while it runs goes in before the next call to the model.
- Busy: when the job's first call finds the model busy (503 / 500 / 429) or slow (no answer in 60 s), the job moves on to the next model of
  AETHER_AISTUDIO_FALLBACK at once and stays there. Only the first call: later ones carry the thought signatures of the model that made them.
Environment: GEMINI_API_KEY · AETHER_AISTUDIO_MODEL (default gemini-3.8-flash) · AETHER_AISTUDIO_FALLBACK (comma-separated, tried after it;
default gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite; empty: none) · AETHER_AISTUDIO_URL (the API's base URL; the tests point it at a fake)
"""

import json
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

MODEL = os.environ.get("AETHER_AISTUDIO_MODEL") or "gemini-3.8-flash"
FALLBACK = [m.strip() for m in os.environ.get("AETHER_AISTUDIO_FALLBACK", "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite").split(",")
            if m.strip() and m.strip() != MODEL]   # 2026-11-22: the free tier's 3.8-flash was busy while these answered in 1–3 s
BASE = (os.environ.get("AETHER_AISTUDIO_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
ROUNDS = 40                 # calls to the model per job: a loop that never answers ends here
READ_MAX = 200_000          # characters of one read_file
HISTORY_MAX = 1_500_000     # characters of the kept conversation: the oldest turns go first
SESSIONS = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "aether-rsi" / "gemini"
SID = re.compile(r"^[0-9a-f]{32}$")

TOOLS = [
    {"name": "list_files", "description": "List a folder of the workspace (folders end with /).",
     "parameters": {"type": "object", "properties": {"path": {"type": "string", "description": "relative to the workspace; . for its top"}}}},
    {"name": "read_file", "description": "Read a text file of the workspace, optionally only some lines (1-based, inclusive).",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
                    "required": ["path"]}},
    {"name": "write_file", "description": "Write a whole text file of the workspace (made if missing, replaced if there).",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "replace_in_file", "description": "Replace one exact piece of text in a file of the workspace. old must occur exactly once.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
                    "required": ["path", "old", "new"]}},
]


def out(**msg):
    print(json.dumps(msg, ensure_ascii=False), flush=True)


class Failed(Exception):
    pass


class Workspace:
    """The tools: everything stays inside cwd, nothing is written into protect, nothing is read from the secrets."""

    def __init__(self, cwd, protect, secrets):
        self.root = Path(cwd).resolve()
        self.protect = [Path(p).resolve() for p in protect if p]
        self.secrets = {Path(p).resolve() for p in secrets if p}

    def path(self, rel, write=False) -> Path:
        p = (self.root / str(rel or ".")).resolve()
        if p != self.root and self.root not in p.parents:
            raise Failed(f"{rel}: outside the workspace")
        if p in self.secrets:
            raise Failed(f"{rel}: a secret")
        if write and any(p == q or q in p.parents for q in self.protect):
            raise Failed(f"{rel}: protected (the core is locked)")
        return p

    def name(self, p: Path) -> str:
        return str(p.relative_to(self.root)) if p != self.root else "."

    def list_files(self, path="."):
        p = self.path(path)
        if not p.is_dir():
            raise Failed(f"{path}: not a folder")
        items = sorted(x.name + ("/" if x.is_dir() else "") for x in p.iterdir() if x.name != ".git")
        return "\n".join(items[:500]) + (f"\n… {len(items) - 500} more" if len(items) > 500 else "")

    def read_file(self, path, start_line=None, end_line=None):
        p = self.path(path)
        if not p.is_file():
            raise Failed(f"{path}: no such file")
        raw = p.read_bytes()
        if b"\0" in raw[:8192]:
            raise Failed(f"{path}: not a text file")
        text = raw.decode("utf-8", errors="replace")
        if start_line or end_line:
            lines = text.splitlines(keepends=True)
            text = "".join(lines[max(1, int(start_line or 1)) - 1:int(end_line or len(lines))])
        return text if len(text) <= READ_MAX else text[:READ_MAX] + f"\n… cut at {READ_MAX} characters: read it in parts (start_line, end_line)"

    def write_file(self, path, content):
        p = self.path(path, write=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(content), encoding="utf-8")
        return f"wrote {self.name(p)} ({len(str(content))} characters)"

    def replace_in_file(self, path, old, new):
        p = self.path(path, write=True)
        if not p.is_file():
            raise Failed(f"{path}: no such file")
        text = p.read_text(encoding="utf-8")
        n = text.count(str(old)) if old else 0
        if n != 1:
            raise Failed(f"{path}: the old text occurs {n} times (it must occur exactly once)")
        p.write_text(text.replace(str(old), str(new)), encoding="utf-8")
        return f"replaced in {self.name(p)}"

    def run(self, name, args):
        """(result for the model, step line). A refused or failed call goes back to the model as an error, not to the person."""
        icon = {"list_files": "📂", "read_file": "📖", "write_file": "✏️", "replace_in_file": "✏️"}.get(name, "🔧")
        line = f"{icon} {args.get('path') or '.'}" if icon != "🔧" else f"🔧 {name}"
        try:
            if name not in ("list_files", "read_file", "write_file", "replace_in_file"):
                raise Failed(f"no tool {name}")
            return {"result": getattr(self, name)(**args)}, line
        except Failed as e:
            return {"error": str(e)}, line + " ✗"
        except (OSError, TypeError, ValueError) as e:
            return {"error": f"{type(e).__name__}: {e}"}, line + " ✗"


def ask(contents, system, key, first=False):
    """One call to generateContent. Rate limits wait and try again (the free tier's per-minute limit); a model the key may not use fails at once.
    first: the job's first call, which may move to the next model of FALLBACK instead of waiting (see the top)."""
    global MODEL
    body = json.dumps({"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                       "tools": [{"functionDeclarations": TOOLS}]}).encode()
    attempt = 0
    while True:
        req = urllib.request.Request(f"{BASE}/models/{MODEL}:generateContent", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=60 if first and FALLBACK else 300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                err = json.load(e).get("error") or {}
            except ValueError:
                err = {}
            msg = str(err.get("message") or e.reason)
            busy = e.code in (429, 500, 503) and "limit: 0" not in msg
            if first and FALLBACK and (busy or (e.code == 429 and "limit: 0" in msg)):
                out(step=f"⏳ {MODEL} {e.code} → {FALLBACK[0]}")
                MODEL = FALLBACK.pop(0)
                continue
            if e.code == 429 and "limit: 0" in msg:
                raise Failed(f"{MODEL} has no free tier for this key: set AETHER_AISTUDIO_MODEL to a model it serves (API: {msg[:300]})")
            if busy and attempt < 3:
                delay = next((d.get("retryDelay") for d in err.get("details") or [] if isinstance(d, dict) and d.get("retryDelay")), "")
                wait = min(60, int(float(str(delay).rstrip("s") or 0)) or 10 * 2 ** attempt)
                out(step=f"⏳ {e.code}: waiting {wait} s")
                time.sleep(wait)
                attempt += 1
                continue
            raise Failed(f"Gemini API {e.code}: {msg[:500]}")
        except (urllib.error.URLError, TimeoutError) as e:
            if first and FALLBACK:
                out(step=f"⏳ {MODEL} no answer → {FALLBACK[0]}")
                MODEL = FALLBACK.pop(0)
                continue
            raise Failed(f"Gemini API unreachable: {e}")


def load(sid):
    try:
        return json.loads((SESSIONS / f"{sid}.json").read_text(encoding="utf-8")) if sid and SID.match(sid) else []
    except (OSError, ValueError):
        return []


def save(sid, contents):
    while len(json.dumps(contents, ensure_ascii=False)) > HISTORY_MAX and len(contents) > 1:
        contents.pop(0)
        while contents and not (contents[0].get("role") == "user" and all("text" in p for p in contents[0].get("parts") or [{}])):
            contents.pop(0)   # start again at a message of the person, never at half a tool call
    SESSIONS.mkdir(parents=True, exist_ok=True)
    (SESSIONS / f"{sid}.json").write_text(json.dumps(contents, ensure_ascii=False), encoding="utf-8")


def main():
    start = json.loads(sys.stdin.readline())
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        out(error="GEMINI_API_KEY is not set: get a free key at https://aistudio.google.com/app/apikey and put it in the environment "
                  "or in settings.json env (README: Quick start)")
        return
    ws = Workspace(start["cwd"], start.get("protect") or [], os.environ.get("AETHER_SECRETS", "").split(os.pathsep))
    sid = start.get("session") if SID.match(str(start.get("session") or "")) else uuid.uuid4().hex
    contents = load(sid)
    out(session=sid)
    system = (f"You are a coding agent working in the folder {ws.root}. Use the tools to look at and change its files; you cannot run commands. "
              "Answer in the language of the person, briefly, and say which files you changed.")
    injected = queue.Queue()

    def injects():   # the core's stdin → the next call to the model
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "inject" and msg.get("text"):
                injected.put(msg["text"])

    threading.Thread(target=injects, daemon=True).start()
    contents.append({"role": "user", "parts": [{"text": start["prompt"]}]})
    out(step=f"✨ {MODEL}")
    try:
        for n in range(ROUNDS):
            r = ask(contents, system, key, first=n == 0)
            cand = (r.get("candidates") or [{}])[0]
            content = cand.get("content") or {}
            if not content.get("parts"):
                why = (r.get("promptFeedback") or {}).get("blockReason") or cand.get("finishReason") or "no answer"
                raise Failed(f"Gemini gave no answer ({why})")
            contents.append({"role": "model", "parts": content["parts"]})   # as sent: Gemini 3 needs its thought signatures back
            calls = [p["functionCall"] for p in content["parts"] if "functionCall" in p]
            answers = []
            for c in calls:
                result, line = ws.run(c.get("name") or "", c.get("args") or {})
                out(step=line)
                answers.append({"functionResponse": {"name": c.get("name") or "", "response": result, **({"id": c["id"]} if c.get("id") else {})}})
            more = []
            while not injected.empty():
                more.append(injected.get())
                out(step=f"↪ {more[-1][:60]}")
            if not calls and not more:
                save(sid, contents)
                reply = "".join(p.get("text") or "" for p in content["parts"] if not p.get("thought")).strip()
                out(done=True, reply=reply or "(no text)")
                return
            contents.append({"role": "user", "parts": answers + [{"text": t} for t in more]})
            save(sid, contents)
        raise Failed(f"stopped after {ROUNDS} calls to the model without an answer")
    except Failed as e:
        save(sid, contents)
        out(error=str(e))


if __name__ == "__main__":
    main()
