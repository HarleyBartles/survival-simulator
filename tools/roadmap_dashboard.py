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
import os
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
PLAN_DIRECTORY = ROOT / ".agents" / "plans" / "version-two"
ROADMAP = ROOT / "docs" / "v2" / "roadmap.md"
COORDINATION = Path(os.environ.get("SURVIVAL_COORDINATION_ROOT", "Z:/_agent-scratch/survival-simulator/roadmap-coordination"))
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
    """Use explicit roadmap status; old plan filenames are not stage identities."""
    rows = []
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
        if not match:
            continue
        stage, scope, evidence = (part.strip() for part in match.groups())
        stage_match = re.match(r"(\d+)\.", stage)
        if not stage_match:
            continue
        status_text = evidence.lower()
        status = next((value for value in ("active", "paused", "pending", "complete", "future")
                       if status_text.startswith(value)), "pending")
        rows.append({"stage": stage, "stage_id": stage_match.group(1), "scope": scope,
                     "evidence": evidence, "status": status, "active_plan": None})
    return rows


def canonical_roadmap():
    """Read the locally fetched main reference, independent of checkout branch."""
    try:
        revision = subprocess.run(["git", "rev-parse", "refs/remotes/origin/main"], cwd=ROOT,
                                  check=True, capture_output=True, text=True).stdout.strip()
        body = subprocess.run(["git", "show", f"{revision}:docs/v2/roadmap.md"], cwd=ROOT,
                              check=True, capture_output=True, encoding="utf-8").stdout
    except (OSError, subprocess.CalledProcessError) as error:
        return None, f"Fetched origin/main unavailable: {error}"
    return body, f"Fetched origin/main at {revision}; fetch to update this local reference"


def session_cards(directory):
    """Read each owner's current card; modification time is not verified activity."""
    sessions = directory / "sessions"
    if not sessions.is_dir():
        return None
    roster = directory / "current-sessions.txt"
    try:
        current = {line.strip() for line in roster.read_text(encoding="utf-8").splitlines()
                   if line.strip() and not line.lstrip().startswith("#")}
    except (OSError, UnicodeError):
        current = set()
    cards = []
    for path in sorted(sessions.glob("*.md")):
        if current and path.name not in current:
            continue
        try:
            body = path.read_text(encoding="utf-8")
            modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        except (OSError, UnicodeError):
            cards.append({"name": path.stem, "modified": "unknown", "path": str(path),
                          "body": "Unable to read this session card; verify with its owner."})
            continue
        cards.append({"name": path.stem, "modified": modified.strftime("%Y-%m-%d %H:%M:%S %Z"),
                      "path": str(path), "body": body})
    return cards


def design_questions(directory):
    """Read only questions that have passed the user's response window."""
    path = directory / "design-questions.md"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None

    rows = []
    in_open_section = False
    for line in lines:
        if line.startswith("## "):
            if in_open_section:
                break
            in_open_section = line.strip().lower() == "## open questions"
            continue
        if not in_open_section or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4:
            continue
        if [cell.lower() for cell in cells] == ["details", "question", "consequence", "recommendation"]:
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        rows.append(cells)
    return rows


def design_question_table(rows):
    if rows is None:
        return "<p>Design question queue unavailable. Check the shared coordination directory.</p>"
    if not rows:
        return "<p>No unanswered design questions.</p>"
    table_rows = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return ("<table><thead><tr><th>Details</th><th>Question</th><th>Consequence</th>"
            f"<th>Recommendation</th></tr></thead><tbody>{table_rows}</tbody></table>")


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
    roadmap_text, roadmap_source = canonical_roadmap()
    if roadmap_text is None:
        roadmap_text = ""
    roadmap = roadmap_records(roadmap_text, [])
    sessions = session_cards(COORDINATION)
    questions = design_question_table(design_questions(COORDINATION))
    try:
        resource_lines = (COORDINATION / "resources.md").read_text(encoding="utf-8").splitlines()
        marker = "## Current resource snapshot"
        if marker in resource_lines:
            start = resource_lines.index(marker)
            tail = next((index for index in range(start + 1, len(resource_lines))
                         if resource_lines[index].startswith("## ")), len(resource_lines))
            resources = "\n".join(resource_lines[start:tail])
        else:
            resources = "Current resource snapshot missing. Verify ownership before acting."
    except (OSError, UnicodeError):
        resources = "Resource ledger unavailable. Verify ownership before using a shared resource."
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    stage_counts = {
        state: sum(row["status"] == state for row in roadmap)
        for state in ("complete", "active", "paused", "pending", "future")
    }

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

    source_match = re.search(r"\b[0-9a-f]{40}\b", roadmap_source)
    roadmap_link = (f'<a href="https://github.com/HarleyBartles/survival-simulator/blob/{source_match.group()}/docs/v2/roadmap.md">Open full roadmap, future work and history</a>'
                    if source_match else "Full roadmap unavailable")
    session_html = ("<p>Shared coordination board unavailable. Set SURVIVAL_COORDINATION_ROOT to its path.</p>"
                    if sessions is None else "".join(
                        f'<details><summary>{escape(c["name"])} (file updated {escape(c["modified"])})</summary>'
                        f'<p>{escape(c["path"])}</p><pre style="white-space:pre-wrap">{escape(c["body"])}</pre></details>'
                        for c in sessions))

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
    <div><p>Survival Simulator</p><h1>Calm-hotel roadmap</h1></div>
    <div class="freshness">Source scan: {escape(generated)}<br>Roadmap: {escape(roadmap_source)}<br>Dashboard checkout: {escape(str(ROOT))}<br>Refreshes every 20 seconds</div>
  </header>
  <section class="panel">
    <div class="panel-head"><h2>Roadmap stages</h2>
      <p>{stage_counts['complete']} complete · {stage_counts['active']} active ·
         {stage_counts['paused']} paused · {stage_counts['pending']} pending · {stage_counts['future']} future</p></div>
    <div class="stage-grid">{''.join(stage_cards)}</div><p>{roadmap_link}</p>
  </section>
  <section class="panel"><div class="panel-head"><h2>Q&amp;A</h2><p>Unanswered design questions. After ten minutes without a reply, the recommendation is the working default until you change it.</p></div>{questions}</section>
  <section class="panel"><div class="panel-head"><h2>Session handoffs</h2><p>Shared board: {escape(str(COORDINATION))}. File times show edits, not verified live status; read the owner card and verify before acting.</p></div>{session_html}<details><summary>Recent shared resource ledger</summary><pre style="white-space:pre-wrap">{escape(resources)}</pre></details></section>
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
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(render_dashboard())
        return
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"Serving roadmap dashboard at http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
