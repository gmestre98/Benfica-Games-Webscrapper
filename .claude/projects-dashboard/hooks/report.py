#!/usr/bin/env python3
"""Commands agents run to talk to the projects dashboard.

  report.py claim <issue>            Take ownership of an inbox prompt (runner sessions, first step)
  report.py show <issue>             Print the prompt and its recent comments
  report.py shipped "<summary>"      Work is live; closes the issue with this summary at end of turn
  report.py decision "<question>"    Ask the owner; options + recommendation, product language
  report.py failed "<reason>"        Give up after the rules' retry limit
  report.py propose "<title>" "<prompt>"   Suggest a follow-up prompt; waits for owner approval

Exit code 3 from `claim` means STOP: the project is paused, over budget, or the issue is not runnable.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import usage  # noqa: E402
from pd_common import (  # noqa: E402
    LISBON,
    GitHub,
    current_branch,
    current_session_id,
    load_config,
    load_state,
    now_iso,
    read_marker,
    save_state,
    session_link,
)

OWNER = "gmestre98"


def week_start() -> str:
    today = datetime.now(LISBON).date()
    return (today - timedelta(days=today.weekday())).isoformat()


def budget_block(gh: GitHub, project: str) -> str | None:
    """Reason not to start, or None. Budgets are set only by the owner in the dashboard."""
    budgets = gh.file_json("config/budgets.json") or {}
    entry = (budgets.get("projects") or {}).get(project) or {}
    if entry.get("paused"):
        return "the project is paused"
    limit = entry.get("weeklyTokens")
    if not limit:
        return None
    start = week_start()
    used = 0
    for issue in gh.list_issues(f"project:{project}", since=f"{start}T00:00:00Z"):
        used += usage.total(read_marker(issue.get("body")).get("usage") or None, since_day=start)
    if used >= int(limit):
        return f"the weekly budget is spent ({used:,} of {int(limit):,} tokens)"
    return None


def require_session() -> str:
    sid = current_session_id()
    if not sid:
        sys.exit("No session id found; is the SessionStart hook installed?")
    return sid


def cmd_claim(n: int) -> int:
    cfg = load_config()
    gh = GitHub.from_env(cfg)
    issue = gh.issue(n)
    labels = [l["name"] for l in issue.get("labels", [])]
    # Agents' tokens act as the owner too, so a proposal is recognised by its label.
    if "status:proposed" in labels:
        print("STOP: this is a proposal the owner has not approved.")
        return 3
    if (issue.get("user") or {}).get("login") != OWNER:
        print("STOP: this issue was not written by the owner.")
        gh.set_status(n, "status:failed")
        return 3
    project = next((l.split(":", 1)[1] for l in labels if l.startswith("project:")), None)
    # The inbox's own copy of the kit ("*") serves every project; a project's copy only itself.
    if not project or (cfg["project"] != "*" and project != cfg["project"]):
        print(f"STOP: issue #{n} is not for project {cfg['project']}.")
        return 3
    reason = budget_block(gh, project)
    if reason:
        gh.set_status(n, None)
        gh.comment(n, f"Not started: {reason}.")
        print(f"STOP: {reason}.")
        return 3
    sid = require_session()
    st = load_state(sid)
    st.update({"issue": n, "claimed": True, "issueUrl": issue.get("html_url"), "project": project})
    save_state(sid, st)
    gh.update_marker(
        n, {"session": session_link(), "branch": current_branch(), "started": now_iso()}
    )
    gh.set_status(n, "status:working")
    gh.comment(n, "Started" + (f": {session_link()}" if session_link() else "."))
    print(f"Claimed #{n}. Read it with: report.py show {n}")
    return 0


def cmd_show(n: int) -> int:
    gh = GitHub.from_env(load_config())
    issue = gh.issue(n)
    print(f"# {issue['title']}\n")
    print((issue.get("body") or "").split("<!-- projects-dashboard:")[0].strip())
    for c in gh.comments(n):
        print(f"\n--- {c['user']['login']} at {c['created_at']}\n{c['body']}")
    return 0


def cmd_report(kind: str, text: str) -> int:
    sid = require_session()
    st = load_state(sid)
    st["report"] = {"type": kind, "text": text}
    save_state(sid, st)
    print(f"Recorded '{kind}'. End your turn now; the Stop hook delivers it.")
    return 0


def cmd_propose(title: str, prompt: str) -> int:
    cfg = load_config()
    gh = GitHub.from_env(cfg)
    issue = gh.create_issue(
        title[:120],
        f"### Prompt\n{prompt}\n\n_Proposed by an agent; approve it in the dashboard before it can run._",
        ["kind:prompt", f"project:{cfg['project']}", "status:proposed"],
    )
    print(f"Proposed as #{issue['number']}; it waits for the owner's approval.")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, args = argv[1], argv[2:]
    if cmd == "claim" and len(args) == 1:
        return cmd_claim(int(args[0].lstrip("#")))
    if cmd == "show" and len(args) == 1:
        return cmd_show(int(args[0].lstrip("#")))
    if cmd in ("shipped", "decision", "failed") and len(args) == 1:
        return cmd_report(cmd, args[0])
    if cmd == "propose" and len(args) == 2:
        return cmd_propose(args[0], args[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
