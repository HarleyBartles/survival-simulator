"""Serve a small live dashboard derived from the v2 roadmap and plan checkboxes.

Run from the repository root:
    python tools/roadmap_dashboard.py --serve

The dashboard rescans the tracked Markdown sources for every page request. It
does not keep an independent progress ledger or infer completion from logs.
"""

from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import re


ROOT = Path(__file__).resolve().parents[1]
PLAN_DIRECTORY = ROOT / ".agents" / "plans" / "version-two"
ROADMAP = ROOT / "docs" / "v2" / "roadmap.md"
CHECKBOX = re.compile(r"(?m)^\s*-\s+\[([ xX])\]")
TABLE_ROW = re.compile(r"^\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|$")


def task_counts(markdown):
    states = CHECKBOX.findall(markdown)
    return sum(state.lower() == "x" for state in states), len(states)


def plan_records():
    plans = []
    for path in sorted(PLAN_DIRECTORY.glob("*.md")):
        markdown = path.read_text(encoding="utf-8")
        title_match = re.search(r"(?m)^#\s+(.+?)\s*$", markdown)
        title = title_match.group(1) if title_match else path.stem
        checked, total = task_counts(markdown)
        if total and checked == total:
            status = "complete"
        elif checked:
            status = "in progress"
        else:
            status = "todo"
        plans.append({
            "file": path.name,
            "stage": path.stem.split("-", 1)[0].lstrip("0") or "0",
            "title": title,
            "checked": checked,
            "total": total,
            "status": status,
        })
    return plans


def roadmap_records(markdown, plans):
    rows = []
    plans_by_stage = {}
    for plan in plans:
        plans_by_stage.setdefault(plan["stage"], []).append(plan)

    def aggregate_status(matched_plans):
        states = {plan["status"] for plan in matched_plans}
        if "in progress" in states:
            return "active"
        if states == {"complete"}:
            return "complete"
        return "pending"

    def evidence_status(evidence):
        normalized = evidence.lower()
        if normalized.startswith("complete"):
            return "complete"
        if normalized.startswith("future"):
            return "future"
        if normalized.startswith("pending"):
            return "pending"
        if any(word in normalized for word in ("in progress", "is next", "next;", "next,")):
            return "active"
        return "pending"

    in_table = False
    for line in markdown.splitlines():
        if line.startswith("## Current sequence"):
            in_table = True
            continue
        if in_table and line.startswith("## "):
            break
        if not in_table:
            continue
        match = TABLE_ROW.match(line)
        if not match or match.group(1).strip().lower() == "stage" or match.group(2).strip() == "---":
            continue
        stage, scope, evidence = (part.strip() for part in match.groups())
        stage_match = re.match(r"([0-9]+[a-z]?(?:\.[0-9]+[a-z]?)*)", stage.strip())
        stage_id = stage_match.group(1) if stage_match else stage.strip()
        compact_stage_id = stage_id.replace(".", "")
        exact_plans = plans_by_stage.get(compact_stage_id, [])
        child_suffixes = re.findall(
            rf"(?<![0-9a-z]){re.escape(stage_id)}\.(\d+[a-z]?(?:\.\d+[a-z]?)*)",
            scope.lower(),
        )
        child_stages = [f"{stage_id}.{suffix}".replace(".", "")
                        for suffix in dict.fromkeys(child_suffixes)]
        child_plan_groups = [plans_by_stage.get(child_stage, [])
                             for child_stage in child_stages]
        child_plans = [plan for group in child_plan_groups for plan in group]

        if exact_plans:
            status = aggregate_status(exact_plans)
            if status == "pending":
                # An unchecked JIT plan can still be the current roadmap work
                # while its implementation checklist is waiting to start.
                status = evidence_status(evidence)
                if status == "complete":
                    status = "pending"
            active_plan = next((plan for plan in exact_plans
                                if plan["status"] == "in progress"), None)
        elif child_stages:
            every_child_has_a_plan = all(child_plan_groups)
            status = aggregate_status(child_plans) if every_child_has_a_plan else "pending"
            active_plan = next((plan for plan in child_plans
                                if plan["status"] == "in progress"), None)
            if active_plan:
                status = "active"
        else:
            status = evidence_status(evidence)
            active_plan = None
        rows.append({
            "stage": stage,
            "stage_id": stage_id,
            "scope": scope,
            "evidence": evidence,
            "status": status,
            "active_plan": active_plan["title"] if active_plan else None,
        })
    return rows


