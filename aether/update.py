"""Core self-update: detect how `aether-rsi` was installed (git clone, PyPI pip install, or pip install git+<repo>),
check for updates without changing files, upgrade via `sys.executable -m pip`, and hand off running jobs for restart."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION

DEFAULT_PYPI_URL = "https://pypi.org/pypi/aether-rsi/json"
_HEX40 = re.compile(r"^[0-9a-f]{40}$", re.I)
_GH_HTTPS = re.compile(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$", re.I)
_PRE_MAP = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}
_VER_RE = re.compile(
    r"^\s*v?(?:(\d+)!)?"
    r"(\d+(?:\.\d+)*)"
    r"(?:[-._]?(a|alpha|b|beta|c|rc|pre|preview)[-._]?(\d*))?"
    r"(?:[-._]?(?:post)[-._]?(\d*))?"
    r"(?:[-._]?dev(\d*))?"
    r"(?:\+.*)?\s*$",
    re.I,
)


def parse_version(v: str):
    """Parse a PEP 440-like version string into a comparable tuple, or None if unparseable."""
    m = _VER_RE.match(str(v or ""))
    if not m:
        return None
    epoch = int(m.group(1) or 0)
    release = [int(x) for x in m.group(2).split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre = (_PRE_MAP[m.group(3).lower()], int(m.group(4) or 0)) if m.group(3) else None
    post = int(m.group(5) or 0) if m.group(5) is not None else None
    dev = int(m.group(6) or 0) if m.group(6) is not None else None
    # PEP 440 ordering: .devN < a/b/rc < final < .postN; final has no pre/dev.
    if pre is None and dev is not None:
        stage = (0, dev)
    elif pre is not None:
        stage = (1, pre[0], pre[1], 0 if dev is not None else 1, dev or 0)
    else:
        stage = (2,)
    post_key = (1, post) if post is not None else (0, 0)
    return (epoch, tuple(release), stage, post_key)


def is_newer(remote: str, current: str) -> bool:
    """True when `remote` is strictly newer than `current`."""
    pr, pc = parse_version(remote), parse_version(current)
    if pr is not None and pc is not None:
        return pr > pc
    return bool(remote and current and remote.strip() != current.strip())


def has_pip(python: str = sys.executable) -> bool:
    """Whether `python -m pip` is available in this environment (false in bare uv/pipx tool venvs)."""
    if os.path.realpath(python) == os.path.realpath(sys.executable):
        return importlib.util.find_spec("pip") is not None
    try:
        r = subprocess.run([python, "-m", "pip", "--version"], capture_output=True, timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def read_direct_url(dist_name: str = "aether-rsi"):
    """Read PEP 610 direct_url.json from installed package metadata, or None."""
    try:
        raw = importlib.metadata.distribution(dist_name).read_text("direct_url.json")
    except (importlib.metadata.PackageNotFoundError, OSError):
        return None
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def detect_install(is_source: bool, direct_url=None, dist_name: str = "aether-rsi", version: str = VERSION, python: str = sys.executable) -> dict:
    """Describe how the core is installed and whether it can check/update via pip. A git clone is none of this page's: it is updated
    in its folder, as any other (git pull)."""
    if is_source:
        return {
            "kind": "source",
            "updatable": False,
            "can_check": False,
            "pip_available": has_pip(python),
            "version": version,
            "reason": "running from a git clone: update it in its folder (git pull)",
        }
    du = direct_url if direct_url is not None else read_direct_url(dist_name)
    pip_ok = has_pip(python)
    if isinstance(du, dict):
        dir_info = du.get("dir_info")
        if isinstance(dir_info, dict):
            editable = bool(dir_info.get("editable"))
            return {
                "kind": "editable" if editable else "local",
                "updatable": False,
                "can_check": False,
                "pip_available": pip_ok,
                "version": version,
                "url": str(du.get("url") or ""),
                "reason": "editable install (update its source folder)" if editable else "installed from a local folder",
            }
        vcs = du.get("vcs_info")
        if isinstance(vcs, dict) and vcs.get("vcs") == "git":
            url = str(du.get("url") or "").strip().removeprefix("git+")
            commit = str(vcs.get("commit_id") or "").strip()
            ref = str(vcs.get("requested_revision") or "").strip()
            sub = str(du.get("subdirectory") or "").strip()
            spec = f"git+{url}" + (f"@{ref}" if ref else "") + (f"#subdirectory={sub}" if sub else "")
            pinned = bool(_HEX40.match(ref))
            return {
                "kind": "git",
                "updatable": pip_ok and bool(url) and not pinned,
                "can_check": bool(url) and not pinned,
                "pip_available": pip_ok,
                "version": version,
                "url": url,
                "commit": commit,
                "ref": ref,
                "subdirectory": sub,
                "spec": spec,
                "reason": "pinned to a specific commit" if pinned else ("" if pip_ok else "pip is not installed in this environment"),
            }
        if "archive_info" in du:
            return {
                "kind": "archive",
                "updatable": False,
                "can_check": False,
                "pip_available": pip_ok,
                "version": version,
                "url": str(du.get("url") or ""),
                "reason": "installed from an archive URL",
            }
    return {
        "kind": "pypi",
        "updatable": pip_ok,
        "can_check": True,
        "pip_available": pip_ok,
        "version": version,
        "package": dist_name,
        "reason": "" if pip_ok else "pip is not installed in this environment",
    }


def _ls_remote_candidates(ref: str) -> list[str]:
    if not ref:
        return ["HEAD"]
    if ref.startswith("refs/"):
        return [ref]
    return [f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}", ref]


def ls_remote_commit(url: str, ref: str = "", timeout: float = 15.0) -> str:
    """Resolve the remote commit SHA for `ref` (or HEAD) using `git ls-remote`."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    targets = _ls_remote_candidates(ref) if ref else ["HEAD"]
    r = subprocess.run(["git", "ls-remote", url, *targets], env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or f"git ls-remote exited {r.returncode}").strip().splitlines()[-1]
        raise RuntimeError(msg)
    found = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and parts[0].strip():
            found[parts[1].strip()] = parts[0].strip()
    for t in targets:
        if t in found:
            return found[t]
    if not ref and found:
        return next(iter(found.values()))
    raise RuntimeError(f"ref {ref or 'HEAD'!r} not found in {url}")


