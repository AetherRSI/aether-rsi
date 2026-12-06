"""The machine's settings: settings.json beside the core's clone (or <data>/settings.json for a pip install, or AETHER_SETTINGS).

  {"extensions": ["/abs/folder", "https://host/owner/repo.git", {"repo": url, "branch", "path", "github" | "token_env" | "token_file"}, ...],
                                                             always read, whatever the workspace (after its extensions/); a repository is cloned into <data>/repos/
   "agents": {"<id>": {"off": true, "env": {...}, "variants": [{"id", "label", "env"}]}},   per agent on this machine; variants are picked under Send ▾
   "previews": {"<id>": {"off": true}},
   "vertex": {"credentials": "/abs/key.json", "project": "id", "region": "global"},   handed to every agent as the env below
   "env": {"NAME": "value"},                                  more env for agents (wins over vertex)
   "hosts": ["name.example"],                                 more names the page may be opened by (a proxy in front); IP addresses and localhost always pass
   "allow_remote": false}                                     true: other machines may connect (default: only this one, which a proxy in front also is)

Read again when the file changes, so editing it needs no restart. A bad entry is skipped and reported, never fatal.
The core passes the credentials file's path, never its contents. Keep settings.json out of git (settings.example.json is the template).
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

VERTEX_ENV = {   # what Claude Code, Gemini CLI and the Google client libraries read
    "credentials": ["GOOGLE_APPLICATION_CREDENTIALS"],
    "project": ["ANTHROPIC_VERTEX_PROJECT_ID", "GOOGLE_CLOUD_PROJECT"],
    "region": ["CLOUD_ML_REGION", "GOOGLE_CLOUD_LOCATION"],
}
VERTEX_ON = {"CLAUDE_CODE_USE_VERTEX": "1", "GOOGLE_GENAI_USE_VERTEXAI": "true"}


def where(repo: Path, data: Path, source_checkout: bool) -> Path:
    if "AETHER_SETTINGS" in os.environ:
        return Path(os.environ["AETHER_SETTINGS"]).expanduser()
    return repo / "settings.json" if source_checkout else data / "settings.json"


REPO_SCHEMES = ("https://", "http://", "git@", "ssh://", "git://")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
VARIANT_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
RESERVED_ENV = {"AETHER_WORKSPACE_TRUSTED", "AETHER_SECRETS", "AETHER_AGENT", "AETHER_URL", "AETHER_API", "AETHER_TOKEN", "AETHER_JOB", "AETHER_TASK"}   # the core's own: no variant or agent env may set them


def repo_spec(e):
    """An extensions entry that names a Git repository → {url, branch, path, token_env, token_file, github, user, name, writable?}, else None.
    "https://host/owner/repo.git#branch" or {"repo": url, "branch"?, "path"?, "token_env"?, "token_file"?, "github"?, "user"?, "writable"?, "folder"?}."""
    if isinstance(e, str):
        u = e.strip()
        if not (u.startswith(REPO_SCHEMES) or u.endswith(".git")):
            return None
        url, _, branch = u.partition("#")
        d = {"url": url}
        if branch:
            d["branch"] = branch
    elif isinstance(e, dict) and isinstance(e.get("repo"), str) and e["repo"].strip():
        d = {"url": e["repo"].strip(), **{k: e[k] for k in ("branch", "path", "token_env", "token_file", "github", "user") if isinstance(e.get(k), str) and e[k].strip()}}
        if e.get("writable") is True:
            d["writable"] = True
            f = e.get("folder")
            if isinstance(f, str) and f.strip():
                d["folder"] = f.strip().strip("/")
        if isinstance(e.get("mirror"), list):   # workspace folders copied into this clone and pushed (an app's ⬇ ▾ Push / Pull)
            ms = [{"from": m["from"].strip().strip("/"), "to": str(m.get("to") or "").strip().strip("/")} for m in e["mirror"]
                  if isinstance(m, dict) and isinstance(m.get("from"), str) and m["from"].strip() and isinstance(m.get("to", ""), str)]
            if ms:
                d["mirror"] = ms
    else:
        return None
    parts = [x for x in re.split(r"[/:]", d["url"].removesuffix("/").removesuffix(".git")) if x]
    d["name"] = re.sub(r"[^A-Za-z0-9_.-]", "_", "-".join(parts[-2:])) or "repo"   # owner-repo: two owners' "tools" do not share a folder
    return d


def same_repo(a: str, b: str) -> bool:
    """Two remote URLs name one repository: credentials, a trailing .git or /, case and git@github.com: ⇄ https://github.com/ aside."""
    norm = lambda u: re.sub(r"(\.git)?/*$", "", re.sub(r"^(\w+://)[^/@]*@", r"\1", u.strip())).lower().replace("git@github.com:", "https://github.com/")
    return bool(a.strip() and b.strip()) and norm(a) == norm(b)


