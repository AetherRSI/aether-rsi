"""Claude Code as an AetherRSI agent: translates the agent protocol (spec/agent.md §4) to `claude -p --input-format stream-json`.

- The prompt goes in through stdin, so ↪ Inject can add to the running conversation.
- An image pasted into ③ (a quote "🖼 Pasted image n" with its path) goes in as an image block (user()).
- One Claude session per task: the core hands back the session id it got from us last time (--resume).
- When the core is locked, writes to `protect` are denied through --settings (permissions.deny). Bash can still do anything the
  permission mode allows, so the default mode is acceptEdits (no shell without asking = no shell in -p).
Environment: AETHER_CLAUDE (path to claude) · AETHER_CLAUDE_PERMISSION (default acceptEdits) · AETHER_CLAUDE_MODEL ·
  AETHER_CLAUDE_MAX_USD (Claude Code stops the run at this spend; --max-budget-usd) ·
  AETHER_CLAUDE_REQUIRE_KEY=1 (refuse to start without an API key or a cloud, so a claude.ai sign-in is never used — set where the package is handed to other people)
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path


def out(**msg):
    print(json.dumps(msg, ensure_ascii=False), flush=True)


PASTED = re.compile(r"^@(\d+) 🖼 [^\n]*\n> (/[^\n]+\.(png|jpg|gif|webp))$", re.M)   # a quote of an image pasted into ③ (the core's paste.py)
MEDIA = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def user(text: str) -> str:
    """The message, then each pasted image it quotes as an image block: Claude sees it at once, with no Read outside the workspace.
    One that is gone or too big for the API (5 MB in base64) stays a path in the text."""
    content = [{"type": "text", "text": text}]
    for m in PASTED.finditer(text):
        p = Path(m.group(2))
        try:
            if p.stat().st_size > 3_750_000:
                continue
            data = base64.b64encode(p.read_bytes()).decode()
        except OSError:
            continue
        content += [{"type": "text", "text": f"@{m.group(1)}:"}, {"type": "image", "source": {"type": "base64", "media_type": MEDIA[m.group(3)], "data": data}}]
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False) + "\n"


def step(ev: dict) -> str:
    """One short line per tool call."""
    if ev.get("type") != "assistant":
        return ""
    for c in (ev.get("message") or {}).get("content") or []:
        if c.get("type") != "tool_use":
            continue
        name, a = c.get("name") or "", c.get("input") or {}
        if name == "Bash":
            return "💻 " + str(a.get("command") or "")[:120]
        if name == "Read":
            return "📖 " + Path(str(a.get("file_path") or "")).name
        if name in ("Edit", "Write", "NotebookEdit"):
            return "✏️ " + Path(str(a.get("file_path") or a.get("notebook_path") or "")).name
        if name in ("Grep", "Glob"):
            return "🔎 " + str(a.get("pattern") or "")[:80]
        if name == "WebFetch":
            return "🌐 " + str(a.get("url") or "")[:100]
        return f"🔧 {name}"
    return ""


def find_claude():
    """AETHER_CLAUDE if it still exists, else the PATH, else the newest copy bundled with the Claude desktop app (macOS).
    The bundled path carries the app's version, so a value set at start goes stale when the app updates."""
    exe = os.environ.get("AETHER_CLAUDE")
    if exe and os.path.exists(exe):
        return exe
    bundled = Path.home().glob("Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude")
    return shutil.which("claude") or max((str(p) for p in bundled), key=os.path.getmtime, default=None)


