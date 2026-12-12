"""Serve a live dashboard from the accommodation roadmap and its JIT plans.

Run from any checkout containing this script:
    python tools/accommodation_roadmap_dashboard.py --serve --port 8877 \
        --accommodation-root <accommodation-checkout>

The page rescans the tracked accommodation Markdown on every request. Stage
status comes from the roadmap; checklist counts are supporting plan detail.
"""

from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import re


ROOT = Path(__file__).resolve().parents[1]
PLAN_DIRECTORY = Path(".agents") / "plans" / "hotel-accommodation"
ROADMAP = PLAN_DIRECTORY / "roadmap.md"
CHECKBOX = re.compile(r"(?m)^\s*-\s+\[([ xX])\]")


def task_counts(markdown):
    states = CHECKBOX.findall(markdown)
    return sum(state.lower() == "x" for state in states), len(states)


def plan_summary(markdown):
    """Return the plan's compact Goal, Scope or Summary statement."""
    match = re.search(r"(?m)^\*\*(?:Goal|Scope|Summary):\*\*\s*(.+?)\s*$", markdown)
    return plain_text(match.group(1)).strip() if match else ""


def plan_records(root):
    directory = root / PLAN_DIRECTORY
    plans = []
    for path in sorted(directory.glob("*.md")):
        if path.name == "roadmap.md":
            continue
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
            "title": title,
            "summary": plan_summary(markdown),
            "checked": checked,
            "total": total,
            "status": status,
        })
    return plans


def table_cells(line):
    if not line.startswith("|"):
        return []
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def plain_text(markdown):
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown)
    return text.replace("`", "")


def roadmap_records(markdown, plans):
    plans_by_file = {plan["file"]: plan for plan in plans}
    headers = None
    rows = []
    for line in markdown.splitlines():
        cells = table_cells(line)
        if not cells:
            continue
        normalized = [cell.strip().lower() for cell in cells]
        if "status" in normalized and ("#" in normalized or "stage" in normalized):
            headers = normalized
            continue
        if headers is None or len(cells) != len(headers):
            continue
        if all(set(cell) <= {"-", ":"} for cell in cells):
            continue

        stage_index = headers.index("#") if "#" in headers else headers.index("stage")
        title_index = headers.index("stage") if "#" in headers else stage_index
        status_index = headers.index("status")
        evidence_indices = [index for index in range(len(headers))
                            if index not in {stage_index, title_index, status_index}]
        stage_id = cells[stage_index]
        title = cells[title_index]
        raw_status = cells[status_index]
        evidence = " | ".join(cells[index] for index in evidence_indices)
        if not stage_id or stage_id == title:
            continue

        plan_match = re.search(r"\]\(([^)]+\.md)\)", evidence)
        plan_file = Path(plan_match.group(1)).name if plan_match else None
        normalized_status = raw_status.lower()
        if "blocked" in normalized_status:
            status = "blocked"
        elif "merged to accommodation side branch" in normalized_status:
            status = "merged to side branch"
        elif "in progress" in normalized_status or "executing" in normalized_status:
            status = "in progress"
        elif "deferred" in normalized_status:
            status = "deferred"
        elif "pending" in normalized_status:
            status = "pending"
        else:
            status = "proposed"

        rows.append({
            "stage": stage_id,
            "title": title,
            "raw_status": raw_status,
            "status": status,
            "evidence": evidence,
            "plan": plans_by_file.get(plan_file),
        })
    return rows


def percentage(done, total):
    if not total:
        return 0
    value = round(done * 100 / total)
    return min(value, 99) if done < total else value


def badge(status):
    css_status = re.sub(r"[^a-z0-9]+", "-", status.lower()).strip("-")
    return f'<span class="badge {escape(css_status)}">{escape(status)}</span>'


def progress_bar(done, total, label):
    value = percentage(done, total)
    return (f'<div class="progress" role="progressbar" aria-label="{escape(label)}" '
            f'aria-valuenow="{value}" aria-valuemin="0" aria-valuemax="100">'
            f'<span style="width:{value}%"></span></div>')


