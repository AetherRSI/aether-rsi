"""🧩 An app that starts on first use (aether.json "start", spec/app.md §1.1): opened in the shell while its server does not answer, the
core runs its start command once in the app's folder, detached, and the shell waits until every port answers. Only in a workspace the
person trusts: the command is the workspace's own code."""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

WAIT = 60   # seconds a start may take after the command finishes: if it ended well with no server answering by then, fail


def ports_of(app: dict) -> list:
    """The ports that answer once the app is up: its url's, then its ports."""
    out = []
    if app.get("url"):
        u = urlparse(app["url"])
        out.append(u.port or (443 if u.scheme == "https" else 80))
    return [*out, *(p for p in app.get("ports") or [] if p not in out)]


def answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def tail(log: Path, n: int = 600) -> str:
    try:
        return log.read_bytes()[-n:].decode(errors="replace").strip()
    except OSError:
        return ""


class Starts:
    def __init__(self, logs: Path):
        self.logs = logs
        self._lock = threading.Lock()   # two tabs open the app at once: one start
        self._runs = {}   # the app's folder → {proc, at, log}

    def state(self, folder: Path, app: dict, launch: bool = False, env: dict | None = None) -> dict:
        """{state: up | starting | down | failed, ports, owned, error?, log?}. launch: start it unless it is up or a start is under way."""
        ports, key = ports_of(app), str(folder)
        if all(map(answers, ports)):
            with self._lock:
                owned = key in self._runs
            return {"state": "up", "ports": ports, "owned": owned}
        with self._lock:
            r = self._runs.get(key)
            if r:
                rc = r["proc"].poll() if r["proc"] else 127
                if rc is None or (rc == 0 and time.time() - r["at"] < WAIT):
                    res = {"state": "starting", "ports": ports, "owned": True, "running": rc is None}
                    t = tail(r["log"])
                    if t:
                        res["log"] = t
                    return res
                why = r.get("error") or (f"the start command ended with {rc}" if rc else f"started, but :{' :'.join(map(str, ports))} did not answer within {WAIT} s")
                if not launch:
                    return {"state": "failed", "ports": ports, "owned": True, "error": why, "log": tail(r["log"])}
            elif not launch:
                return {"state": "down", "ports": ports, "owned": False}
            self._runs[key] = self._spawn(folder, app, env)
            return {"state": "starting", "ports": ports, "owned": True, "running": True}

    @staticmethod
    def _cmd(raw: list) -> list:
        return [sys.executable if x == "{python}" else x for x in raw]

    def stop(self, folder: Path, app: dict, env: dict | None = None) -> dict:
        """Run app["stop"] in folder, wait briefly for ports to close, and drop ownership."""
        ports, key, cmd = ports_of(app), str(folder), self._cmd(app["stop"])
        self.logs.mkdir(parents=True, exist_ok=True)
        log = self.logs / f"start-{hashlib.sha1(key.encode()).hexdigest()[:12]}.log"
        err = ""
        with open(log, "ab") as out:
            out.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} STOP {folder} {' '.join(cmd)}\n".encode())
            out.flush()
            try:
                r = subprocess.run(cmd, cwd=key, env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=subprocess.STDOUT, timeout=15)
                if r.returncode:
                    err = f"the stop command ended with {r.returncode}"
            except (OSError, subprocess.TimeoutExpired) as e:
                out.write(f"{e}\n".encode())
                err = f"the stop command could not run: {e}"
        for _ in range(12):
            if not any(map(answers, ports)):
                break
            time.sleep(0.25)
        with self._lock:
            self._runs.pop(key, None)
        up = all(map(answers, ports))
        print(f"[stop] {folder.name}: {' '.join(cmd)} -> {'still up' if up else 'down'}", flush=True)
        res = {"state": "up" if up else "down", "ports": ports, "owned": False}
        if err and up:
            res["error"] = err
            res["log"] = tail(log)
        return res

    def _spawn(self, folder: Path, app: dict, env: dict | None) -> dict:
        cmd = self._cmd(app["start"])
        self.logs.mkdir(parents=True, exist_ok=True)
        log = self.logs / f"start-{hashlib.sha1(str(folder).encode()).hexdigest()[:12]}.log"
        with open(log, "ab") as out:
            out.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {folder} {' '.join(cmd)}\n".encode())
            out.flush()
            try:
                proc = subprocess.Popen(cmd, cwd=str(folder), env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True)   # its server outlives the core's --reload swaps
            except OSError as e:   # no such program: failed, not a 500
                out.write(f"{e}\n".encode())
                return {"proc": None, "at": time.time(), "log": log, "error": f"the start command could not run: {e}"}
        print(f"[start] {folder.name}: {' '.join(cmd)} (log {log})", flush=True)
        return {"proc": proc, "at": time.time(), "log": log}
