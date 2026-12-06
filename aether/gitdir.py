"""A workspace folder that is a Git clone of its own (the core's clone too): Pull / Push from ⬇ ▾ in 📂 Files, as an app's.

Nothing goes into settings.json and nothing is read as an extension: the clone's own git settings say where it pulls from and pushes
to, and its own credentials are used, as git in a terminal. Pull merges (a fast-forward when nothing was committed here); a conflict
leaves the clone as it was. A push URL that is not one ("DISABLED-…" in remote.<name>.pushurl, to keep a public repository out of
reach) refuses Push. Only the person, on the page, pulls or pushes.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import settings

_PUSHABLE = re.compile(r"^(\w[\w+.-]*://|[\w.-]+@[\w.-]+:|/|\.{1,2}/|[A-Za-z]:[\\/])")   # a URL, scp-like host:path or a path; "DISABLED-…" is none


def _g(root: Path, *args, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def _no_cred(url: str) -> str:
    return re.sub(r"^(\w+://)[^/@]*@", r"\1", url or "")   # never a token someone put in the URL


def clone_root(p: Path, ws: Path) -> Path | None:
    """The clone this workspace folder is (or sits in), without leaving the workspace; None when there is none."""
    for d in (p, *p.parents):
        if d != ws and ws not in d.parents:
            return None
        if (d / ".git").exists():
            return d
    return None


def info(root: Path) -> dict:
    """The clone as git's own settings have it (no network): {branch, commit, remote, merge, upstream, url, push_remote, push_to,
    push_url, pull_blocked, push_blocked} + clone_status (ahead, behind, changed, commit_message); {} when git cannot read it."""
    cfg = lambda key: (lambda r: r.stdout.strip() if r.returncode == 0 else "")(_g(root, "config", "--get", key, timeout=10))
    try:
        branch = _g(root, "symbolic-ref", "--quiet", "--short", "HEAD", timeout=10).stdout.strip()
        commit = _g(root, "rev-parse", "HEAD", timeout=10).stdout.strip()
        remote = cfg(f"branch.{branch}.remote") if branch else ""
        merge = cfg(f"branch.{branch}.merge").removeprefix("refs/heads/") if branch else ""
        push_remote = (cfg(f"branch.{branch}.pushRemote") or cfg("remote.pushDefault") or remote) if branch else ""
        url = _g(root, "remote", "get-url", remote, timeout=10).stdout.strip() if remote and remote != "." else ""
        push_url = _g(root, "remote", "get-url", "--push", push_remote, timeout=10).stdout.strip() if push_remote and push_remote != "." else ""
    except (OSError, subprocess.SubprocessError):
        return {}
    upstream = f"{remote}/{merge}" if remote and remote != "." and merge else ""
    pull_blocked = ("the clone is not on a branch" if not branch
                    else "" if upstream else f"{branch} has no upstream to pull from (git branch -u <remote>/<branch>)")
    push_blocked = pull_blocked or ("" if _PUSHABLE.match(push_url)
                                    else f"pushing to {push_remote} is turned off in this clone (remote.{push_remote}.pushurl is {push_url!r})")
    st = settings.clone_status(root)
    return {"branch": branch, "commit": commit, "remote": remote, "merge": merge, "upstream": upstream, "url": _no_cred(url),
            "push_remote": push_remote, "push_to": f"{push_remote}/{merge if push_remote == remote else branch}" if push_remote else "",
            "push_url": _no_cred(push_url), "pull_blocked": pull_blocked, "push_blocked": push_blocked,
            "ahead": int(st.get("ahead") or 0), "behind": int(st.get("behind") or 0), "changed": st.get("changed") or [],
            "commit_message": st.get("commit_message") or ""}


def pull(root: Path, g: dict, timeout: float = 180.0) -> dict:
    """The person's Pull: merge the upstream into the branch (edits not committed are stashed and put back). A conflict leaves the
    clone as it was. → {pulled: commits that came, merged, files: changed paths (relative to the clone)}"""
    if g.get("pull_blocked"):
        raise ValueError(g["pull_blocked"])
    try:
        before = _g(root, "rev-parse", "HEAD", timeout=10).stdout.strip()
        r = _g(root, "-c", "pull.rebase=false", "pull", "--ff", "--no-edit", "--autostash", g["remote"], g["merge"], timeout=timeout)
        if r.returncode:
            if (root / ".git" / "MERGE_HEAD").exists():
                _g(root, "merge", "--abort")   # the person settles it in the clone (a terminal), then pulls again
                raise ValueError(f"{g['upstream']} changed the same lines as the commits or edits here: not merged (settle it in the clone, then Pull)")
            raise ValueError(settings._last_line(r, "git pull"))
        after = _g(root, "rev-parse", "HEAD", timeout=10).stdout.strip()
        if after == before:
            return {"pulled": 0, "merged": False, "files": []}
        files = [f for f in _g(root, "diff", "--name-only", before, after, timeout=30).stdout.splitlines() if f]
        pulled = int(_g(root, "rev-list", "--count", f"{before}..{after}", timeout=10).stdout.strip() or 0)
        parents = _g(root, "rev-list", "--parents", "-n", "1", after, timeout=10).stdout.split()[1:]
        merged = len(parents) > 1 and parents[0] == before   # a merge commit made here, not one that came with a fast-forward
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"git: {e}"[:300])
    out = (r.stdout + r.stderr).lower()
    return {"pulled": pulled - merged, "merged": merged, "files": files[:500], "stash_conflict": "autostash" in out and "conflict" in out}


def push(root: Path, g: dict, message: str = "", timeout: float = 120.0) -> dict:
    """The person's Push: commit what changed (message, all of it; a file that looks like a secret stops it) and push the branch to
    push_to. Commits the upstream has and the clone not: Pull first. → {committed, pushed}"""
    if g.get("push_blocked"):
        raise ValueError(g["push_blocked"])
    if g.get("behind"):
        raise ValueError(f"{g['upstream']} has {g['behind']} commit(s) the clone does not: Pull first, then Push")
    try:
        committed = settings.commit_all(root, g.get("changed") or [], message)
        ahead = int(settings.clone_status(root).get("ahead") or 0)
        if not ahead:
            return {"committed": committed, "pushed": 0}
        target = g["push_to"].split("/", 1)[1] if "/" in g["push_to"] else g["branch"]
        r = _g(root, "push", g["push_remote"], f"HEAD:refs/heads/{target}", timeout=timeout)
        if r.returncode:
            text = (r.stderr + r.stdout).lower()
            if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
                raise ValueError("the repository has newer commits: Pull first, then Push")
            if "403" in text or "denied" in text or "not allowed" in text or "write access" in text:
                raise ValueError(f"{g['push_url']} refused the push: this machine's git credentials may only read it")
            raise ValueError(settings._last_line(r, "git push"))
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"git: {e}"[:300])
    return {"committed": committed, "pushed": ahead}