def clone_of(folder: Path) -> str:
    """The folder's own Git remote (origin) if it is the top of a clone, else ""."""
    if not (folder / ".git").exists():
        return ""
    try:
        return subprocess.run(["git", "-C", str(folder), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def repo_root(spec: dict, repos: Path, workspace: Path | None = None) -> Path | None:
    """Where a repository is cloned: <workspace>/extensions/<name> when writable (or its folder: a clone already in the workspace, linked
    where it is), else <data>/repos/<name>. A folder outside the workspace is none."""
    if spec.get("writable"):
        if not workspace:
            return None
        if spec.get("folder"):
            f = spec["folder"]
            if f.startswith("/") or "\\" in f or ".." in f.split("/"):
                return None
            return workspace / f
        return workspace / "extensions" / spec["name"]
    return repos / spec["name"]


def repo_dir(spec: dict, repos: Path, workspace: Path | None = None) -> Path | None:
    """Where the clone's extensions are: its `path`, else its extensions/ folder, else the clone itself."""
    root = repo_root(spec, repos, workspace)
    if root is None:
        return None
    if spec.get("path"):
        return (root / spec["path"]).resolve()
    return (root / "extensions").resolve() if (root / "extensions").is_dir() else root.resolve()


def _resolve_token(spec: dict, env: dict, data_dir: Path | None = None) -> str:
    if spec.get("token_env"):
        token = env.get(spec["token_env"]) or os.environ.get(spec["token_env"], "")
        if not token:
            raise ValueError(f"token_env: {spec['token_env']} is not set")
        return token
    if spec.get("token_file"):
        try:
            return Path(spec["token_file"]).expanduser().read_text().strip()
        except OSError as e:
            raise ValueError(f"token_file: {e.strerror or e}")
    if spec.get("github"):
        from . import github
        keys_dir = (data_dir or Path(os.environ.get("AETHER_DATA", "~/.aether-rsi")).expanduser()).resolve() / "keys"
        return github.get_token(keys_dir, spec["github"])
    return ""


def git_env(spec: dict, env: dict, data_dir: Path | None = None) -> dict:
    """git never asks (no terminal behind the core). SSH uses the machine's keys; a token for https goes in an Authorization header
    through GIT_CONFIG_* (this command only: not in the URL, the process list or the clone's .git/config)."""
    out = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG_COUNT" and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    out["GIT_TERMINAL_PROMPT"] = "0"
    out.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    token = _resolve_token(spec, env, data_dir=data_dir)
    if token and spec["url"].startswith(("https://", "http://")):
        basic = base64.b64encode(f"{spec.get('user') or 'x-access-token'}:{token}".encode()).decode()
        out |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
    return out


def sync_repo(spec: dict, repos: Path, env: dict | None = None, timeout: float = 120, data_dir: Path | None = None, workspace: Path | None = None) -> str:
    """Clone (shallow) or pull --ff-only one repository into <workspace>/extensions/<name> (writable) or repos/<name>. Returns "" or what went wrong (the token never in it)."""
    root = repo_root(spec, repos, workspace)
    if root is None:
        return "choose a workspace folder first"
    try:
        genv = git_env(spec, env or {}, data_dir=data_dir or repos.parent)
        root.parent.mkdir(parents=True, exist_ok=True)
        if (root / ".git").is_dir():
            if repo_status(spec, repos, workspace=workspace).get("ahead"):   # commits made here, not pushed yet: put them on top of what came (Push sends them later)
                cmd = ["git", "-C", str(root), "pull", "--rebase", "--autostash"]
            else:
                cmd = ["git", "-C", str(root), "pull", "--ff-only"]   # not --depth: a shallow history cut again cannot fast-forward
        else:
            cmd = ["git", "clone", "--depth", "1", *(["-b", spec["branch"]] if spec.get("branch") else []), spec["url"], str(root)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=genv, stdin=subprocess.DEVNULL)
        if r.returncode:
            if "no such ref was fetched" in r.stderr and not _git(root, "ls-remote", "--heads", "origin", env=genv, timeout=timeout).stdout.strip():
                return ""   # the repository is still empty: nothing to pull (the first Push makes its branch)
            if "--rebase" in cmd and (root / ".git" / "rebase-merge").exists():
                _git(root, "rebase", "--abort")   # a conflict: leave the clone as it was, the person settles it
                return "the repository changed the same lines as the commits made here: not pulled (settle it in the clone, then Sync)"
            return refused_hint(spec, r.stderr, _sign_in_kind(spec, data_dir or repos.parent)) or _last_line(r, "git")
        if not _git(root, "config", "--get", "remote.origin.fetch").stdout.strip():   # a shallow clone of an empty repository gets none:
            _git(root, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")   # without it no origin/<branch> ever appears
        ext_dir = repo_dir(spec, repos, workspace)
        if spec.get("path") and (ext_dir is None or not ext_dir.is_dir()):
            return f"no folder {spec['path']} in the repository"
        return ""
    except ValueError as e:
        return str(e)
    except (OSError, subprocess.SubprocessError) as e:
        return f"git: {e}"[:300]


def refused_hint(spec: dict, stderr: str, kind: str = "") -> str:
    """git's bare "403" / "not found" for a GitHub sign-in that cannot see the repository, said as what to do; "" otherwise.
    kind: the sign-in's ("app": a GitHub App, reads where it is installed; "oauth": an OAuth App, which an organization may restrict)."""
    text = (stderr or "").lower()
    if not spec.get("github") or not ("403" in text or "repository not found" in text or "returned error: 404" in text):
        return ""
    owner = spec["url"].rstrip("/").removesuffix(".git").replace(":", "/").split("/")[-2:][0]
    who = f"GitHub @{spec['github'].split('--')[0]} ({spec['github']}{', OAuth App' if kind == 'oauth' else ', GitHub App' if kind == 'app' else ''})"
    if kind == "oauth":
        return (f"{who} cannot read this repository (GitHub refused it): if the account has access, the organization {owner} restricts OAuth Apps ―― "
                f"its owner approves this OAuth App (Settings › Third-party access › OAuth app policy), or use a GitHub App sign-in installed on {owner} for this repository, then Sync")
    return (f"{who} cannot read this repository (GitHub refused it): give the AetherRSI GitHub App access to "
            f"{owner} (github.com/settings/installations, or install it there), or sign in with an account that can, then Sync")


def _sign_in_kind(spec: dict, data_dir: Path | None) -> str:
    """'app' / 'oauth' for a repository on a GitHub sign-in ("" when it cannot be read): what its refusal should say."""
    if not spec.get("github"):
        return ""
    from . import github
    try:
        keys_dir = (data_dir or Path(os.environ.get("AETHER_DATA", "~/.aether-rsi")).expanduser()).resolve() / "keys"
        return github.token_kind(github.load_account(keys_dir, spec["github"]))
    except ValueError:
        return ""


def _git(root: Path, *args, env: dict | None = None, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          env=env or {**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def _last_line(r: subprocess.CompletedProcess, what: str) -> str:
    return (r.stderr.strip() or r.stdout.strip() or f"{what} exited {r.returncode}").splitlines()[-1][:300]


def suggest_commit_message(entries: list[tuple[str, str]]) -> str:
    """Build a concise default commit message from [(kind, rel_path), ...] where kind is 'add' | 'remove' | 'update'."""
    if not entries:
        return ""
    kinds = {k for k, _ in entries}
    verb = "Add" if kinds == {"add"} else ("Remove" if kinds == {"remove"} else "Update")
    paths = [p for _, p in entries]
    if len(paths) == 1:
        msg = f"{verb} {paths[0]}"
        if len(msg) <= 72:
            return msg
        short = f"{verb} {paths[0].rsplit('/', 1)[-1]}"
        return short if len(short) <= 72 else short[:72]
    if len(paths) <= 3:
        msg = f"{verb} {', '.join(paths)}"
        if len(msg) <= 72:
            return msg
    parts_list = [(p.rsplit("/", 1)[0].split("/") if "/" in p else []) for p in paths]
    prefix = parts_list[0]
    for parts in parts_list[1:]:
        n = 0
        while n < len(prefix) and n < len(parts) and prefix[n] == parts[n]:
            n += 1
        prefix = prefix[:n]
    if prefix:
        msg = f"{verb} {'/'.join(prefix)} ({len(paths)} files)"
        if len(msg) <= 72:
            return msg
    names = [p.rsplit("/", 1)[-1] for p in paths]
    if len(paths) <= 3:
        msg = f"{verb} {', '.join(names)}"
        if len(msg) <= 72:
            return msg
    msg = f"{verb} {names[0]}, {names[1]} and {len(paths) - 2} more"
    return msg if len(msg) <= 72 else f"{verb} {len(paths)} files"


def repo_status(spec: dict, repos: Path, workspace: Path | None = None) -> dict:
    """The clone as it is here, without the network: {branch, upstream, ahead, behind, changed: [paths not committed], commit_message}; {} if not cloned."""
    root = repo_root(spec, repos, workspace)
    if not root or not (root / ".git").is_dir():
        return {}
    return clone_status(root)


def clone_status(root: Path) -> dict:
    """repo_status for any clone (the core's own too): {} when git cannot read it."""
    try:
        r = _git(root, "status", "--porcelain=v2", "--branch", "--untracked-files=all", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    if r.returncode:
        return {}
    out = {"branch": "", "upstream": "", "ahead": 0, "behind": 0, "changed": [], "commit_message": ""}
    items: list[tuple[str, str]] = []
    for line in r.stdout.splitlines():
        if line.startswith("# branch.head "):
            out["branch"] = "" if line[14:] == "(detached)" else line[14:]
        elif line.startswith("# branch.upstream "):
            out["upstream"] = line[18:]
        elif line.startswith("# branch.ab "):
            a, b = line[12:].split()
            out["ahead"], out["behind"] = int(a.lstrip("+")), int(b.lstrip("-"))
        elif line[:2] in ("1 ", "2 ", "u ", "? "):
            n = {"1": 8, "2": 9, "u": 10, "?": 1}[line[0]]
            rel = line.split(" ", n)[n].split("\t")[0]
            out["changed"].append(rel)
            if line[0] == "?":
                kind = "add"
            elif line[0] in ("1", "2"):
                xy = line[2:4]
                kind = "add" if "A" in xy and "D" not in xy else ("remove" if "D" in xy and "A" not in xy else "update")
            else:
                kind = "update"
            items.append((kind, rel))
    out["commit_message"] = suggest_commit_message(items)
    if out["upstream"] and not any(line.startswith("# branch.ab ") for line in r.stdout.splitlines()) and out["branch"]:
        n = _git(root, "rev-list", "--count", "HEAD", timeout=10)   # its branch is not in the repository yet (an empty one): all of it is to push
        out["ahead"] = int(n.stdout.strip() or 0) if n.returncode == 0 else 0
    return out


MIRROR_SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".ipynb_checkpoints", ".DS_Store"}


def safe_rel(x: str) -> str:
    """A path relative to a folder ("" is the folder itself); ValueError for one that climbs out."""
    x = (x or "").strip().strip("/")
    if "\\" in x or "\x00" in x or ".." in x.split("/"):
        raise ValueError(f"{x!r}: a folder inside, without ..")
    return x


def mirror_files(src: Path) -> list:
    """The files of a workspace folder that go to its repository: what git would keep there (its .gitignore, when it is a clone of its own),
    never .git, venvs, caches or the app's past data (aether.json history)."""
    try:
        hist = json.loads((src / "aether.json").read_text()).get("history") or []
    except (OSError, ValueError, AttributeError):
        hist = []
    past = [h.strip().strip("/") for h in hist if isinstance(h, str) and h.strip().strip("/")]
    if (src / ".git").exists():
        r = subprocess.run(["git", "-C", str(src), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        names = [n for n in r.stdout.split("\0") if n] if r.returncode == 0 else None
    else:
        names = None
    if names is None:
        names = []
        for root, dirs, fs in os.walk(src):
            dirs[:] = [d for d in dirs if d not in MIRROR_SKIP and not (Path(root) / d / "pyvenv.cfg").exists()]
            names += [str((Path(root) / f).relative_to(src)) for f in fs]
    venvs = {str(c.parent.relative_to(src)) for c in src.glob("*/pyvenv.cfg")}
    out = []
    for n in names:
        parts = n.split("/")
        if any(x in MIRROR_SKIP for x in parts) or parts[0] in venvs or any(n == h or n.startswith(h + "/") for h in past):
            continue
        if (src / n).is_symlink() or (src / n).is_file():
            out.append(n)
    return sorted(set(out))


def mirror_in(src: Path, root: Path, sub: str) -> int:
    """src → <clone>/<sub>: its files copied over; under a sub folder, files the clone keeps there and src has no more go too (at the top
    of the repository nothing is taken away: its own README, LICENSE… stay). → how many files were copied."""
    dest = root / sub if sub else root
    files = mirror_files(src)
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        s, d = src / f, dest / f
        d.parent.mkdir(parents=True, exist_ok=True)
        if d.is_symlink() or (d.exists() and not d.is_dir()):
            d.unlink()
        if s.is_symlink():
            os.symlink(os.readlink(s), d)
        else:
            shutil.copy2(s, d)
    if sub:
        keep = {f"{sub}/{f}" for f in files}
        for t in _git(root, "ls-files", "-z", "--", sub).stdout.split("\0"):
            if t and t not in keep and (root / t).exists():
                (root / t).unlink()
    return len(files)


def mirror_dirty(root: Path, sub: str) -> list:
    """What differs under <clone>/<sub> from its last commit (after mirror_in: what the workspace folder has that is not pushed)."""
    r = _git(root, "status", "--porcelain", "--untracked-files=all", "--", sub or ".")
    return [line[3:] for line in r.stdout.splitlines() if line.strip()]


def mirror_undo(root: Path, sub: str):
    """Put <clone>/<sub> back as its last commit has it (what mirror_in brought in goes; the workspace folder is not touched)."""
    if _git(root, "rev-parse", "--verify", "-q", "HEAD").returncode == 0:
        _git(root, "checkout", "-q", "HEAD", "--", sub or ".")
    _git(root, "clean", "-fdq", "--", sub or ".")


def mirror_out(root: Path, sub: str, src: Path, old: str, new: str) -> int:
    """What a pull changed under <clone>/<sub> (old → new) goes to the workspace folder: added and changed files copied, deleted ones removed.
    Nothing else in the folder is touched. → how many files."""
    pre = f"{sub}/" if sub else ""
    if old:
        r = _git(root, "diff", "--name-status", "--no-renames", "-z", old, new, "--", sub or ".")
        bits = [x for x in r.stdout.split("\0") if x]
        pairs = list(zip(bits[::2], bits[1::2]))
    else:
        r = _git(root, "ls-tree", "-r", "-z", "--name-only", new, "--", sub or ".")
        pairs = [("A", x) for x in r.stdout.split("\0") if x]
    n = 0
    for st, path in pairs:
        if pre and not path.startswith(pre):
            continue
        rel = path[len(pre):]
        if not rel or ".." in rel.split("/"):
            continue
        d = src / rel
        if st.startswith("D"):
            if d.is_file() or d.is_symlink():
                d.unlink()
                n += 1
        else:
            s = root / path
            d.parent.mkdir(parents=True, exist_ok=True)
            if d.is_symlink() or d.is_file():
                d.unlink()
            if s.is_symlink():
                os.symlink(os.readlink(s), d)
            elif s.is_file():
                shutil.copy2(s, d)
            n += 1
    return n


def head_of(root: Path) -> str:
    r = _git(root, "rev-parse", "--verify", "-q", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def fetch_repo(spec: dict, repos: Path, env: dict | None = None, data_dir: Path | None = None, timeout: float = 60, workspace: Path | None = None) -> str:
    """Ask the repository what is new without touching the clone's files (git fetch): repo_status then counts it as behind.
    Returns "" or what went wrong (the token never in it)."""
    root = repo_root(spec, repos, workspace)
    if not root:
        return "choose a workspace folder first"
    if not (root / ".git").is_dir():
        return "not cloned yet"
    try:
        r = _git(root, "fetch", "--quiet", "origin", env=git_env(spec, env or {}, data_dir=data_dir or repos.parent), timeout=timeout)
        return (refused_hint(spec, r.stderr, _sign_in_kind(spec, data_dir or repos.parent)) or _last_line(r, "git fetch")) if r.returncode else ""
    except ValueError as e:
        return str(e)
    except (OSError, subprocess.SubprocessError) as e:
        return f"git: {e}"[:300]


SECRET_FILE = re.compile(r"(^|/)(\.env(\.(?!(example|sample|template)$)[^/]*)?|credentials[^/]*\.json|[^/]*service[-_]?account[^/]*\.json|[^/]*\.(pem|p12|pfx|key|token|gh)|id_(rsa|ed25519|ecdsa|dsa))$", re.I)
"""What Push refuses to send (the person keeps it out with .gitignore): .env files, credentials*.json, service account keys, private keys, tokens."""


def push_repo(spec: dict, repos: Path, env: dict | None = None, message: str = "", data_dir: Path | None = None, timeout: float = 120, workspace: Path | None = None) -> dict:
    """The person's Push: commit what changed in the clone (message, all of it) and push the branch to the repository it came from.
    → {committed, pushed}. ValueError with what went wrong (the token never in it). Write access is GitHub's to grant: a sign-in or token
    that may only read is refused there."""
    root = repo_root(spec, repos, workspace)
    if not root:
        raise ValueError("choose a workspace folder first")
    st = repo_status(spec, repos, workspace=workspace)
    if not st:
        raise ValueError("not cloned yet: Sync first")
    if not st["branch"]:
        raise ValueError("the clone is not on a branch")
    try:
        genv = git_env(spec, env or {}, data_dir=data_dir or repos.parent)
        who = []
        if st["changed"] and _git(root, "config", "user.email").returncode and spec.get("github"):   # no identity on this machine: the GitHub sign-in's
            login = spec["github"].split("--")[0]   # the sign-in's name may carry --oauth / --host: a GitHub login has no "--"
            who = ["-c", f"user.name={login}", "-c", f"user.email={login}@users.noreply.github.com"]
        committed = commit_all(root, st["changed"], message, who)
        ahead = repo_status(spec, repos, workspace=workspace).get("ahead", 0) if st["upstream"] else 1
        if not ahead:
            return {"committed": committed, "pushed": 0}
        target = st["upstream"].split("/", 1)[1] if "/" in st["upstream"] else st["branch"]
        r = _git(root, "push", "origin", f"HEAD:refs/heads/{target}", env=genv, timeout=timeout)
        if r.returncode:
            text = (r.stderr + r.stdout).lower()
            if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
                raise ValueError("the repository has newer commits: Sync first, then Push")
            if "403" in text or "denied" in text or "not allowed" in text or "write access" in text:
                raise ValueError("this sign-in may only read the repository: GitHub refused the push")
            raise ValueError(_last_line(r, "git push"))
        _git(root, "update-ref", f"refs/remotes/origin/{target}", "HEAD")   # what the repository has now: the next count of commits not pushed starts here
        return {"committed": committed, "pushed": ahead}
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"git: {e}"[:300])


def commit_all(root: Path, changed: list, message: str, who: list | None = None) -> int:
    """Push's first half: commit everything that changed in the clone (message) → how many files; 0 when nothing changed.
    ValueError for no message, a file that looks like a secret (nothing stays staged) or git's refusal."""
    if not changed:
        return 0
    msg = message.strip()
    if not msg:
        raise ValueError(f"{len(changed)} changed file(s): give a commit message")
    r = _git(root, "add", "-A")
    if r.returncode:
        raise ValueError(_last_line(r, "git add"))
    leaks = [f for f in _git(root, "diff", "--cached", "--name-only", "-z").stdout.split("\0") if f and SECRET_FILE.search(f)]
    if leaks:
        _git(root, "reset", "-q")   # nothing staged stays behind: the person decides (.gitignore, or take the file out)
        raise ValueError(f"not pushed: {', '.join(leaks[:5])} looks like a secret (keys, .env, credentials): put it in .gitignore or take it out, then Push")
    r = _git(root, *(who or []), "commit", "-q", "-m", msg[:2000])
    if r.returncode:
        raise ValueError(_last_line(r, "git commit"))
    return len(changed)


def env_of(x, where: str, bad: list) -> dict:
    if x is None:
        return {}
    if not isinstance(x, dict) or not all(isinstance(k, str) and ENV_NAME.fullmatch(k) and isinstance(v, str) for k, v in x.items()):
        bad.append(f'{where} must be {{"NAME": "value"}} (strings)')
        return {}
    taken = sorted(set(x) & RESERVED_ENV)
    if taken:
        bad.append(f"{where}: {', '.join(taken)} belong to the core")
    return {k: v for k, v in x.items() if k not in RESERVED_ENV}


BADGE_ICON = re.compile(r"[A-Z][A-Za-z0-9]{1,40}")   # a Material icon's name (mui.com/material-ui/material-icons), as the shell's icons.js keys them


def badge_of(o: dict) -> dict:
    """{icon} or {mark} of a variant or an axis option: what Send shows beside the agent's logo so the pick reads without words.
    icon: a Material icon's name ("Speed"); mark: up to 2 characters where no icon fits (a chemical symbol, "Ne"). Anything else is left out."""
    if isinstance(o.get("icon"), str) and BADGE_ICON.fullmatch(o["icon"]):
        return {"icon": o["icon"]}
    if isinstance(o.get("mark"), str) and 0 < len(o["mark"].strip()) <= 2:
        return {"mark": o["mark"].strip()}
    return {}


def variants_of(x, where: str, bad: list) -> list:
    """[{id, label, env, default?, icon? | mark?}]: one agent, several settings (a model each, say). The person picks one under Send ▾.
    default: true on one of them = what runs when nothing is picked (Send ▾ then shows no "Default" row of its own)."""
    out, seen = [], set()
    for v in x if isinstance(x, list) else ([] if x is None else [None]):
        if not (isinstance(v, dict) and isinstance(v.get("id"), str) and VARIANT_ID.fullmatch(v["id"]) and v["id"] not in seen):
            bad.append(f'{where}: each must be {{"id": "a-z0-9._-", "label": "…", "env": {{…}}}} with an id of its own')
            continue
        seen.add(v["id"])
        out.append({"id": v["id"], "label": str(v.get("label") or v["id"])[:60], "env": env_of(v.get("env"), f"{where}.{v['id']}.env", bad), **badge_of(v),
                    **({"default": True} if v.get("default") is True and not any(o.get("default") for o in out) else {})})
    return out


AXIS_OPT = re.compile(r"[a-z0-9][a-z0-9-]{0,19}")   # no "." in an option: the variant's id joins one option per axis with "."


def axes_of(x, bad: list) -> tuple:
    """(axes, variants). Several choices crossed (a model × an effort, say): [{"id", "label", "options": [{"id", "label", "env"}], "default"?: option id}].
    Every combination becomes a variant (id "opt1.opt2", label "Opt1 · Opt2", the options' env merged in axis order, the axes' defaults = the default
    variant); Send ▾ shows one list per axis. axes: [{id, label, options: [{id, label, icon? | mark?}]}] for the shell."""
    axes, combos = [], [("", "", {}, True)]
    for k, a in enumerate(x if isinstance(x, list) else [None]):
        opts = a.get("options") if isinstance(a, dict) else None
        if not (isinstance(a, dict) and isinstance(a.get("id"), str) and AXIS_OPT.fullmatch(a["id"]) and isinstance(opts, list) and opts
                and all(isinstance(o, dict) and isinstance(o.get("id"), str) and AXIS_OPT.fullmatch(o["id"]) for o in opts)
                and len({o["id"] for o in opts}) == len(opts)):
            bad.append(f'axes[{k}] must be {{"id": "a-z0-9-", "label": "…", "options": [{{"id": "a-z0-9-", "label": "…", "env": {{…}}}}, …], "default"?: "<option id>"}}')
            return [], []
        dflt = a["default"] if a.get("default") in {o["id"] for o in opts} else opts[0]["id"]
        clean = [{"id": o["id"], "label": str(o.get("label") or o["id"])[:30], "env": env_of(o.get("env"), f"axes.{a['id']}.{o['id']}.env", bad), **badge_of(o)} for o in opts]
        axes.append({"id": a["id"], "label": str(a.get("label") or a["id"])[:30], "options": [{k: v for k, v in o.items() if k != "env"} for o in clean]})
        combos = [(f"{i}.{o['id']}" if i else o["id"], f"{lb} · {o['label']}" if lb else o["label"], {**env, **o["env"]}, d and o["id"] == dflt)
                  for i, lb, env, d in combos for o in clean]
    if len(combos) > 200:
        bad.append(f"axes: {len(combos)} combinations (up to 200)")
        return [], []
    return axes, [{"id": i, "label": lb[:60], "env": env, **({"default": True} if d else {})} for i, lb, env, d in combos if len(i) <= 40]


def parse(raw, data_dir: Path | None = None, workspace: Path | None = None) -> tuple:
    """(settings, errors). settings = {"extensions": [Path], "repos": [spec], "agents": {id: {off, env, variants}}, "previews": {id: {off}}, "github": {client_id?, host?}, "env": {str: str}, …}."""
    out, bad = {"extensions": [], "repos": [], "agents": {}, "previews": {}, "github": {}, "env": {}, "hosts": [], "allow_remote": False}, []
    if not isinstance(raw, dict):
        return out, ["must be a JSON object"]
    if "allow_remote" in raw:
        if isinstance(raw["allow_remote"], bool):
            out["allow_remote"] = raw["allow_remote"]
        else:
            bad.append("allow_remote must be true or false")
    hosts = raw.get("hosts", [])
    for h in hosts if isinstance(hosts, list) else [hosts]:
        if isinstance(h, str) and h.strip() and not any(c in h for c in "/: "):
            out["hosts"].append(h.strip().lower())
        else:
            bad.append(f"hosts: {h!r} is not a host name (no scheme, port or path)")
    ext = raw.get("extensions", [])
    repos = (data_dir or Path(os.environ.get("AETHER_DATA", "~/.aether-rsi")).expanduser()).resolve() / "repos"
    for e in ext if isinstance(ext, list) else [ext]:
        if isinstance(e, dict) and "writable" in e and not isinstance(e["writable"], bool):
            bad.append("extensions: writable must be true or false")
            continue
        if isinstance(e, dict) and e.get("folder") is not None and not (e.get("writable") is True and isinstance(e["folder"], str) and e["folder"].strip()
                                                                       and not e["folder"].strip().startswith("/") and ".." not in e["folder"].split("/")):
            bad.append(f"extensions: folder {e.get('folder')!r} is a folder of the workspace (relative), for a writable repository")
            continue
        r = repo_spec(e)
        if r:   # a Git repository: read where it is cloned. Cloning and pulling happen beside the requests (Core.sync_repos), never in them
            out["repos"].append(r)
            root = repo_root(r, repos, workspace)
            if root and (root / ".git").is_dir():
                d = repo_dir(r, repos, workspace)
                if d and d.is_dir():
                    out["extensions"].append(d)
                else:
                    bad.append(f"extensions: no folder {r.get('path')} in {r['url']}")
            continue
        p = Path(e).expanduser() if isinstance(e, str) else None
        if p is None or not p.is_absolute():
            bad.append(f"extensions: {e!r} is not an absolute path or a Git repository URL")
        elif not p.is_dir():
            bad.append(f"extensions: no such folder {p}")
        else:
            out["extensions"].append(p.resolve())
    for kind in ("agents", "previews"):   # per extension, on this machine: {"<id>": {"off"?: true, "env"?: {…}, "variants"?: […]}} (env and variants: agents only)
        x = raw.get(kind, {})
        if not isinstance(x, dict) or not all(isinstance(k, str) and isinstance(v, dict) for k, v in x.items()):
            bad.append(f'{kind} must be {{"<id>": {{…}}}}')
            continue
        for k, v in x.items():
            o = {"off": v.get("off") is True}
            if kind == "agents":
                o |= {"env": env_of(v.get("env"), f"agents.{k}.env", bad), "variants": variants_of(v.get("variants"), f"agents.{k}.variants", bad)}
            out[kind][k] = o
    gh = raw.get("github")
    if gh is not None:
        if not isinstance(gh, dict):
            bad.append("github must be an object")
        else:
            for k in ("client_id", "host"):
                if k in gh and gh[k] is not None:
                    if isinstance(gh[k], str):
                        out["github"][k] = gh[k].strip()
                    else:
                        bad.append(f"github.{k} must be a string")
    v = raw.get("vertex")
    if v is not None:
        if not isinstance(v, dict):
            bad.append("vertex must be an object")
        else:
            for k, names in VERTEX_ENV.items():
                if k not in v:
                    continue
                val = v[k]
                if not isinstance(val, str) or not val.strip():
                    bad.append(f"vertex.{k} must be a string")
                    continue
                if k == "credentials":
                    val = str(Path(val).expanduser())
                    if not Path(val).is_file():
                        bad.append(f"vertex.credentials: no such file {val}")
                        continue
                out["env"].update(dict.fromkeys(names, val))
            out["env"].update(VERTEX_ON)
    h = raw.get("hold")
    if h is not None:   # 🔒 hold: while this file exists the core takes no new work and the shell says why (spec/custom.md §6.1)
        cmd = lambda x: isinstance(x, list) and x and all(isinstance(a, str) and a for a in x)
        absolute = lambda x: isinstance(x, str) and Path(x).expanduser().is_absolute()
        if not isinstance(h, dict) or not absolute(h.get("file")) or ("progress" in h and not absolute(h["progress"])):
            bad.append("hold must be {\"file\": \"/abs/path\", \"take\"?: [argv], \"force\"?: [argv], \"check\"?: [argv], \"log\"?: \"/abs/path\", \"progress\"?: \"/abs/path\"}")
        elif any(k in h and not cmd(h[k]) for k in ("take", "force", "check")):
            bad.append("hold.take, hold.force and hold.check must be a command as a list of strings")
        else:
            out["hold"] = {"file": str(Path(h["file"]).expanduser()), "take": h.get("take") or [], "force": h.get("force") or [], "check": h.get("check") or [],
                           "log": str(Path(h.get("log") or "/tmp/aether-hold-take.log").expanduser()),
                           "progress": str(Path(h["progress"]).expanduser()) if h.get("progress") else None}
    env = raw.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in env.items()):
        bad.append('env must be {"NAME": "value"} (strings)')
    else:
        out["env"].update(env)
    return out, bad


class Settings:
    def __init__(self, path: Path, data_dir: Path | None = None, workspace: Path | None = None):
        self.path = Path(path)
        self.data_dir = Path(data_dir) if data_dir else None
        self.workspace = Path(workspace) if workspace else None
        self._at, self._val = None, (parse({})[0], [])

    def invalidate(self):
        """Read the file again next time (a repository was cloned: its folder exists now)."""
        self._at = None

    def get(self) -> tuple:
        """(settings, errors), re-read when the file or workspace changes. No file: empty settings, no errors."""
        try:
            mtime = self.path.stat().st_mtime_ns
        except OSError:
            mtime = 0
        at = (mtime, str(self.workspace or ""))
        if at != self._at:
            self._at, (val, bad) = at, (parse({})[0], [])
            if mtime:
                try:
                    val, bad = parse(json.loads(self.path.read_text()), data_dir=self.data_dir, workspace=self.workspace)
                except (OSError, ValueError) as e:
                    bad = [f"cannot read: {e}"]
            self._val = (val, [f"{self.path.name}: {b}" for b in bad])
        return self._val