def percentage(done, total):
    # Never display 100% while any checklist item remains open.
    if not total:
        return 0
    value = round(done * 100 / total)
    return min(value, 99) if done < total else value


def badge(status):
    return f'<span class="badge {escape(status.replace(" ", "-"))}">{escape(status)}</span>'


def progress_bar(done, total, label):
    value = percentage(done, total)
    return (f'<div class="progress" role="progressbar" aria-label="{escape(label)}" '
            f'aria-valuenow="{value}" aria-valuemin="0" aria-valuemax="100">'
            f'<span style="width:{value}%"></span></div>')


def render_dashboard():
    plans = plan_records()
    roadmap = roadmap_records(ROADMAP.read_text(encoding="utf-8"), plans)
    complete_plans = sum(plan["status"] == "complete" for plan in plans)
    active_plans = sum(plan["status"] == "in progress" for plan in plans)
    todo_plans = sum(plan["status"] == "todo" for plan in plans)
    tasks_done = sum(plan["checked"] for plan in plans)
    tasks_total = sum(plan["total"] for plan in plans)
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    stage_counts = {
        state: sum(row["status"] == state for row in roadmap)
        for state in ("complete", "active", "pending", "future")
    }

    plan_rows = []
    for plan in plans:
        plan_rows.append(
            f'<tr><td><a href="../../.agents/plans/version-two/{escape(plan["file"])}">'
            f'{escape(plan["title"])}</a><small>{escape(plan["file"])}</small></td>'
            f'<td>{badge(plan["status"])}</td>'
            f'<td class="count">{plan["checked"]} / {plan["total"]}</td>'
            f'<td>{progress_bar(plan["checked"], plan["total"], plan["title"])}</td>'
            f'<td class="percent">{percentage(plan["checked"], plan["total"])}%</td></tr>'
        )

    stage_cards = []
    for row in roadmap:
        active_note = (f'<small>Active plan: {escape(row["active_plan"])}</small>'
                       if row["active_plan"] else "")
        stage_cards.append(
            f'<article class="stage-card"><div class="stage-head">'
            f'<span class="stage-id">{escape(row["stage"])}</span>{badge(row["status"])}</div>'
            f'<h3>{escape(row["scope"])}</h3>{active_note}'
            f'<details><summary>Completion evidence</summary><p>{escape(row["evidence"])}</p></details>'
            f'</article>'
        )

    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="20">
  <title>Survival Simulator v2 roadmap</title>
  <style>
    :root {{ color-scheme: light; --ink:#18242d; --muted:#63717d; --line:#dce3e8;
      --surface:#fff; --canvas:#f4f7f8; --blue:#2475a5; --green:#22856a; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--canvas); color:var(--ink); font:15px/1.5 system-ui,sans-serif; }}
    main {{ width:min(1120px,calc(100% - 32px)); margin:32px auto 64px; }}
    header {{ display:flex; justify-content:space-between; align-items:end; gap:20px; margin-bottom:22px; }}
    h1 {{ margin:0; font-size:clamp(26px,4vw,38px); letter-spacing:-.03em; }}
    h2 {{ margin:0 0 14px; font-size:20px; }}
    h3 {{ font-size:15px; margin:10px 0; }}
    p {{ color:var(--muted); }}
    .freshness {{ color:var(--muted); text-align:right; font-size:13px; }}
    .cards {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-bottom:26px; }}
    .metric, .panel, .stage-card {{ background:var(--surface); border:1px solid var(--line); border-radius:12px; }}
    .metric {{ padding:16px; }}
    .metric strong {{ display:block; font-size:28px; line-height:1.15; }}
    .metric span {{ color:var(--muted); font-size:13px; }}
    .panel {{ padding:20px; margin:18px 0; }}
    .panel-head {{ display:flex; justify-content:space-between; align-items:baseline; gap:12px; }}
    .panel-head p {{ margin:0; font-size:13px; }}
    .stage-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }}
    .stage-card {{ padding:15px; }}
    .stage-head {{ display:flex; align-items:center; justify-content:space-between; }}
    .stage-id {{ font-weight:700; color:var(--blue); }}
    .stage-card small, td small {{ display:block; color:var(--muted); font-size:12px; }}
    details {{ border-top:1px solid var(--line); margin-top:12px; padding-top:8px; }}
    summary {{ color:var(--muted); cursor:pointer; font-size:12px; }}
    details p {{ font-size:13px; margin:8px 0 0; }}
    table {{ width:100%; border-collapse:collapse; }}
    th,td {{ border-bottom:1px solid var(--line); padding:10px 8px; text-align:left; vertical-align:middle; }}
    th {{ color:var(--muted); font-size:12px; font-weight:600; }}
    td a {{ color:var(--ink); text-decoration:none; font-weight:600; }}
    td a:hover {{ color:var(--blue); text-decoration:underline; }}
    .count,.percent {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
    .progress {{ width:100%; height:9px; background:#e7edf0; border-radius:20px; overflow:hidden; }}
    .progress span {{ height:100%; display:block; background:var(--green); border-radius:20px; }}
    .badge {{ display:inline-flex; border-radius:20px; padding:2px 9px; font-size:11px; font-weight:700;
      text-transform:capitalize; background:#edf1f4; color:#586773; white-space:nowrap; }}
    .badge.complete {{ background:#e4f4ed; color:#176849; }}
    .badge.in-progress,.badge.active {{ background:#e5f2fa; color:#175f89; }}
    .badge.todo,.badge.pending {{ background:#f4f0e5; color:#796018; }}
    .badge.future {{ background:#f0ebf6; color:#685085; }}
    .note {{ font-size:12px; color:var(--muted); margin:12px 0 0; }}
    @media(max-width:760px) {{
      header {{ align-items:start; flex-direction:column; }}
      .freshness {{ text-align:left; }}
      .cards {{ grid-template-columns:repeat(2,minmax(0,1fr)); }}
      .stage-grid {{ grid-template-columns:1fr; }}
      .panel {{ padding:14px; overflow-x:auto; }}
      table {{ min-width:650px; }}
    }}
  </style>
</head>
<body>
<main>
  <header>
    <div><p>Survival Simulator / v2</p><h1>Roadmap progress</h1></div>
    <div class="freshness">Source scan: {escape(generated)}<br>Refreshes every 20 seconds</div>
  </header>
  <section class="cards" aria-label="Progress summary">
    <div class="metric"><strong>{complete_plans} / {len(plans)}</strong><span>Plans complete</span></div>
    <div class="metric"><strong>{active_plans}</strong><span>Plans in progress</span></div>
    <div class="metric"><strong>{todo_plans}</strong><span>Plans not started</span></div>
    <div class="metric"><strong>{tasks_done} / {tasks_total}</strong><span>Plan checklist items complete ({percentage(tasks_done, tasks_total)}%)</span></div>
  </section>
  <section class="panel">
    <div class="panel-head"><h2>Roadmap stages</h2>
      <p>{stage_counts['complete']} complete · {stage_counts['active']} active ·
         {stage_counts['pending']} pending · {stage_counts['future']} future</p></div>
    <div class="stage-grid">{''.join(stage_cards)}</div>
  </section>
  <section class="panel">
    <div class="panel-head"><h2>Implementation plans</h2>
      <p>Progress counts checked plan boxes; it is not an estimate of effort.</p></div>
    <table><thead><tr><th>Plan</th><th>Status</th><th>Tasks</th><th>Progress</th><th></th></tr></thead>
      <tbody>{''.join(plan_rows)}</tbody></table>
    <p class="note">Every request rescans the roadmap and JIT plan files. Values are derived from current Markdown checkboxes.</p>
  </section>
</main>
</body>
</html>'''


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        content = render_dashboard().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format, *_args):
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="serve the live dashboard on localhost")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not args.serve:
        print(render_dashboard())
        return
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"Serving roadmap dashboard at http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
