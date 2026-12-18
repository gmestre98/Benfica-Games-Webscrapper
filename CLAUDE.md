# Benfica Games Webscrapper — notes for Claude

A Python script (`main.py`) that reads the Sport Lisboa e Benfica agenda with headless
Chrome and writes the games of the club's team sports to the owner's public Google
Calendar. See [README.md](README.md) for the overview.

## Delivery flow

**Push to `main`.** No branches or PRs. There is no build: the "deploy" is the
scheduled workflow `.github/workflows/webscrapper.yml`, which runs `main.py` every
8 hours on GitHub Actions with the Google service account from the `SERVICE_ACCOUNT`
secret.

After pushing a change, run the workflow once by hand (`workflow_dispatch`) and
check that the run succeeds before reporting `shipped`. A change is only done when
that run is green.

## Working notes

- Python 3.12, dependencies in `requirements.txt`. Chrome and Chromedriver come from
  the workflow; they are usually not available in a Claude session, so the scraper
  can't be run end to end there.
- There are no automated tests yet. Put new parsing or date logic in plain functions
  and cover them with `pytest` tests that need no browser or network.
- Never print, log or commit the service account or `service_account.json`.
- Events are written to the public calendar, so a bug is visible to anyone who
  follows it: never delete or rewrite existing events in bulk without a decision
  from the owner.

## Agent rules

Every session follows the shared agent rules:

@.claude/projects-dashboard/AGENT-RULES.md
