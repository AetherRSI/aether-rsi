"""GitHub OAuth Device Flow and per-account token store for private extension repositories.

Standard library only (no client_secret needed): works with both GitHub Apps (expiring user tokens + refresh_token)
and OAuth Apps, locally or behind a reverse proxy. Tokens stay in <data>/keys/<slug>.gh (0600, protected by deny/AETHER_SECRETS)
and are never returned to the shell or agents.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BUILTIN_CLIENT_ID = "Iv23lieqgjydeNtNVdhy"   # the AetherRSI GitHub App on github.com (Contents read/write, only where installed) (a public id, no secret); AETHER_GITHUB_CLIENT_ID or ⚙ App settings replace it
DEFAULT_CLIENT_ID = os.environ.get("AETHER_GITHUB_CLIENT_ID", "").strip() or BUILTIN_CLIENT_ID
FLOW_TTL = 900
HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
CLIENT_ID_RE = re.compile(r"[A-Za-z0-9_.-]{6,80}")
SLUG_RE = re.compile(r"[\w.-]{1,60}")
_REFRESH_LOCK = threading.Lock()


def clean_host(host: str | None) -> str:
    h = (host or "github.com").strip().lower()
    if h.startswith(("https://", "http://")):
        h = urllib.parse.urlparse(h).netloc
    h = h.split(":", 1)[0].strip("/")
    if not HOST_RE.fullmatch(h):
        raise ValueError("invalid GitHub host name")
    return h


def web_base(host: str = "github.com") -> str:
    override = os.environ.get("AETHER_GITHUB_URL", "").strip().rstrip("/")
    return override or f"https://{clean_host(host)}"


def api_base(host: str = "github.com") -> str:
    override = os.environ.get("AETHER_GITHUB_API_URL", "").strip().rstrip("/")
    if override:
        return override
    h = clean_host(host)
    return "https://api.github.com" if h == "github.com" else f"https://{h}/api/v3"


def account_slug(login: str, host: str = "github.com") -> str:
    h = clean_host(host)
    raw = login.strip().lower() if h == "github.com" else f"{login.strip().lower()}--{h}"
    slug = re.sub(r"[^A-Za-z0-9_.-]", "_", raw)[:60].strip("._-")
    if not slug or not SLUG_RE.fullmatch(slug):
        raise ValueError("invalid GitHub account name")
    return slug


def _post_json(url: str, data: dict, timeout: float = 15) -> dict:
    body = urllib.parse.urlencode({k: v for k, v in data.items() if v is not None and v != ""}).encode()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "AetherRSI",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(raw or "{}")
        except ValueError:
            j = {}
        msg = j.get("error_description") or j.get("error") or j.get("message") or raw[:200] or f"HTTP {e.code}"
        raise ValueError(f"GitHub ({e.code}): {msg}") from e
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot reach GitHub: {e}") from e


def _get_json(url: str, token: str, timeout: float = 15):
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "AetherRSI",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(raw or "{}")
        except ValueError:
            j = {}
        msg = j.get("message") or raw[:200] or f"HTTP {e.code}"
        raise ValueError(f"GitHub API ({e.code}): {msg}") from e
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot reach GitHub API: {e}") from e


def start_device_flow(client_id: str, host: str = "github.com", scope: str | None = None) -> dict:
    """Begin GitHub OAuth Device Flow -> {flow, device_code, user_code, verification_uri, expires_at, interval, client_id, host}."""
    cid = (client_id or DEFAULT_CLIENT_ID).strip()
    if not cid:
        raise ValueError("enter a GitHub App or OAuth App Client ID first (or set AETHER_GITHUB_CLIENT_ID)")
    if not CLIENT_ID_RE.fullmatch(cid):
        raise ValueError("Client ID must be 6-80 letters, digits, _, . or -")
    h = clean_host(host)
    if h != "github.com" and cid == BUILTIN_CLIENT_ID:
        raise ValueError(f"the built-in Client ID is for github.com: enter the Client ID of an App on {h}")
    s = (scope or "").strip()
    if not s or s == "auto":
        effective_scope = "" if cid.startswith("Iv") else "repo read:user"
    else:
        effective_scope = s
    payload = {"client_id": cid}
    if effective_scope:
        payload["scope"] = effective_scope
    r = _post_json(f"{web_base(h)}/login/device/code", payload)
    if r.get("error"):
        raise ValueError(r.get("error_description") or r["error"])
    dc, uc, uri = r.get("device_code"), r.get("user_code"), r.get("verification_uri")
    if not (dc and uc and uri):
        raise ValueError("GitHub did not return a device code (check that Device Flow is enabled on the App)")
    ttl = max(60, int(r.get("expires_in") or FLOW_TTL))
    return {
        "flow": secrets.token_urlsafe(16),
        "device_code": str(dc),
        "user_code": str(uc),
        "verification_uri": str(uri),
        "expires_at": time.time() + ttl,
        "interval": max(2, int(r.get("interval") or 5)),
        "client_id": cid,
        "host": h,
    }


def poll_device_flow(flow: dict) -> dict:
    """Poll once -> {"status": "pending"|"slow_down"|"error"|"ok", ...}. On ok includes full token record."""
    if time.time() >= flow["expires_at"]:
        return {"status": "error", "error": "the code expired: start again"}
    r = _post_json(
        f"{web_base(flow['host'])}/login/oauth/access_token",
        {
            "client_id": flow["client_id"],
            "device_code": flow["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
    )
    err = r.get("error")
    if err == "authorization_pending":
        return {"status": "pending", "interval": flow["interval"]}
    if err == "slow_down":
        flow["interval"] = max(flow["interval"] + 5, int(r.get("interval") or 0))
        return {"status": "slow_down", "interval": flow["interval"]}
    if err:
        return {"status": "error", "error": str(r.get("error_description") or err)}
    tok = r.get("access_token")
    if not tok:
        return {"status": "error", "error": "GitHub did not return an access token"}
    user = _get_json(f"{api_base(flow['host'])}/user", tok)
    login = str(user.get("login") or "").strip()
    if not login:
        raise ValueError("could not read the GitHub account name")
    now = time.time()
    rec = {
        "login": login,
        "name": str(user.get("name") or "")[:80],
        "host": flow["host"],
        "client_id": flow["client_id"],
        "access_token": tok,
        "refresh_token": str(r.get("refresh_token") or ""),
        "expires_at": now + int(r["expires_in"]) if r.get("expires_in") else 0,
        "refresh_expires_at": now + int(r["refresh_token_expires_in"]) if r.get("refresh_token_expires_in") else 0,
        "scope": str(r.get("scope") or ""),
        "updated_at": now,
    }
    rec["id"] = account_slug(login, flow["host"])
    return {"status": "ok", "record": rec}


def _account_path(keys_dir: Path, account: str) -> Path:
    name = re.sub(r"\.gh$", "", Path(str(account or "")).name)
    if not SLUG_RE.fullmatch(name):
        raise ValueError("invalid GitHub account id")
    return keys_dir / f"{name}.gh"


def save_account(keys_dir: Path, rec: dict) -> dict:
    keys_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(keys_dir, 0o700)
    slug = rec.get("id") or account_slug(rec["login"], rec.get("host") or "github.com")
    f = keys_dir / f"{slug}.gh"
    tmp = keys_dir / f".{slug}.gh.tmp"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({**rec, "id": slug}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    tmp.replace(f)
    return public_info({**rec, "id": slug})


def account_slot(keys_dir: Path, rec: dict) -> str:
    """Where a new sign-in is kept: <login> as before, unless that one holds the other kind (a GitHub App's beside an OAuth App's, or the
    other way round) ―― then <login>--oauth / <login>--app, so one person may keep both: a repository names the one it uses."""
    base = account_slug(rec["login"], rec.get("host") or "github.com")
    kind = token_kind(rec)
    own = f"{base}--{kind}"
    if _account_path(keys_dir, own).is_file():
        return own
    try:
        held = token_kind(load_account(keys_dir, base))
    except ValueError:
        return base   # nothing there yet
    return base if held == kind else own


def remove_account(keys_dir: Path, account: str) -> bool:
    p = _account_path(keys_dir, account)
    if p.is_file():
        p.unlink()
        return True
    return False


def token_kind(rec: dict) -> str:
    """'app' for a GitHub App user token (ghu_), 'oauth' otherwise. OAuth Apps may also issue expiring tokens with a refresh_token."""
    tok = str(rec.get("access_token") or "")
    if tok:
        return "app" if tok.startswith("ghu_") else "oauth"
    return "app" if str(rec.get("client_id") or "").startswith("Iv") else "oauth"


def public_info(rec: dict) -> dict:
    """Metadata safe to send to the browser (never includes access_token or refresh_token)."""
    exp = float(rec.get("expires_at") or 0)
    return {
        "id": rec.get("id") or "",
        "login": rec.get("login") or "",
        "name": rec.get("name") or "",
        "host": rec.get("host") or "github.com",
        "client_id": rec.get("client_id") or "",
        "scope": rec.get("scope") or "",
        "expires_at": exp,
        "has_refresh": bool(rec.get("refresh_token")),
        "kind": token_kind(rec),
        "updated_at": float(rec.get("updated_at") or 0),
    }


def load_account(keys_dir: Path, account: str) -> dict:
    p = _account_path(keys_dir, account)
    if not p.is_file():
        raise ValueError(f"GitHub account {account!r} is not signed in")
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot read GitHub sign-in for {account!r}: {e}") from e
    if not isinstance(rec, dict) or not rec.get("access_token"):
        raise ValueError(f"GitHub sign-in for {account!r} is incomplete: sign in again")
    return rec


def list_accounts(keys_dir: Path) -> list:
    if not keys_dir.is_dir():
        return []
    out = []
    for p in sorted(keys_dir.glob("*.gh")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("login"):
            out.append(public_info({**rec, "id": rec.get("id") or p.stem}))
    return out


def has_account(keys_dir: Path, account: str) -> bool:
    try:
        return _account_path(keys_dir, account).is_file()
    except ValueError:
        return False


def get_token(keys_dir: Path, account: str) -> str:
    """Return a valid access_token for `account`, refreshing an expired GitHub App token automatically."""
    with _REFRESH_LOCK:
        rec = load_account(keys_dir, account)
        exp = float(rec.get("expires_at") or 0)
        if exp and time.time() >= exp - 60:
            rtok, cid = rec.get("refresh_token") or "", rec.get("client_id") or DEFAULT_CLIENT_ID
            if not (rtok and cid):
                raise ValueError(f"GitHub sign-in expired for {rec.get('login') or account}: sign in again in ⚙ Settings")
            host = rec.get("host") or "github.com"
            r = _post_json(
                f"{web_base(host)}/login/oauth/access_token",
                {"client_id": cid, "grant_type": "refresh_token", "refresh_token": rtok},
            )
            if r.get("error") or not r.get("access_token"):
                msg = r.get("error_description") or r.get("error") or "token refresh failed"
                raise ValueError(f"GitHub sign-in expired for {rec.get('login') or account} ({msg}): sign in again in ⚙ Settings")
            now = time.time()
            rec["access_token"] = r["access_token"]
            if r.get("refresh_token"):
                rec["refresh_token"] = r["refresh_token"]
            rec["expires_at"] = now + int(r["expires_in"]) if r.get("expires_in") else 0
            if r.get("refresh_token_expires_in"):
                rec["refresh_expires_at"] = now + int(r["refresh_token_expires_in"])
            rec["updated_at"] = now
            save_account(keys_dir, rec)
        return rec["access_token"]


def list_repos(keys_dir: Path, account: str) -> list:
    """Repositories the signed-in account (and GitHub App, if scoped) can see."""
    rec = load_account(keys_dir, account)
    tok = get_token(keys_dir, account)
    host = rec.get("host") or "github.com"
    items = _get_json(f"{api_base(host)}/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member", tok)
    if not isinstance(items, list):
        return []
    out = []
    for x in items:
        if not isinstance(x, dict) or not x.get("clone_url"):
            continue
        out.append({
            "full_name": str(x.get("full_name") or ""),
            "clone_url": str(x.get("clone_url") or ""),
            "default_branch": str(x.get("default_branch") or ""),
            "private": bool(x.get("private")),
            "empty": x.get("size") == 0,   # nothing pushed yet (or next to nothing): offered first for a folder to go into
        })
    return out


REPO_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")


def create_repo(keys_dir: Path, account: str, name: str, private: bool = True, owner: str = "", description: str = "") -> dict:
    """A new, empty repository for the signed-in account (owner: an organization instead) → {full_name, clone_url, html_url, default_branch, private}.
    A GitHub App's user token needs the App's Administration (write) permission; an OAuth App's needs the repo scope."""
    name, owner = (name or "").strip(), (owner or "").strip()
    if not REPO_NAME_RE.fullmatch(name) or name in (".", ".."):
        raise ValueError("the repository's name: letters, digits, . _ - (up to 100)")
    if owner and not re.fullmatch(r"[A-Za-z0-9-]{1,39}", owner):
        raise ValueError("the owner: a GitHub user or organization name")
    rec = load_account(keys_dir, account)
    tok = get_token(keys_dir, account)
    host = rec.get("host") or "github.com"
    login = str(rec.get("login") or account)
    url = f"{api_base(host)}/user/repos" if not owner or owner.lower() == login.lower() else f"{api_base(host)}/orgs/{owner}/repos"
    body = json.dumps({"name": name, "private": bool(private), "auto_init": False, **({"description": description[:300]} if description else {})}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": "AetherRSI"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            x = json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(raw or "{}")
        except ValueError:
            j = {}
        msg = str(j.get("message") or raw[:200] or f"HTTP {e.code}")
        errs = " ".join(str(d.get("message") or d.get("code") or "") for d in j.get("errors") or [] if isinstance(d, dict))
        if e.code == 422 and "already exists" in (msg + errs).lower():
            raise ValueError(f"{owner or login}/{name} already exists on GitHub: add it with its URL instead") from e
        if e.code in (403, 404):
            how = ("give the AetherRSI GitHub App the Administration (write) permission and install it on "
                   f"{owner or login} with All repositories, then sign in again" if token_kind(rec) == "app"
                   else "sign in with an OAuth App that asks for the repo scope" + (f" (and that {owner} allows)" if owner else ""))
            raise ValueError(f"GitHub refused to create a repository for @{login} ({e.code}: {msg}): {how}") from e
        raise ValueError(f"GitHub API ({e.code}): {msg}{' ' + errs if errs else ''}") from e
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot reach GitHub API: {e}") from e
    if not isinstance(x, dict) or not x.get("clone_url"):
        raise ValueError("GitHub answered without the new repository's URL")
    return {"full_name": str(x.get("full_name") or f"{owner or login}/{name}"), "clone_url": str(x["clone_url"]),
            "html_url": str(x.get("html_url") or ""), "default_branch": str(x.get("default_branch") or "main"), "private": bool(x.get("private"))}