def _github_compare(url: str, base: str, head: str, timeout: float = 5.0) -> dict | None:
    """Best-effort GitHub compare for public repos to enrich commit count and titles; returns None on any error."""
    if os.environ.get("AETHER_NO_GITHUB_API"):
        return None
    m = _GH_HTTPS.match(url)
    if not m or not base or not head or base == head:
        return None
    owner, repo = m.group(1), m.group(2)
    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repo}/compare/{base}...{head}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"AetherRSI/{VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except (OSError, urllib.error.URLError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ahead = int(data.get("ahead_by") or 0)
    commits = [
        {"sha": str(c.get("sha") or "")[:7], "message": str(((c.get("commit") or {}).get("message") or "").splitlines()[0])[:120]}
        for c in (data.get("commits") or [])[-5:]
        if isinstance(c, dict)
    ]
    return {"ahead_by": ahead, "commits": commits}


def check_pypi(current_version: str, pypi_url: str = "", timeout: float = 15.0) -> dict:
    """Query PyPI JSON API and return update status."""
    url = pypi_url or os.environ.get("AETHER_PYPI_URL") or DEFAULT_PYPI_URL
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": f"AetherRSI/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    latest = str(((data.get("info") or {}).get("version") or "")).strip()
    if not latest:
        raise RuntimeError("PyPI response has no info.version")
    newer = is_newer(latest, current_version)
    return {
        "behind": 1 if newer else 0,
        "available": newer,
        "latest_version": latest,
        "error": "",
    }


def check_git(inst: dict, timeout: float = 15.0) -> dict:
    """Query the remote Git repository for the installed pip git+<url> package."""
    url, cur, ref = inst.get("url", ""), inst.get("commit", ""), inst.get("ref", "")
    remote = ls_remote_commit(url, ref, timeout=timeout)
    if not cur:
        return {"behind": 0, "available": False, "remote_commit": remote, "error": ""}
    if remote == cur:
        return {"behind": 0, "available": False, "remote_commit": remote, "commits": [], "error": ""}
    cmp_info = _github_compare(url, cur, remote)
    behind = max(1, int(cmp_info["ahead_by"])) if cmp_info and cmp_info.get("ahead_by") else 1
    return {
        "behind": behind,
        "available": True,
        "remote_commit": remote,
        "commits": (cmp_info or {}).get("commits", []),
        "error": "",
    }


def check_core(inst: dict, pypi_url: str = "", timeout: float = 15.0) -> dict:
    """Run an update check matching `inst['kind']` and return a normalized news dict."""
    now = time.time()
    base = {
        "kind": inst.get("kind", "source"),
        "available": False,
        "behind": 0,
        "at": now,
        "error": "",
        "latest_version": "",
        "remote_commit": "",
        "commits": [],
    }
    if not inst.get("can_check"):
        return base
    try:
        if inst["kind"] == "git":
            res = check_git(inst, timeout=timeout)
        elif inst["kind"] == "pypi":
            res = check_pypi(inst.get("version", VERSION), pypi_url=pypi_url, timeout=timeout)
        else:
            return base
        return {**base, **res, "at": time.time()}
    except Exception as e:
        return {**base, "at": time.time(), "error": str(e)}


def upgrade_command(inst: dict, python: str = sys.executable) -> list[str]:
    """Build the pip upgrade command for the given installation descriptor."""
    kind = inst.get("kind")
    if kind == "git":
        spec = inst.get("spec")
        if not spec:
            raise ValueError("missing git repository URL")
        return [python, "-m", "pip", "install", "--upgrade", "--force-reinstall", spec]
    if kind == "pypi":
        pkg = inst.get("package") or "aether-rsi"
        idx = os.environ.get("AETHER_PIP_INDEX_URL")
        cmd = [python, "-m", "pip", "install", "--upgrade"]
        if idx:
            cmd += ["--index-url", idx]
        cmd.append(pkg)
        return cmd
    raise ValueError(inst.get("reason") or f"core update from UI is not supported for {kind} installs")


def run_upgrade(inst: dict, python: str = sys.executable, timeout: float = 300.0) -> tuple[bool, str]:
    """Run pip install to upgrade the core. Returns (ok, log_tail)."""
    cmd = upgrade_command(inst, python=python)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    out = ((r.stdout or "") + ("\n" + r.stderr if r.stderr else "")).strip()
    tail = "\n".join(out.splitlines()[-40:])
    return r.returncode == 0, tail

