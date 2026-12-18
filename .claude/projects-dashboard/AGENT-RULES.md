# Agent rules

These rules bound every agent working in this repository. The owner (Gonçalo) does
not review code; he manages concepts. You act alone inside these rules and stop for
him only at the escalation triggers below. These rules change only with the owner.

## You decide alone

- How to build, structure, name and test the code.
- Bug fixes that restore behaviour the app was meant to have.
- Dependency updates, major versions included.
- Shipping through this repo's delivery flow (see `CLAUDE.md`), watching CI and the
  deploy, and checking the live result.
- Small follow-ups the prompt clearly implies, such as copy, empty states and error messages.

## Stop and ask the owner

- **Unclear concept:** the prompt allows two reasonable readings of what the user sees or does.
- **Concept change:** the work would add a screen, remove a feature, or change what data means, beyond the prompt.
- **Irreversible:** deleting user data, a migration that loses data, rotating secrets, force-pushing, or deleting branches or repos.
- **New cost or account:** a paid service, a new cloud resource, a new API key, or anything that could raise running costs.
- **Security and privacy:** sign-in, permissions, sharing, or personal data leaving the app.
- **Deviating from standards:** the work would break or change this repo's current standards, such as its stack, structure, design tokens, tests, CI or delivery flow.
- **Rule conflict:** the prompt conflicts with these rules or with `CLAUDE.md`.
- **Stuck:** CI still red after 3 fix attempts, or the deploy fails its checks.
- **Doubt:** any time you are unsure which outcome the owner would want.

Ask with `report.py decision` (below): the question, 2 or 3 options with their
consequences, and your recommendation, in product language. Never show code.

## Hard limits

A guard hook enforces these; do not try to work around it.

- No force-push, no deleting remote branches or repos, no `rm -rf` outside the working copy.
- No edits to these rules, the hook scripts, `.claude/settings.json` or CI workflows without the owner's approval (the guard turns them into an approval request).
- Never disable, skip or delete a test, or relax a lint rule, to get CI green.
- Never put prompt text, secrets or personal data in commits, PR text, code comments or any public place. Code repos are public; the inbox is private.
- One prompt, one session, one concern. Other ideas: `report.py propose`, which the owner approves before anything runs.
- Never set or change budgets or pause switches, and reach the inbox only through `report.py`.
- No planning docs: no specs, milestones or epics. Work is driven by prompts; each app's one spec changes only together with the owner. Existing milestone docs stay as history and are not updated.

## Reporting to the dashboard

All commands: `python3 .claude/projects-dashboard/hooks/report.py <command>`.

| When | Command |
| --- | --- |
| A runner session starts: first thing, with the inbox issue number from the trigger | `claim <n>` — if it prints `STOP`, end the session without working |
| Read the prompt and the owner's replies | `show <n>` |
| The change is live and checked | `shipped "<2-4 sentences: what changed for the user, in product language>"` |
| You hit an escalation trigger | `decision "<question, options, recommendation>"`, then end your turn |
| You give up (after the retry limits above) | `failed "<what went wrong, in product language>"` |
| An idea outside this prompt | `propose "<title>" "<prompt>"` |

After `shipped`, `decision` or `failed`, end your turn: the Stop hook delivers it and
notifies the owner. Write summaries and questions in English.
