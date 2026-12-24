#!/usr/bin/env python3
"""
Pre-triage context collector for engineering support tickets.

WHAT THIS DOES:
  When a support ticket is created, this tool automatically gathers the
  context an engineer would otherwise spend 10-20 minutes manually hunting
  for across Jira, GitHub, Grafana/Prometheus, deploy records, logs, and
  runbooks. It outputs a structured Markdown summary so the engineer starts
  with context instead of a blank ticket.

MODES:
  --mock           Use embedded fixture data (no external services needed)
  --ticket KEY     Fetch a real Jira ticket and enrich it
  --json-out FILE  Write structured JSON alongside the Markdown report

EXIT CODES:
  0 = context collected
  1 = partial context (some sources unavailable)
  2 = failed to collect core ticket data
"""

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, asdict, field
from typing import Optional

try:
    import yaml
except ImportError:
    yaml = None

try:
    import requests
except ImportError:
    requests = None


# ---------- Data model -----------------------------------------------------

@dataclass
class ContextBundle:
    """Aggregated context for a single ticket."""
    ticket_key: str
    summary: str
    priority: str
    created: str
    components: list = field(default_factory=list)
    labels: list = field(default_factory=list)
    similar_tickets: list = field(default_factory=list)
    recent_deploys: list = field(default_factory=list)
    metrics: list = field(default_factory=list)
    error_logs: list = field(default_factory=list)
    runbook: dict = field(default_factory=dict)
    sources_used: list = field(default_factory=list)
    sources_failed: list = field(default_factory=list)
    generated_at: str = ""

    def exit_code(self) -> int:
        if not self.ticket_key:
            return 2
        return 1 if self.sources_failed else 0


# ---------- Helpers --------------------------------------------------------

def load_config(path: str) -> dict:
    if not path or not os.path.exists(path) or yaml is None:
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load_mock(path: str) -> dict:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Mock data not found: {path}")
    with open(path) as f:
        return json.load(f)


def env_token(env_name: str) -> Optional[str]:
    """Read an API token from an environment variable; None if unset."""
    if not env_name:
        return None
    return os.environ.get(env_name) or None


# ---------- Collectors -----------------------------------------------------
# Each collector returns data and records success/failure in the bundle so
# the report can clearly state what was available and what was not.