KEYS = ("CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def has_key(env: dict = None, user_settings: Path = Path.home() / ".claude" / "settings.json") -> bool:
    """Whether Claude Code bills an API key or a cloud (Vertex AI, Bedrock, Foundry) instead of falling back to a claude.ai sign-in.
    The user settings count too: Claude Code reads their env (--setting-sources user)."""
    env = dict(os.environ if env is None else env)
    try:
        env = {**(json.loads(user_settings.read_text(encoding="utf-8")).get("env") or {}), **env}
    except (OSError, ValueError, AttributeError):
        pass
    return any(str(env.get(k) or "").strip().lower() not in ("", "0", "false") for k in KEYS)


def limits(env: dict = None) -> list:
    """AETHER_CLAUDE_MAX_USD → --max-budget-usd: Claude Code itself stops the run at that spend (an unattended run needs a stop)."""
    v = str((os.environ if env is None else env).get("AETHER_CLAUDE_MAX_USD") or "").strip()
    try:
        return ["--max-budget-usd", f"{float(v):g}"] if v and float(v) > 0 else []
    except ValueError:
        return []


def failure(ev: dict) -> str:
    """The error of a result event ("" for none). A stop at the budget cap reads BudgetExceeded, so a caller never escalates past it."""
    text = str(ev.get("result") or "")
    if "budget" in str(ev.get("subtype") or "").lower() or (ev.get("is_error") and "budget" in text.lower()):
        return f"BudgetExceeded: Claude Code stopped at the cap of ${os.environ.get('AETHER_CLAUDE_MAX_USD', '?')} for this run (AETHER_CLAUDE_MAX_USD)"
    return (text or "claude reported an error") if ev.get("is_error") else ""


def main():
    start = json.loads(sys.stdin.readline())
    exe = find_claude()
    if not exe:
        out(error="claude not found: install Claude Code or set AETHER_CLAUDE")
        return
    if os.environ.get("AETHER_CLAUDE_REQUIRE_KEY") == "1" and not has_key():
        out(error="Claude Code may only run here on an API key or a cloud (set CLAUDE_CODE_USE_VERTEX=1 with ANTHROPIC_VERTEX_PROJECT_ID, "
                  "or ANTHROPIC_API_KEY): a claude.ai sign-in is not used (AETHER_CLAUDE_REQUIRE_KEY=1)")
        return
    deny = [f"{tool}(/{p}/**)" for p in start.get("protect") or [] for tool in ("Edit", "Write", "NotebookEdit")]   # "//abs/path" = absolute
    deny += [f"{tool}(/{s})" for s in os.environ.get("AETHER_SECRETS", "").split(os.pathsep) if s for tool in ("Read", "Edit", "Write")]
    trusted = os.environ.get("AETHER_WORKSPACE_TRUSTED") == "1"   # untrusted: the workspace's .claude/ settings, hooks, env and .mcp.json stay out
    cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--permission-mode", os.environ.get("AETHER_CLAUDE_PERMISSION", "acceptEdits"),
           *([] if trusted else ["--setting-sources", "user", "--strict-mcp-config"]),
           *(["--settings", json.dumps({"permissions": {"deny": deny}})] if deny else []),
           *(["--model", os.environ["AETHER_CLAUDE_MODEL"]] if os.environ.get("AETHER_CLAUDE_MODEL") else []),
           *limits(),
           *(["--resume", start["session"]] if start.get("session") else [])]
    p = subprocess.Popen(cmd, cwd=start["cwd"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, text=True, bufsize=1)
    lock, state = threading.Lock(), {"open": True}

    def say(text: str) -> bool:
        with lock:
            if not state["open"]:
                return False
            try:
                p.stdin.write(user(text))
                p.stdin.flush()
                return True
            except (BrokenPipeError, OSError):
                state["open"] = False
                return False

    def injects():   # the core's stdin → Claude's stdin, until Claude has answered
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "inject" and not say(msg.get("text") or ""):
                out(step="↪ too late for this run: send it again")

    say(start["prompt"])
    threading.Thread(target=injects, daemon=True).start()
    replies, cost, failed = [], None, ""
    for line in p.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init" and ev.get("session_id"):
            out(session=ev["session_id"])
        s = step(ev)
        if s:
            out(step=s)
        if ev.get("type") == "result":   # injects sent before this are read by Claude and answered with another result
            replies.append(str(ev.get("result") or ""))
            if ev.get("total_cost_usd") is not None:
                cost = (cost or 0) + ev["total_cost_usd"]
            failed = failure(ev) or failed
            with lock:
                if state["open"]:
                    state["open"] = False
                    p.stdin.close()
    p.wait()
    if failed or not replies:
        out(error=failed or f"claude exited ({p.returncode}) without a result")
    else:
        out(done=True, reply="\n\n".join(r for r in replies if r), cost=cost)


if __name__ == "__main__":
    main()
