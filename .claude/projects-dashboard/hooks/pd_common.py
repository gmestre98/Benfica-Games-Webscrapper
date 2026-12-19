"""Shared helpers for the projects-dashboard agent hooks.

Standard library only, so the hooks run in any Claude Code session with Python 3.9+.
Every network call goes through urllib, which honours HTTPS_PROXY in cloud sessions.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo

    LISBON = ZoneInfo("Europe/Lisbon")
except Exception:  # pragma: no cover - very old Python or no tzdata
    LISBON = timezone.utc

KIT_DIR = Path(__file__).resolve().parent.parent  # .claude/projects-dashboard
# The proxy of cloud sessions puts backticks around a bare session link, which can leave one
# before `-->`. Markers therefore store only the session's id, and damaged ones are still read.
MARKER_RE = re.compile(r"<!-- projects-dashboard: (\{(?:(?!-->).)*\})[ `]*-->", re.S)
SESSION_RE = re.compile(r"(?:https://claude\.ai/code/)?(session_[A-Za-z0-9_-]+)")
SESSION_URL = "https://claude.ai/code/"
STATUS_PREFIX = "status:"
RUN_PREFIX = "run:"  # older per-project form
RUN_LABEL = "run"
API = "https://api.github.com"


# --- config and state -------------------------------------------------------


def load_config() -> dict[str, Any]:
    path = KIT_DIR / "config.json"
    cfg: dict[str, Any] = json.loads(path.read_text()) if path.exists() else {}
    cfg.setdefault("inbox", "gmestre98/projects-inbox")
    cfg.setdefault("project", project_dir().name.lower())
    cfg.setdefault("pushOnShipped", True)
    return cfg


def project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def state_dir() -> Path:
    d = KIT_DIR / ".state"
    d.mkdir(parents=True, exist_ok=True)
    return d


def current_session_id() -> str | None:
    sid = os.environ.get("PD_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if sid:
        return sid
    cur = state_dir() / "current"
    return cur.read_text().strip() if cur.exists() else None


def load_state(sid: str) -> dict[str, Any]:
    path = state_dir() / f"{_safe(sid)}.json"
    return json.loads(path.read_text()) if path.exists() else {"session": sid}


def save_state(sid: str, st: dict[str, Any]) -> None:
    path = state_dir() / f"{_safe(sid)}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    tmp.replace(path)


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s)


def mark_guard(sid: str) -> None:
    """Leaves proof that the guard hook is running in this session; `claim` requires it."""
    (state_dir() / f"{_safe(sid)}.guard").touch()


def guard_active(sid: str) -> bool:
    return (state_dir() / f"{_safe(sid)}.guard").exists()


def log_error(msg: str) -> None:
    with open(state_dir() / "errors.log", "a") as f:
        f.write(f"{now_iso()} {msg}\n")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def session_link() -> str | None:
    rid = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID")
    if not rid:
        return None
    if rid.startswith("cse_"):
        rid = "session_" + rid[len("cse_") :]
    return SESSION_URL + rid


def current_branch() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project_dir(),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip() or None
    except Exception:
        return None


# --- issue body marker ------------------------------------------------------


def read_marker(body: str | None) -> dict[str, Any]:
    """Everything the issue's markers say; the latest one wins."""
    out: dict[str, Any] = {}
    for m in MARKER_RE.finditer(body or ""):
        try:
            out.update(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    found = SESSION_RE.search(out.get("session") or "")
    if found:
        out["session"] = SESSION_URL + found.group(1)
    return out


def write_marker(body: str | None, data: dict[str, Any]) -> str:
    found = SESSION_RE.search(data.get("session") or "")
    if found:
        data = {**data, "session": found.group(1)}
    block = f"<!-- projects-dashboard: {json.dumps(data, separators=(',', ':'))} -->"
    return (MARKER_RE.sub("", body or "").rstrip() + "\n\n" + block).lstrip()


# --- GitHub -----------------------------------------------------------------


class GitHubError(RuntimeError):
    pass


class GitHub:
    def __init__(self, token: str, repo: str):
        self.token = token
        self.repo = repo

    @classmethod
    def from_env(cls, cfg: dict[str, Any]) -> "GitHub":
        """INBOX_TOKEN when set; otherwise the session's own GitHub access through `gh`,
        which works in cloud sessions that have the inbox repo attached (runner sessions)."""
        token = os.environ.get("INBOX_TOKEN")
        if not token and not _gh_available():
            raise GitHubError("No INBOX_TOKEN and no gh CLI in this environment")
        return cls(token or "", cfg["inbox"])

    def req(self, method: str, path: str, body: Any = None) -> Any:
        if not self.token:
            return _gh_api(method, path, body)
        url = path if path.startswith("http") else API + path
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "projects-dashboard-hooks",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise GitHubError(f"{method} {path}: {e.code} {e.read()[:300]!r}") from e
        return json.loads(raw) if raw else None

    # issues
    def issue(self, n: int) -> dict[str, Any]:
        return self.req("GET", f"/repos/{self.repo}/issues/{n}")

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        return self.req(
            "POST", f"/repos/{self.repo}/issues", {"title": title, "body": body, "labels": labels}
        )

    def update_issue(self, n: int, **fields: Any) -> dict[str, Any]:
        return self.req("PATCH", f"/repos/{self.repo}/issues/{n}", fields)

    def comment(self, n: int, body: str) -> None:
        self.req("POST", f"/repos/{self.repo}/issues/{n}/comments", {"body": body})

    def comments(self, n: int, last: int = 10) -> list[dict[str, Any]]:
        items = self.req("GET", f"/repos/{self.repo}/issues/{n}/comments?per_page=100") or []
        return items[-last:]

    def list_issues(self, labels: str, since: str | None = None, state: str = "all") -> list[dict]:
        q = {"labels": labels, "state": state, "per_page": "100"}
        if since:
            q["since"] = since
        return self.req("GET", f"/repos/{self.repo}/issues?{urllib.parse.urlencode(q)}") or []

    def file_json(self, path: str) -> Any:
        try:
            meta = self.req("GET", f"/repos/{self.repo}/contents/{path}")
        except GitHubError:
            return None
        return json.loads(base64.b64decode(meta["content"]).decode())

    def set_status(self, n: int, status: str | None, extra_labels: list[str] = ()) -> None:
        """Replace every status:* and run label on the issue with `status`."""
        current = [l["name"] for l in self.issue(n).get("labels", [])]
        keep = [l for l in current if l != RUN_LABEL and not l.startswith((STATUS_PREFIX, RUN_PREFIX))]
        new = keep + ([status] if status else []) + [l for l in extra_labels if l not in keep]
        self.update_issue(n, labels=new)

    def release_next(self, project: str) -> int | None:
        """Gives the runner the project's oldest queued prompt, unless the project is busy."""
        waiting = []
        for i in self.list_issues(f"project:{project}", state="open"):
            names = [l["name"] for l in i.get("labels", [])]
            if RUN_LABEL in names or "status:working" in names:
                return None
            if "kind:prompt" in names and "status:needs-you" in names:
                return None
            if "status:queued" in names:
                waiting.append(i["number"])
        if not waiting:
            return None
        n = min(waiting)
        self.set_status(n, RUN_LABEL)
        return n

    def update_marker(self, n: int, patch: dict[str, Any]) -> None:
        issue = self.issue(n)
        data = read_marker(issue.get("body"))
        data.update(patch)
        self.update_issue(n, body=write_marker(issue.get("body"), data))


def _gh_available() -> bool:
    try:
        return subprocess.run(["gh", "--version"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def _gh_api(method: str, path: str, body: Any = None) -> Any:
    """REST call through the gh CLI (the cloud GitHub proxy supplies the credential)."""
    args = ["gh", "api", "-X", method, path.replace(API, ""), "-H", "Accept: application/vnd.github+json"]
    if body is not None:
        args += ["--input", "-"]
    out = subprocess.run(
        args,
        input=json.dumps(body).encode() if body is not None else None,
        capture_output=True,
        timeout=30,
    )
    if out.returncode != 0:
        raise GitHubError(f"gh api {method} {path}: {out.stderr.decode(errors='replace')[:300]}")
    return json.loads(out.stdout) if out.stdout.strip() else None


# --- push through Firebase Cloud Messaging -------------------------------------


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _fcm_access_token(sa: dict[str, Any]) -> str:
    """Service-account JWT, signed with the openssl CLI (no third-party packages)."""
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64url(
        json.dumps(
            {
                "iss": sa["client_email"],
                "scope": "https://www.googleapis.com/auth/firebase.messaging",
                "aud": "https://oauth2.googleapis.com/token",
                "iat": now,
                "exp": now + 3600,
            }
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode()
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as kf:
        os.chmod(kf.name, 0o600)
        kf.write(sa["private_key"])
        key_path = kf.name
    try:
        sig = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key_path],
            input=signing_input,
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout
    finally:
        os.unlink(key_path)
    jwt = f"{header}.{claims}.{_b64url(sig)}"
    data = urllib.parse.urlencode(
        {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}
    ).encode()
    with urllib.request.urlopen(
        urllib.request.Request("https://oauth2.googleapis.com/token", data=data), timeout=20
    ) as resp:
        return json.loads(resp.read())["access_token"]


def send_push(title: str, body: str, link: str | None = None, kind: str = "info") -> bool:
    """Send a push to the dashboard app. Returns False (and does nothing) when not configured."""
    raw = os.environ.get("PD_FCM_SERVICE_ACCOUNT")
    topic = os.environ.get("PD_PUSH_TOPIC")
    if not raw or not topic:
        return False
    try:
        sa = json.loads(raw if raw.lstrip().startswith("{") else base64.b64decode(raw))
        token = _fcm_access_token(sa)
        msg = {
            "message": {
                "topic": topic,
                "notification": {"title": title, "body": body[:240]},
                "data": {"link": link or "", "kind": kind},
                "android": {"priority": "high"},
            }
        }
        r = urllib.request.Request(
            f"https://fcm.googleapis.com/v1/projects/{sa['project_id']}/messages:send",
            data=json.dumps(msg).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        urllib.request.urlopen(r, timeout=20).read()
        return True
    except Exception as e:  # a failed push must never break the session
        log_error(f"push failed: {e}")
        return False