def collect_ticket(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Core ticket data. Without this, nothing else is useful."""
    if use_mock:
        t = mock.get("ticket", {})
    else:
        # Real Jira fetch would go here. For the prototype we require mock
        # or a pre-fetched ticket JSON, and fail softly if unavailable.
        t = {}
        if not t:
            bundle.sources_failed.append("jira:ticket")
            return
    bundle.ticket_key = t.get("key", "")
    bundle.summary = t.get("summary", "")
    bundle.priority = t.get("priority", "")
    bundle.created = t.get("created", "")
    bundle.components = t.get("components", [])
    bundle.labels = t.get("labels", [])
    bundle.sources_used.append("jira:ticket")


def collect_similar_tickets(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Find historically similar tickets and their resolutions."""
    limit = cfg.get("triage", {}).get("max_similar_tickets", 3)
    if use_mock:
        similar = mock.get("similar_tickets", [])[:limit]
    else:
        similar = []
    if similar:
        bundle.similar_tickets = similar
        bundle.sources_used.append("jira:similar")
    else:
        bundle.sources_failed.append("jira:similar")


def collect_recent_deploys(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Recent deployments around the ticket creation time — correlation signal."""
    limit = cfg.get("triage", {}).get("max_recent_deploys", 5)
    if use_mock:
        deploys = mock.get("recent_deploys", [])[:limit]
    else:
        deploys = []
    if deploys:
        bundle.recent_deploys = deploys
        bundle.sources_used.append("deployments")
    else:
        bundle.sources_failed.append("deployments")


def collect_metrics(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Current metric snapshot relevant to the ticket components."""
    if use_mock:
        metrics = mock.get("metrics", [])
    else:
        metrics = []
    if metrics:
        bundle.metrics = metrics
        bundle.sources_used.append("prometheus")
    else:
        bundle.sources_failed.append("prometheus")


def collect_error_logs(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Recent error-level logs for the affected service."""
    if use_mock:
        logs = mock.get("logs", [])
    else:
        logs = []
    if logs:
        bundle.error_logs = logs
        bundle.sources_used.append("logs")
    else:
        bundle.sources_failed.append("logs")


def collect_runbook(bundle: ContextBundle, cfg: dict, mock: dict, use_mock: bool):
    """Runbook link and owner for the affected component."""
    if use_mock:
        rb = mock.get("runbook", {})
    else:
        rb = {}
    if rb:
        bundle.runbook = rb
        bundle.sources_used.append("runbook")
    else:
        bundle.sources_failed.append("runbook")


# ---------- Report rendering ----------------------------------------------

def render_markdown(b: ContextBundle) -> str:
    """Render the context bundle as a Markdown summary for the engineer."""
    lines = []
    lines.append(f"# Pre-Triage Context: {b.ticket_key}")
    lines.append("")
    lines.append(f"**Summary:** {b.summary}")
    lines.append(f"**Priority:** {b.priority}  |  **Created:** {b.created}")
    if b.components:
        lines.append(f"**Components:** {', '.join(b.components)}")
    if b.labels:
        lines.append(f"**Labels:** {', '.join(b.labels)}")
    lines.append("")

    lines.append("## Recent Deployments (correlation signal)")
    if b.recent_deploys:
        for d in b.recent_deploys:
            lines.append(f"- `{d['service']}` **{d['version']}** deployed {d['deployed_at']} by {d['deployed_by']} — `{d['commit']}` {d['commit_message']}")
    else:
        lines.append("- None found in lookback window")
    lines.append("")

    lines.append("## Current Metrics")
    if b.metrics:
        for m in b.metrics:
            lines.append(f"- **{m['name']}**: {m['value']} {m['unit']} ({m['status'].upper()})")
    else:
        lines.append("- No metrics available")
    lines.append("")

    lines.append("## Recent Error Logs")
    if b.error_logs:
        for l in b.error_logs:
            lines.append(f"- `{l['timestamp']}` [{l['level']}] `{l['service']}`: {l['message']}")
    else:
        lines.append("- No error logs found")
    lines.append("")

    lines.append("## Similar Historical Tickets")
    if b.similar_tickets:
        for s in b.similar_tickets:
            lines.append(f"- **{s['key']}** — {s['summary']}  \n  Status: {s['status']}  \n  Resolution: {s['resolution']}")
    else:
        lines.append("- No similar tickets found")
    lines.append("")

    lines.append("## Runbook")
    if b.runbook:
        lines.append(f"- **URL:** {b.runbook.get('url', 'n/a')}")
        lines.append(f"- **Owner:** {b.runbook.get('owner', 'n/a')}")
        for step in b.runbook.get("steps", []):
            lines.append(f"  - {step}")
    else:
        lines.append("- No runbook linked")
    lines.append("")

    lines.append("---")
    lines.append(f"Sources used: {', '.join(b.sources_used) if b.sources_used else 'none'}")
    lines.append(f"Sources failed: {', '.join(b.sources_failed) if b.sources_failed else 'none'}")
    lines.append(f"Generated: {b.generated_at}")
    return "\n".join(lines)


def render_text(b: ContextBundle) -> str:
    """Plain-text console summary for quick terminal triage."""
    lines = []
    lines.append("=" * 72)
    lines.append(f"PRE-TRIAGE CONTEXT  |  {b.ticket_key}")
    lines.append("=" * 72)
    lines.append(f"Summary : {b.summary}")
    lines.append(f"Priority: {b.priority}   Created: {b.created}")
    lines.append(f"Components: {', '.join(b.components) if b.components else 'n/a'}")
    lines.append("")
    lines.append("-- Deploy correlation --")
    for d in b.recent_deploys or []:
        lines.append(f"  {d['service']} {d['version']} @ {d['deployed_at']} ({d['commit']})")
    lines.append("")
    lines.append("-- Metrics --")
    for m in b.metrics or []:
        lines.append(f"  {m['name']}: {m['value']} {m['unit']} [{m['status']}]")
    lines.append("")
    lines.append("-- Error logs --")
    for l in b.error_logs or []:
        lines.append(f"  {l['timestamp']} [{l['level']}] {l['message']}")
    lines.append("")
    lines.append("-- Similar tickets --")
    for s in b.similar_tickets or []:
        lines.append(f"  {s['key']}: {s['summary']}")
        lines.append(f"     resolution: {s['resolution']}")
    lines.append("")
    lines.append("-- Runbook --")
    if b.runbook:
        lines.append(f"  {b.runbook.get('url', 'n/a')}  (owner: {b.runbook.get('owner', 'n/a')})")
    else:
        lines.append("  none linked")
    lines.append("-" * 72)
    lines.append(f"Sources used: {', '.join(b.sources_used) or 'none'}")
    lines.append(f"Sources failed: {', '.join(b.sources_failed) or 'none'}")
    lines.append("=" * 72)
    return "\n".join(lines)


# ---------- Main -----------------------------------------------------------

def build_bundle(cfg: dict, mock: dict, use_mock: bool) -> ContextBundle:
    b = ContextBundle(
        ticket_key="",
        summary="",
        priority="",
        created="",
        generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    # Order matters: ticket first; the rest enrich it
    collect_ticket(b, cfg, mock, use_mock)
    if not b.ticket_key:
        return b
    collect_similar_tickets(b, cfg, mock, use_mock)
    collect_recent_deploys(b, cfg, mock, use_mock)
    collect_metrics(b, cfg, mock, use_mock)
    collect_error_logs(b, cfg, mock, use_mock)
    collect_runbook(b, cfg, mock, use_mock)
    return b


def main():
    parser = argparse.ArgumentParser(description="Pre-triage context collector for support tickets")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--mock", action="store_true", help="Use mock fixture data")
    parser.add_argument("--mock-file", default="mock_data.json")
    parser.add_argument("--ticket", help="Jira ticket key (real mode)")
    parser.add_argument("--json-out", help="Write JSON bundle to file")
    parser.add_argument("--markdown-out", help="Write Markdown summary to file")
    args = parser.parse_args()

    cfg = load_config(args.config)
    use_mock = args.mock or not args.ticket
    mock = load_mock(args.mock_file) if use_mock else {}

    bundle = build_bundle(cfg, mock, use_mock)

    print(render_text(bundle))

    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(asdict(bundle), f, indent=2)
        print(f"\nJSON bundle written to {args.json_out}")

    if args.markdown_out:
        with open(args.markdown_out, "w") as f:
            f.write(render_markdown(bundle))
        print(f"Markdown summary written to {args.markdown_out}")

    sys.exit(bundle.exit_code())


if __name__ == "__main__":
    main()
