**Pre-triage context collector for engineering support tickets.**

When a support ticket lands, an engineer typically spends 10–20 minutes
hunting for context across Jira, GitHub, Grafana/Prometheus, deploy
records, logs, and runbooks before they can even start diagnosing. This
tool automates that "context gathering" step and emits a single
structured Markdown summary — so the engineer opens the ticket with
deploy correlation, current metrics, error logs, similar historical
tickets, and the relevant runbook already attached.

Inspired by Wayflyer's engineering support team's approach to
AI-assisted triage (their Dust case study described knowledge being
scattered across Notion, Slack, Jira, and individual memories).

Output is available in three formats:

- **Console summary** — quick terminal triage
- **Markdown summary** — paste into a Jira comment or Slack thread
- **JSON bundle** — for ingestion into dashboards or automation

## Running locally

### CLI (mock mode, no external services)

    pip install pyyaml
    python ticket_context.py --mock

### Web demo

    pip install -r web/requirements.txt
    python web/app.py
    # open http://localhost:5000
