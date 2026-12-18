#!/usr/bin/env python3
"""Claude Code hook entry point: reports session status and usage to the inbox.

Usage (from .claude/settings.json): python3 hook.py <EventName>  < hook-input.json

A hook must never break or slow down the session: every failure is logged to
.claude/projects-dashboard/.state/errors.log and the hook exits 0.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import usage  # noqa: E402
from pd_common import (  # noqa: E402
    GitHub,
    current_branch,
    load_config,
    load_state,
    log_error,
    now_iso,
    save_state,
    send_push,
    session_link,
    state_dir,
)


def ensure_issue(gh: GitHub, cfg: dict[str, Any], st: dict[str, Any]) -> int:
    """The session's inbox issue: the claimed prompt, or a new kind:session issue."""
    if st.get("issue"):
        return int(st["issue"])
    title = (st.get("firstPrompt") or "Untitled session").splitlines()[0][:80]
    marker = {
        "session": session_link(),
        "local": session_link() is None,
        "branch": current_branch(),
        "started": st.get("started") or now_iso(),
    }
    body = (
        "Session started outside the dashboard.\n\n"
        + f"<!-- projects-dashboard: {json.dumps(marker, separators=(',', ':'))} -->"
    )
    labels = ["kind:session", "status:working"]
    if cfg["project"] != "*":
        labels.append(f"project:{cfg['project']}")
    issue = gh.create_issue(f"Session: {title}", body, labels)
    st["issue"] = issue["number"]
    return int(issue["number"])


def push(cfg: dict[str, Any], st: dict[str, Any], what: str, text: str, kind: str) -> None:
    project = st.get("project") or cfg["project"]
    title = f"{project} · {what}"
    send_push(title, text, session_link() or st.get("issueUrl"), kind)


def on_session_start(p: dict[str, Any], cfg: dict[str, Any]) -> None:
    sid = p["session_id"]
    st = load_state(sid)
    st.setdefault("started", now_iso())
    save_state(sid, st)
    (state_dir() / "current").write_text(sid)
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        with open(env_file, "a") as f:
            f.write(f"export PD_SESSION_ID={sid}\n")


def on_prompt(p: dict[str, Any], cfg: dict[str, Any]) -> None:
    sid = p["session_id"]
    st = load_state(sid)
    st.setdefault("firstPrompt", (p.get("prompt") or "").strip()[:200])
    st["report"] = None
    save_state(sid, st)
    if st.get("issue"):
        GitHub.from_env(cfg).set_status(int(st["issue"]), "status:working")


def on_permission(p: dict[str, Any], cfg: dict[str, Any]) -> None:
    sid = p["session_id"]
    st = load_state(sid)
    gh = GitHub.from_env(cfg)
    n = ensure_issue(gh, cfg, st)
    save_state(sid, st)
    tool = p.get("tool_name") or "a tool"
    detail = json.dumps(p.get("tool_input") or {})[:200]
    gh.set_status(n, "status:needs-you")
    gh.comment(n, f"Waiting for your approval to use **{tool}**: `{detail}`")
    push(cfg, st, "needs your approval", f"Approve or deny {tool} in the session.", "needs-you")


def on_stop(p: dict[str, Any], cfg: dict[str, Any]) -> None:
    if p.get("stop_hook_active"):
        return
    sid = p["session_id"]
    st = load_state(sid)
    report = st.get("report") or {}
    gh = GitHub.from_env(cfg)
    n = ensure_issue(gh, cfg, st)
    save_state(sid, st)

    u = usage.collect(p.get("transcript_path") or "")
    gh.update_marker(n, {"usage": u if u is not None else "unknown"})

    kind = report.get("type")
    if kind == "shipped":
        gh.comment(n, f"**Shipped**\n\n{report.get('text', '')}")
        gh.set_status(n, None)
        gh.update_issue(n, state="closed", state_reason="completed")
        if cfg.get("pushOnShipped", True):
            push(cfg, st, "shipped", report.get("text", "")[:200], "shipped")
    elif kind == "failed":
        gh.comment(n, f"**Failed**\n\n{report.get('text', '')}")
        gh.set_status(n, "status:failed")
        push(cfg, st, "failed", report.get("text", "")[:200], "failed")
    elif kind == "decision":
        gh.comment(n, f"**Decision needed**\n\n{report.get('text', '')}")
        gh.set_status(n, "status:needs-you")
        push(cfg, st, "needs a decision", report.get("text", "")[:200], "needs-you")
    else:
        # Turn ended with no report: the session is waiting on you. Runs started by the
        # dashboard push; sessions you are driving yourself only update their status.
        gh.set_status(n, "status:needs-you")
        if st.get("claimed"):
            push(cfg, st, "is waiting for you", "The agent ended its turn with a question.", "needs-you")
    st["report"] = None
    save_state(sid, st)


def on_stop_failure(p: dict[str, Any], cfg: dict[str, Any]) -> None:
    sid = p["session_id"]
    st = load_state(sid)
    gh = GitHub.from_env(cfg)
    n = ensure_issue(gh, cfg, st)
    save_state(sid, st)
    err = p.get("error_type") or p.get("matcher") or p.get("error") or "unknown error"
    gh.comment(n, f"**Session error:** {err}")
    gh.set_status(n, "status:failed")
    push(cfg, st, "failed", f"Session error: {err}", "failed")


HANDLERS = {
    "SessionStart": on_session_start,
    "UserPromptSubmit": on_prompt,
    "PermissionRequest": on_permission,
    "Stop": on_stop,
    "StopFailure": on_stop_failure,
}


def main() -> int:
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        handler = HANDLERS.get(event)
        if handler and payload.get("session_id"):
            handler(payload, load_config())
    except Exception as e:  # never break the session
        log_error(f"{event}: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