def render_dashboard(accommodation_root=ROOT):
    root = Path(accommodation_root).resolve()
    roadmap_path = root / ROADMAP
    if not roadmap_path.is_file():
        raise FileNotFoundError(f"Accommodation roadmap not found: {roadmap_path}")
    plans = plan_records(root)
    roadmap = roadmap_records(roadmap_path.read_text(encoding="utf-8"), plans)
    counts = {
        state: sum(row["status"] == state for row in roadmap)
        for state in ("merged to side branch", "in progress", "blocked", "proposed", "pending", "deferred")
    }
    plans_complete = sum(plan["status"] == "complete" for plan in plans)
    plans_active = sum(plan["status"] == "in progress" for plan in plans)
    tasks_done = sum(plan["checked"] for plan in plans)
    tasks_total = sum(plan["total"] for plan in plans)
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")

    stage_cards = []
    for row in roadmap:
        plan_note = ""
        if row["plan"]:
            plan = row["plan"]
            summary = (f'<p class="plan-summary">{escape(plan["summary"])}</p>'
                       if plan["summary"] else "")
            plan_note = (
                f'<div class="linked-plan"><strong>Linked plan: {escape(plan["title"])}</strong>'
                f'{summary}<small>JIT checklist: {plan["checked"]} / {plan["total"]} '
                f'({percentage(plan["checked"], plan["total"])}%) - {escape(plan["file"])}</small></div>'
            )
        stage_cards.append(
            f'<article class="stage-card"><div class="stage-head">'
            f'<span class="stage-id">{escape(row["stage"])}</span>{badge(row["status"])}</div>'
            f'<h3>{escape(row["title"])}</h3>{plan_note}'
            f'<details><summary>Recorded status and evidence</summary>'
            f'<p><strong>{escape(row["raw_status"])}</strong><br>{escape(plain_text(row["evidence"]))}</p>'
            f'</details></article>'
        )

    plan_rows = []
    for plan in plans:
        plan_rows.append(
            f'<tr><td>{escape(plan["title"])}<small>{escape(plan["file"])}</small></td>'
            f'<td>{badge(plan["status"])}</td>'
            f'<td class="count">{plan["checked"]} / {plan["total"]}</td>'
            f'<td>{progress_bar(plan["checked"], plan["total"], plan["title"])}</td>'
            f'<td class="percent">{percentage(plan["checked"], plan["total"])}%</td></tr>'
        )

    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="20">
  <title>Hotel accommodation roadmap</title>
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
    .linked-plan {{ border-left:3px solid var(--blue); margin-top:12px; padding:2px 0 2px 10px; font-size:13px; }}
    .linked-plan strong {{ display:block; }}
    .plan-summary {{ color:var(--muted); margin:5px 0; font-size:13px; }}
    details {{ border-top:1px solid var(--line); margin-top:12px; padding-top:8px; }}
    summary {{ color:var(--muted); cursor:pointer; font-size:12px; }}
    details p {{ font-size:13px; margin:8px 0 0; }}
    table {{ width:100%; border-collapse:collapse; }}
    th,td {{ border-bottom:1px solid var(--line); padding:10px 8px; text-align:left; vertical-align:middle; }}
    th {{ color:var(--muted); font-size:12px; font-weight:600; }}
    .count,.percent {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
    .progress {{ width:100%; height:9px; background:#e7edf0; border-radius:20px; overflow:hidden; }}
    .progress span {{ height:100%; display:block; background:var(--green); border-radius:20px; }}
    .badge {{ display:inline-flex; border-radius:20px; padding:2px 9px; font-size:11px; font-weight:700;
      text-transform:capitalize; background:#edf1f4; color:#586773; white-space:nowrap; }}
    .badge.complete,.badge.merged-to-side-branch {{ background:#e4f4ed; color:#176849; }}
    .badge.in-progress {{ background:#e5f2fa; color:#175f89; }}
    .badge.blocked {{ background:#fcebea; color:#9b3027; }}
    .badge.todo,.badge.pending {{ background:#f4f0e5; color:#796018; }}
    .badge.proposed,.badge.deferred {{ background:#f0ebf6; color:#685085; }}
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
    <div><p>Survival Simulator / accommodation branch</p><h1>Hotel accommodation roadmap</h1></div>
    <div class="freshness">Source scan: {escape(generated)}<br>Refreshes every 20 seconds</div>
  </header>
  <section class="cards" aria-label="Accommodation progress summary">
    <div class="metric"><strong>{counts['merged to side branch']}</strong><span>Stages merged to accommodation branch</span></div>
    <div class="metric"><strong>{counts['in progress']}</strong><span>Stages in progress</span></div>
    <div class="metric"><strong>{counts['blocked']}</strong><span>Dependency-blocked stages</span></div>
    <div class="metric"><strong>{counts['proposed'] + counts['pending'] + counts['deferred']}</strong><span>Proposed, pending or deferred</span></div>
  </section>
  <section class="panel">
    <div class="panel-head"><h2>Accommodation stages</h2>
      <p>{counts['merged to side branch']} merged · {counts['in progress']} active ·
        {counts['blocked']} blocked · {counts['proposed'] + counts['pending'] + counts['deferred']} future</p></div>
    <div class="stage-grid">{''.join(stage_cards)}</div>
    <p class="note">Stage state is read from the roadmap. JIT checkbox counts are supporting detail and do not establish stage completion or integration into v2.</p>
  </section>
  <section class="panel">
    <div class="panel-head"><h2>Accommodation implementation plans</h2>
      <p>{plans_complete} complete · {plans_active} in progress · {tasks_done} / {tasks_total} checklist items</p></div>
    <table><thead><tr><th>Plan</th><th>Status</th><th>Tasks</th><th>Progress</th><th></th></tr></thead>
      <tbody>{''.join(plan_rows)}</tbody></table>
    <p class="note">Checklist progress is a count of boxes, not an estimate of effort. Source: {escape(str(roadmap_path))}. Every request rescans the Markdown files.</p>
  </section>
</main>
</body>
</html>'''


class DashboardHandler(BaseHTTPRequestHandler):
    accommodation_root = ROOT

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        content = render_dashboard(self.accommodation_root).encode("utf-8")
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
    parser.add_argument("--port", type=int, default=8877)
    parser.add_argument(
        "--accommodation-root", type=Path, default=ROOT,
        help="checkout root whose accommodation roadmap and plans should be displayed",
    )
    args = parser.parse_args()
    accommodation_root = args.accommodation_root.resolve()
    if not (accommodation_root / ROADMAP).is_file():
        parser.error(f"accommodation roadmap not found under {accommodation_root}")
    if not args.serve:
        print(render_dashboard(accommodation_root))
        return
    DashboardHandler.accommodation_root = accommodation_root
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"Serving accommodation roadmap dashboard at http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
