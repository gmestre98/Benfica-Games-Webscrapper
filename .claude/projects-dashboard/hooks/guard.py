#!/usr/bin/env python3
"""PreToolUse guard: enforces the hard limits in AGENT-RULES.md.

- deny: force-push, deleting remote branches, `rm -rf` outside the working copy,
  and touching the inbox other than through report.py (budgets, approvals).
- ask:  changes to the agent rules, hook scripts, .claude/settings.json or CI
  workflows. "ask" turns into a permission prompt, which the PermissionRequest
  hook reports as needs-you, so these changes always come back to the owner.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PROTECTED = (
    ".claude/settings.json",
    ".claude/projects-dashboard/",
    ".github/workflows/",
    "agent-kit/",
)
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
MUTATING_SHELL = re.compile(r"(>|\btee\b|\bsed\s+-i|\bmv\b|\bcp\b|\brm\b|\bgit\s+rm\b|\bchmod\b|\btruncate\b)")


def project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()


def is_protected(path: str) -> bool:
    # Checked anywhere in the path, so a project checked out next to the inbox
    # (multi-repo runner sessions) is protected too.
    full = "/" + Path(path).resolve().as_posix().lstrip("/")
    try:
        rel = Path(path).resolve().relative_to(project_dir()).as_posix()
    except ValueError:
        rel = path
    return any(
        rel == p.rstrip("/") or rel.startswith(p) or ("/" + p.rstrip("/")) in full for p in PROTECTED
    )


def check_bash(cmd: str) -> tuple[str, str] | None:
    c = " ".join(cmd.split())
    if re.search(r"\bgit\s+push\b[^;&|]*(\s--force\b|\s-f\b|\s--force-with-lease\b|\s\+\S)", c):
        return "deny", "Force-pushing is a hard limit in AGENT-RULES.md."
    if re.search(r"\bgit\s+push\b[^;&|]*(\s--delete\b|\s-d\b|\s:\S)", c):
        return "deny", "Deleting remote branches is a hard limit in AGENT-RULES.md."
    if re.search(r"\bgh\s+repo\s+delete\b", c):
        return "deny", "Deleting repositories is a hard limit in AGENT-RULES.md."
    for m in re.finditer(r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f?|-[a-zA-Z]*f[a-zA-Z]*r)\b([^;&|]*)", c):
        for target in shlex.split(m.group(2), posix=True) if m.group(2).strip() else []:
            if target.startswith("-"):
                continue
            t = os.path.expandvars(os.path.expanduser(target))
            p = Path(t if os.path.isabs(t) else project_dir() / t).resolve()
            if p == project_dir() or project_dir() not in p.parents:
                return "deny", f"`rm -rf {target}` reaches outside the working copy."
    if "projects-inbox" in c and "report.py" not in c:
        return "deny", "Agents reach the inbox only through report.py (budgets and approvals are the owner's)."
    if MUTATING_SHELL.search(c) and any(p in c for p in PROTECTED):
        return "ask", "This changes agent rules, hooks, settings or CI: the owner decides."
    return None


def decide(payload: dict) -> tuple[str, str] | None:
    tool = payload.get("tool_name")
    inp = payload.get("tool_input") or {}
    if tool in WRITE_TOOLS:
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        if path and is_protected(path):
            return "ask", "This changes agent rules, hooks, settings or CI: the owner decides."
    if tool == "Bash":
        return check_bash(inp.get("command") or "")
    return None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if payload.get("session_id"):
            from pd_common import mark_guard

            mark_guard(payload["session_id"])
    except Exception:
        payload = {}  # never block on a guard bug
    try:
        verdict = decide(payload)
    except Exception:
        return 0  # never block on a guard bug
    if verdict:
        decision, reason = verdict
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": decision,
                        "permissionDecisionReason": reason,
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
