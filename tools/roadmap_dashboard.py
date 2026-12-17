"""Serve a roadmap dashboard from main plus the shared coordination board.

Run from the repository root:
    python tools/roadmap_dashboard.py --serve

The dashboard rescans the tracked roadmap and shared work-slice register for
every page request. The shared register is operational session data; the
tracked roadmap remains authoritative for stage scope and product dependencies.
Owner cards provide operational detail, not a second progress ledger.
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
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
PLAN_DIRECTORY = ROOT / ".agents" / "plans" / "version-two"
ROADMAP = ROOT / ".agents" / "roadmaps" / "version-two" / "roadmap.md"
COORDINATION = Path(os.environ.get("SURVIVAL_COORDINATION_ROOT", "Z:/_agent-scratch/survival-simulator/roadmap-coordination"))
TABLE_ROW = re.compile(r"^\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|$")
SLICE_HEADERS = ("slice id", "stage", "sub-slice", "slice status", "current goal",
                 "goal status", "assigned session", "owner card", "evidence",
                 "blocker / clears when", "verified at (utc)")
SLICE_STATUSES = {"todo", "active", "blocked", "handed off", "merged"}
GOAL_STATUSES = {"unassigned", "assigned", "active", "blocked", "complete", "idle"}
MANAGER_QUEUE_HEADERS = ("id", "status", "work item", "why it matters",
                         "next action", "clears when", "verified at (utc)")
LEGACY_MANAGER_QUEUE_HEADERS = ("id", "status", "work item", "why it matters",
                                "next action / clears when", "verified at (utc)")
MANAGER_QUEUE_STATUSES = {"active", "queued", "blocked", "done"}


def roadmap_records(markdown):
    """Read explicit stage scope and status from the current-sequence table."""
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
                     "evidence": evidence, "status": status, "slices": []})
    return rows


def work_slice_records(markdown, valid_stage_ids):
    """Read the canonical sub-slice register; never infer progress from filenames."""
    rows = []
    errors = []
    raw_rows = []
    id_lines = {}
    in_register = False
    found_register = False
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        if line.startswith("## "):
            if in_register:
                break
            in_register = line.strip().lower() == "## work slice register"
            found_register = found_register or in_register
            continue
        if not in_register or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        lowered = tuple(cell.lower() for cell in cells)
        if lowered == SLICE_HEADERS or all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        slice_id = cells[0] if cells else ""
        if slice_id:
            id_lines.setdefault(slice_id.casefold(), {"id": slice_id, "lines": []})["lines"].append(line_number)
        raw_rows.append((line_number, line, cells, slice_id.casefold()))
        if len(cells) != len(SLICE_HEADERS):
            errors.append({"line": line_number, "reason": f"expected {len(SLICE_HEADERS)} cells, found {len(cells)}",
                           "raw": line})

    duplicate_ids = {key for key, entry in id_lines.items() if len(entry["lines"]) > 1}
    if duplicate_ids:
        duplicates = "; ".join(
            f"{id_lines[key]['id']} (lines {', '.join(str(line) for line in id_lines[key]['lines'])})"
            for key in sorted(duplicate_ids)
        )
        errors.append({"line": "multiple", "reason": "duplicate slice IDs: " + duplicates,
                       "raw": "Every row with a duplicate ID is excluded from dashboard counts and normal views."})

    for line_number, line, cells, slice_id in raw_rows:
        if slice_id in duplicate_ids or len(cells) != len(SLICE_HEADERS):
            continue
        row = dict(zip(SLICE_HEADERS, cells))
        row["line number"] = line_number
        missing = [key for key in ("slice id", "stage", "sub-slice", "slice status", "goal status")
                   if not row[key]]
        if missing:
            errors.append({"line": line_number, "reason": f"missing required fields: {', '.join(missing)}",
                           "raw": line})
            continue
        row["slice status"] = row["slice status"].lower()
        row["goal status"] = row["goal status"].lower()
        invalid = []
        if row["slice status"] not in SLICE_STATUSES:
            invalid.append(f"invalid slice status: {row['slice status']}")
        if row["goal status"] not in GOAL_STATUSES:
            invalid.append(f"invalid goal status: {row['goal status']}")
        if row["stage"].casefold() != "cross-stage" and row["stage"] not in valid_stage_ids:
            invalid.append(f"unknown stage: {row['stage']}")
        if invalid:
            errors.append({"line": line_number, "reason": "; ".join(invalid), "raw": line})
            continue
        rows.append(row)
    if not found_register:
        errors.append({"line": "source", "reason": "missing `## Work slice register` section",
                       "raw": "No session assignments were inferred."})
    return rows, errors


def current_resource_snapshot(directory):
    """Use the latest explicitly marked snapshot, not the first historical one."""
    try:
        lines = (directory / "resources.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return "Resource ledger unavailable. Verify ownership before acting."
    starts = [index for index, line in enumerate(lines)
              if line.startswith("## Current resource snapshot")]
    if not starts:
        return "Current resource snapshot missing. Verify ownership before acting."
    start = starts[-1]
    end = next((index for index in range(start + 1, len(lines))
                if lines[index].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def current_work_slice_register(directory):
    """Read manager-maintained assignment state from the shared coordination board."""
    path = directory / "work-slices.md"
    try:
        text = path.read_text(encoding="utf-8")
        modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )
    except (OSError, UnicodeError) as error:
        return None, f"Shared work-slice register unavailable at {path}: {error}"
    return text, f"Shared coordination register {path}; file modified {modified}"


def manager_queue(directory):
    """Read manager-owned ad hoc work that must survive session/context changes."""
    path = directory / "manager-queue.md"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )
    except (OSError, UnicodeError) as error:
        return None, f"Manager queue unavailable at {path}: {error}", ["queue file could not be read"]

    rows = []
    in_queue = False
    seen_headers = False
    errors = []
    for line_number, line in enumerate(lines, start=1):
        if line.startswith("## "):
            if in_queue:
                break
            in_queue = line.strip().lower() == "## manager queue"
            continue
        if not in_queue or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        lowered = tuple(cell.casefold() for cell in cells)
        if lowered in (MANAGER_QUEUE_HEADERS, LEGACY_MANAGER_QUEUE_HEADERS):
            seen_headers = True
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if len(cells) == len(MANAGER_QUEUE_HEADERS):
            row = dict(zip(MANAGER_QUEUE_HEADERS, cells))
        elif len(cells) == len(LEGACY_MANAGER_QUEUE_HEADERS):
            legacy = dict(zip(LEGACY_MANAGER_QUEUE_HEADERS, cells))
            row = {
                "id": legacy["id"],
                "status": legacy["status"],
                "work item": legacy["work item"],
                "why it matters": legacy["why it matters"],
                "next action": legacy["next action / clears when"],
                "clears when": "Not separately recorded in this legacy row.",
                "verified at (utc)": legacy["verified at (utc)"],
            }
        else:
            errors.append(
                f"line {line_number}: expected 7 cells (or legacy 6), found {len(cells)}"
            )
            continue
        row["status"] = row["status"].casefold()
        missing = [field for field in (
            "id", "status", "work item", "why it matters",
            "next action", "clears when", "verified at (utc)",
        ) if not row[field]]
        if missing:
            errors.append(f"line {line_number}: missing {', '.join(missing)}")
        elif row["status"] not in MANAGER_QUEUE_STATUSES:
            errors.append(f"line {line_number}: invalid status {row['status']}")
        else:
            rows.append(row)
    if not in_queue or not seen_headers:
        errors.append("manager queue section or table header is missing")
    return rows, f"Manager queue {path}; file modified {modified}", errors


def manager_queue_card(rows, source, errors):
    """Render durable manager tasks without presenting them as worker goals."""
    if rows is None or errors:
        reason = "; ".join(errors) if errors else "source unavailable"
        label, badge_class = "Needs check", "goal-blocked"
        items = f'<p class="session-warning">Manager queue needs attention: {escape(reason)}</p>'
        done = []
    else:
        active = [row for row in rows if row["status"] == "active"]
        blocked = [row for row in rows if row["status"] == "blocked"]
        queued = [row for row in rows if row["status"] == "queued"]
        done = [row for row in rows if row["status"] == "done"]
        if active:
            label, badge_class = "Working", "goal-active"
        elif blocked:
            label, badge_class = "Blocked", "goal-blocked"
        elif queued:
            label, badge_class = "Queued", "goal-assigned"
        else:
            label, badge_class = "Idle", "goal-idle"
        open_rows = [row for row in rows if row["status"] != "done"]
        if open_rows:
            task_items = []
            for row in open_rows:
                task_items.append(
                    '<li class="manager-task"><div class="manager-task-head">'
                    f'<strong>{escape(row["work item"])}</strong>{badge(row["status"])}</div>'
                    '<details><summary>Why and next step</summary>'
                    f'<p>{escape(row["why it matters"])}</p>'
                    f'<p><strong>Next:</strong> {escape(row["next action"])}</p>'
                    f'<p><strong>Clears when:</strong> {escape(row["clears when"])}</p>'
                    '</details></li>'
                )
            items = '<ul class="manager-task-list">' + "".join(task_items) + '</ul>'
        else:
            items = '<p class="session-empty">No queued manager work</p>'
    completed = (
        '<details class="manager-completed"><summary>Completed manager work '
        f'({len(done)})</summary><ul>' + "".join(
            f'<li>{escape(row["work item"])} <span>{escape(row["verified at (utc)"])}</span></li>'
            for row in done
        ) + '</ul></details>'
        if done else ""
    )
    freshness = f'<small class="manager-source">{escape(source)}</small>'
    return (
        '<article class="session-card manager-card"><div class="session-head">'
        '<h3>Session Manager</h3>'
        f'<span class="badge {badge_class}">{label}</span></div>'
        '<p class="manager-label">Ad hoc queue, separate from worker goals</p>'
        f'{items}{completed}{freshness}</article>'
    )


def canonical_roadmap():
    """Read fetched main, or the working tree when explicitly previewing a change."""
    if os.environ.get("SURVIVAL_DASHBOARD_ROADMAP_SOURCE", "main").lower() == "checkout":
        try:
            revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                      check=True, capture_output=True, text=True).stdout.strip()
            status = subprocess.run(["git", "status", "--porcelain", "--", str(ROADMAP)], cwd=ROOT,
                                    check=True, capture_output=True, text=True).stdout.strip()
            working_tree = " with uncommitted roadmap changes" if status else ""
            return ROADMAP.read_text(encoding="utf-8"), (
                f"Local checkout preview at {revision}{working_tree}; not merged"
            )
        except (OSError, subprocess.CalledProcessError, UnicodeError) as error:
            return None, f"Local checkout preview unavailable: {error}"
    try:
        revision = subprocess.run(["git", "rev-parse", "refs/remotes/origin/main"], cwd=ROOT,
                                  check=True, capture_output=True, text=True).stdout.strip()
        body = subprocess.run(["git", "show", f"{revision}:.agents/roadmaps/version-two/roadmap.md"], cwd=ROOT,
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
        current = {}
        for line in roster.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = [cell.strip() for cell in line.split("|", 1)]
            if len(cells) == 2 and cells[0] and cells[1]:
                current[cells[1]] = cells[0]
            else:
                current[cells[0]] = "Session ID unavailable"
    except (OSError, UnicodeError):
        return None
    if not current:
        return []
    cards = []
    for path in sorted(sessions.glob("*.md")):
        if path.name not in current:
            continue
        try:
            body = path.read_text(encoding="utf-8")
            modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        except (OSError, UnicodeError):
            cards.append({"session": current[path.name], "name": path.stem, "modified": "unknown", "path": str(path),
                          "body": "Unable to read this session card; verify with its owner."})
            continue
        cards.append({"session": current[path.name], "name": path.stem, "modified": modified.strftime("%Y-%m-%d %H:%M:%S %Z"),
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
    table = ("<table><thead><tr><th>Details</th><th>Question</th><th>Consequence</th>"
             f"<th>Recommendation</th></tr></thead><tbody>{table_rows}</tbody></table>")
    return ('<div class="question-table" role="region" aria-label="Open design questions table" '
            f'tabindex="0">{table}</div>')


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


def render_dashboard(view="stages"):
    if view not in {"stages", "sessions"}:
        view = "stages"
    roadmap_text, roadmap_source = canonical_roadmap()
    if roadmap_text is None:
        roadmap_text = ""
    roadmap = roadmap_records(roadmap_text)
    valid_stage_ids = {row["stage_id"] for row in roadmap}
    register_text, register_source = current_work_slice_register(COORDINATION)
    if register_text is None:
        slices = []
        register_errors = [{"line": "source", "reason": "shared register could not be read",
                            "raw": register_source}]
    else:
        slices, register_errors = work_slice_records(register_text, valid_stage_ids)
    for item in slices:
        stage_id = re.search(r"\d+", item["stage"])
        if stage_id:
            target = next((row for row in roadmap if row["stage_id"] == stage_id.group()), None)
            if target:
                target["slices"].append(item)
    cross_stage_slices = [item for item in slices
                          if not re.search(r"\d+", item["stage"])]
    sessions = session_cards(COORDINATION)
    manager_work, manager_queue_source, manager_queue_errors = manager_queue(COORDINATION)
    manager_card_html = manager_queue_card(manager_work, manager_queue_source, manager_queue_errors)
    questions = design_question_table(design_questions(COORDINATION))
    resources = current_resource_snapshot(COORDINATION)
    generated = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    source_match = re.search(r"\b[0-9a-f]{40}\b", roadmap_source)
    source_sha = source_match.group() if source_match else "unknown"
    def slice_display_status(item):
        """Collapse handoff bookkeeping into the four useful roadmap states."""
        lifecycle = item["slice status"]
        goal = item["goal status"]
        if lifecycle == "merged":
            return "done"
        if lifecycle == "blocked" or goal == "blocked":
            return "blocked"
        if lifecycle == "active" and goal == "active":
            return "active"
        return "pending"

    stage_slices = [item for item in slices if item["stage"].casefold() != "cross-stage"]

    def slice_card(item):
        status = slice_display_status(item)
        session = item["assigned session"] or "Unassigned"
        owner_card = item["owner card"] or "No owner card recorded"
        blocker = item["blocker / clears when"]
        goal = item["current goal"] or "No current goal recorded"
        evidence = item["evidence"] or "No acceptance evidence recorded."
        details = (
            f'<details class="slice-details"><summary>Details</summary>'
            f'<p><strong>Slice:</strong> {escape(item["slice id"])}</p>'
            f'<p><strong>Goal:</strong> {escape(goal)}</p>'
            f'{f"<p><strong>Blocker / next step:</strong> {escape(blocker)}</p>" if blocker else ""}'
            f'<p><strong>Evidence:</strong> {escape(evidence)}</p>'
            f'<p><strong>Owner:</strong> {escape(session)} · {escape(owner_card)}</p>'
            f'<small>Last verified: {escape(item["verified at (utc)"] or "not recorded")}</small>'
            f'</details>'
        )
        owner = f'<span class="slice-row-owner">{escape(session)}</span>' if session != "Unassigned" else ""
        return (
            f'<li class="slice-row {status}">'
            f'<span class="slice-title">{escape(item["sub-slice"])}</span>'
            f'<span class="slice-row-status">{badge(status)}</span>'
            f'{owner}{details}</li>'
        )

    register_error_html = ""
    if register_errors:
        error_items = "".join(
            f'<li><strong>Line {escape(str(error["line"]))}:</strong> {escape(error["reason"])}'
            f'<pre>{escape(error["raw"])}</pre></li>'
            for error in register_errors
        )
        register_error_html = (
            '<aside class="register-errors" role="alert">'
            '<h2>Work-slice register needs correction</h2>'
            f'<p>{len(register_errors)} register issue(s) were found. Invalid rows are excluded; if the source is unavailable, no current assignments are inferred.</p>'
            f'<ul>{error_items}</ul></aside>'
        )

    stage_slice_counts = {
        state: sum(slice_display_status(item) == state for item in stage_slices)
        for state in ("active", "pending", "blocked", "done")
    }
    stage_cards = []
    stage_status_counts = {"active": 0, "pending": 0, "blocked": 0, "done": 0}
    for row in roadmap:
        visible_slices = [item for item in row["slices"] if slice_display_status(item) != "done"]
        done_slices = [item for item in row["slices"] if slice_display_status(item) == "done"]
        counts = {state: sum(slice_display_status(item) == state for item in row["slices"])
                  for state in ("active", "pending", "blocked", "done")}
        stage_status = {"complete": "done", "active": "active", "paused": "blocked"}.get(
            row["status"], "blocked" if counts["blocked"] else "pending"
        )
        stage_status_counts[stage_status] += 1
        active_html = "".join(slice_card(item) for item in visible_slices)
        done_html = "".join(slice_card(item) for item in done_slices)
        slice_content = (
            f'<ul class="slice-list">{active_html}</ul>' if active_html else
            '<p class="no-current-slices">No active, pending or blocked sub-slices.</p>'
        )
        if done_slices:
            slice_content += (
                f'<details class="done-slices"><summary>Completed sub-slices ({len(done_slices)})</summary>'
                f'<ul class="slice-list">{done_html}</ul></details>'
            )
        count_summary = " · ".join(
            f'{counts[state]} {state}' for state in ("active", "pending", "blocked", "done")
            if counts[state]
        ) or "No sub-slices recorded"
        stage_title = re.sub(r"^\d+\.\s*", "", row["stage"])
        scope_detail = (
            f'<details class="stage-scope"><summary>Stage scope</summary>'
            f'<p>{escape(row["scope"])}</p><p>{escape(row["evidence"])}</p></details>'
        )
        stage_cards.append(
            f'<article class="stage-card" id="stage-{escape(row["stage_id"])}">'
            f'<div class="stage-head"><div><span class="stage-id">Stage {escape(row["stage_id"])}</span>'
            f'<h3>{escape(stage_title)}</h3></div>{badge(stage_status)}</div>'
            f'<p class="stage-slice-summary">{escape(count_summary)}</p>'
            f'{slice_content}{scope_detail}</article>'
        )

    roadmap_link = (f'<a href="https://github.com/HarleyBartles/survival-simulator/blob/{source_match.group()}/.agents/roadmaps/version-two/roadmap.md">Open full roadmap, future work and history</a>'
                    if source_match and roadmap_source.startswith("Fetched origin/main") else
                    '<span class="note">This local preview is not merged; the integrated dashboard links to fetched origin/main.</span>')
    if sessions is None:
        session_html = '<p class="unknown">Session roster unavailable. Current assignments are unknown.</p>'
        session_summary = "Session status unknown"
        session_warnings = ""
        session_last_verified = "not available"
        session_freshness = session_last_verified
    else:
        session_html = ""
        by_session = {card["session"]: card for card in sessions}
        groups = {card["session"]: [] for card in sessions}
        unassigned_current = []
        unrostered_goals = {}
        owner_card_mismatches = {}
        for item in slices:
            if item["goal status"] == "unassigned":
                continue
            if item["goal status"] not in {"assigned", "active", "blocked", "idle"}:
                continue
            session_name = item["assigned session"] or ""
            if session_name == "Session Manager":
                continue
            if not session_name:
                unassigned_current.append(item)
            elif session_name in groups:
                current_card = Path(by_session[session_name]["path"]).name.casefold()
                declared_card = Path(item["owner card"].replace("\\", "/")).name.casefold()
                if declared_card and declared_card == current_card:
                    groups[session_name].append(item)
                else:
                    owner_card_mismatches.setdefault(session_name, []).append(item)
            else:
                unrostered_goals.setdefault(session_name, []).append(item)

        state_counts = {state: 0 for state in ("active", "blocked", "assigned", "idle", "needs-check", "unknown")}
        verified_values = []
        for session_name in sorted(
            groups,
            key=lambda value: (int(re.search(r"\d+", value).group()) if re.search(r"\d+", value) else 999, value),
        ):
            assigned = groups[session_name]
            mismatches = owner_card_mismatches.get(session_name, [])
            status_rows = [
                item for item in assigned
                if item["goal status"] in {"active", "blocked", "assigned", "idle"}
            ]
            status_rows.sort(key=lambda item: item["verified at (utc)"], reverse=True)
            if mismatches:
                state = "needs-check"
                focus_html = '<p class="session-empty">Work assignment needs manager verification.</p>'
            elif status_rows:
                latest_row = status_rows[0]
                tied_rows = [
                    item for item in status_rows
                    if item["verified at (utc)"] == latest_row["verified at (utc)"]
                ]
                tied_states = {item["goal status"] for item in tied_rows}
                if len(tied_states) > 1:
                    state = "needs-check"
                    focus_html = '<p class="session-empty">Work assignment needs manager verification.</p>'
                else:
                    state = latest_row["goal status"]
                    if state == "idle":
                        focus_html = '<p class="session-empty">No active assignment</p>'
                    else:
                        stage_label = (
                            "Cross-stage"
                            if latest_row["stage"].casefold() == "cross-stage"
                            else f'Stage {latest_row["stage"]}'
                        )
                        focus_html = (
                            f'<p class="session-focus"><span>{escape(stage_label)}</span>'
                            f'{escape(latest_row["sub-slice"] or latest_row["current goal"] or "Assigned work")}</p>'
                        )
            else:
                state = "unknown"
                focus_html = '<p class="session-empty">No current assignment recorded</p>'

            state_counts[state] += 1
            for item in assigned:
                if item["verified at (utc)"]:
                    verified_values.append(item["verified at (utc)"])
            badge_text = {
                "active": "Working",
                "blocked": "Blocked",
                "assigned": "Assigned",
                "idle": "Idle",
                "needs-check": "Needs check",
                "unknown": "Not recorded",
            }[state]
            badge_class = {
                "active": "goal-active",
                "blocked": "goal-blocked",
                "assigned": "goal-assigned",
                "idle": "goal-idle",
                "needs-check": "goal-blocked",
                "unknown": "unknown",
            }[state]
            session_html += (
                f'<article class="session-card"><div class="session-head"><h3>{escape(session_name)}</h3>'
                f'<span class="badge {badge_class}">{badge_text}</span></div>'
                f'<div class="session-focus-list">{focus_html}</div></article>'
            )

        if not session_html:
            session_html = '<p class="unknown">No sessions are listed.</p>'
        count_parts = [f"{len(sessions)} sessions"]
        if state_counts["active"]:
            count_parts.append(f'{state_counts["active"]} working')
        if state_counts["assigned"]:
            count_parts.append(f'{state_counts["assigned"]} assigned')
        if state_counts["blocked"]:
            count_parts.append(f'{state_counts["blocked"]} blocked')
        if state_counts["idle"]:
            count_parts.append(f'{state_counts["idle"]} idle')
        if state_counts["needs-check"] + state_counts["unknown"]:
            count_parts.append(f'{state_counts["needs-check"] + state_counts["unknown"]} need status')
        session_summary = " · ".join(count_parts)
        session_last_verified = max(verified_values, default="not recorded")
        session_freshness = session_last_verified.replace("T", " ").replace("Z", " UTC")
        warning_count = (
            len(unassigned_current)
            + len(unrostered_goals)
            + sum(map(len, owner_card_mismatches.values()))
            + len(register_errors)
        )
        session_warnings = (
            '<p class="session-warning">Some session assignments need a manager check.</p>'
            if warning_count
            else ""
        )
    cross_counts = {state: sum(slice_display_status(item) == state for item in cross_stage_slices)
                    for state in ("active", "pending", "blocked", "done")}
    cross_summary = " · ".join(
        f'{cross_counts[state]} {state}' for state in ("active", "pending", "blocked", "done")
        if cross_counts[state]
    ) or "No shared work recorded"
    cross_visible = "".join(
        slice_card(item) for item in cross_stage_slices if slice_display_status(item) != "done"
    )
    cross_done = "".join(
        slice_card(item) for item in cross_stage_slices if slice_display_status(item) == "done"
    )
    cross_stage_html = (
        f'<details class="cross-stage"><summary>Shared operational work · {escape(cross_summary)}</summary>'
        f'<ul class="slice-list">{cross_visible}</ul>'
        f'<details class="done-slices"><summary>Completed shared items ({cross_counts["done"]})</summary>'
        f'<ul class="slice-list">{cross_done}</ul></details></details>'
        if cross_stage_slices else ""
    )

    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="30">
  <title>Survival Simulator v2 roadmap</title>
  <style>
    :root {{ color-scheme: light; --ink:#18242d; --muted:#63717d; --line:#dce3e8;
      --surface:#fff; --canvas:#f4f7f8; --blue:#2475a5; --green:#22856a; --amber:#886b16; --red:#a33838; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--canvas); color:var(--ink); font:15px/1.5 system-ui,sans-serif; }}
    main {{ width:min(1320px,calc(100% - 32px)); margin:28px auto 64px; }}
    header {{ display:flex; justify-content:space-between; align-items:end; gap:20px; margin-bottom:18px; }}
    h1 {{ margin:0; font-size:clamp(26px,4vw,38px); letter-spacing:-.03em; }}
    h2 {{ margin:0 0 14px; font-size:20px; }}
    h3 {{ font-size:15px; margin:10px 0; }}
    h4 {{ font-size:14px; margin:8px 0 4px; }}
    p {{ color:var(--muted); }}
    .freshness {{ color:var(--muted); text-align:right; font-size:13px; }}
    .panel, .stage-card, .session-card {{ background:var(--surface); border:1px solid var(--line); border-radius:12px; }}
    .panel {{ padding:20px; margin:16px 0; }}
    .hero {{ padding:14px 18px; margin:0 0 14px; background:#eaf2f7; border:1px solid #d3e2eb; border-radius:12px; }}
    .hero p {{ margin:3px 0; font-size:13px; }}
    .summary {{ display:flex; gap:8px; flex-wrap:wrap; margin:0 0 14px; }}
    .summary span {{ background:var(--surface); border:1px solid var(--line); border-radius:8px; padding:7px 10px; font-size:12px; }}
    .panel-head {{ display:flex; justify-content:space-between; align-items:baseline; gap:12px; }}
    .panel-head p {{ margin:0; font-size:13px; }}
    .stage-grid {{ display:grid; grid-template-columns:1fr; gap:12px; }}
    .stage-card, .session-card {{ padding:15px; }}
    .stage-head {{ display:flex; align-items:center; justify-content:space-between; gap:12px; }}
    .stage-id {{ font-weight:700; color:var(--blue); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .stage-head h3 {{ margin:2px 0 0; font-size:18px; }}
    .stage-slice-summary {{ margin:10px 0 5px; color:var(--muted); font-size:13px; font-variant-numeric:tabular-nums; }}
    .slice-list {{ list-style:none; padding:0; margin:0; }}
    .slice-row {{ display:grid; grid-template-columns:minmax(0,1fr) auto auto auto; align-items:center; gap:8px 14px; padding:9px 4px; border-top:1px solid var(--line); }}
    .slice-title {{ min-width:0; font-size:14px; }}
    .slice-row-owner {{ color:var(--muted); font-size:12px; white-space:nowrap; }}
    .slice-details {{ margin:0; padding:0; border:0; }}
    .slice-details summary {{ font-size:11px; }}
    .slice-details[open] {{ grid-column:1/-1; }}
    .slice-details p {{ margin:5px 0; font-size:12px; overflow-wrap:anywhere; }}
    .slice-details small {{ color:var(--muted); }}
    .done-slices {{ margin-top:8px; }}
    .done-slices summary, .stage-scope summary {{ padding:5px 0; }}
    .stage-scope {{ margin-top:8px; }}
    .stage-scope p {{ font-size:13px; margin:7px 0; }}
    .no-current-slices {{ margin:8px 0; color:var(--muted); font-size:13px; }}
    .slice-row .badge.active {{ background:#d9ecf7; color:#124f73; }}
    .slice-row .badge.pending {{ background:#f4f0e5; color:#796018; }}
    .slice-row .badge.blocked {{ background:#f6dedd; color:#782424; }}
    .slice-row .badge.done {{ background:#e4f4ed; color:#176849; }}
    .stage-meta {{ color:var(--muted); font-size:12px; text-align:right; }}
    .unknown {{ border:1px dashed var(--line); padding:10px; border-radius:8px; font-size:13px; }}
    .mismatch-note {{ background:#fff4e5; border:1px solid #dcae5a; border-radius:8px; padding:8px 10px; font-size:12px; }}
    .register-errors {{ background:#fff4e5; border:1px solid #dcae5a; border-radius:10px; padding:14px 18px; margin:14px 0; }}
    .register-errors h2 {{ margin:0 0 8px; }}
    .register-errors li {{ margin:8px 0; }}
    .session-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }}
    .session-card {{ padding:18px; min-height:116px; }}
    .session-head {{ margin-bottom:10px; }}
    .session-head h3 {{ margin:0; font-size:16px; }}
    .manager-card {{ border-color:#9db5c4; background:#fbfdfe; }}
    .manager-label,.manager-source {{ display:block; margin:0 0 8px; color:var(--muted); font-size:11px; }}
    .manager-task-list {{ display:grid; gap:7px; margin:8px 0; padding:0; list-style:none; }}
    .manager-task {{ border-top:1px solid var(--line); padding-top:7px; }}
    .manager-task-head {{ display:flex; justify-content:space-between; align-items:center; gap:8px; font-size:13px; }}
    .manager-task details {{ margin-top:3px; }}
    .manager-task summary,.manager-completed summary {{ cursor:pointer; color:var(--muted); font-size:12px; }}
    .manager-task p {{ margin:5px 0; font-size:12px; }}
    .manager-completed {{ border-top:1px solid var(--line); margin-top:8px; padding-top:7px; }}
    .manager-completed ul {{ margin:6px 0 0; padding-left:18px; color:var(--muted); font-size:11px; }}
    .manager-completed li span {{ float:right; }}
    .manager-source {{ margin:8px 0 0; overflow-wrap:anywhere; }}
    .session-focus-list {{ min-width:0; }}
    .session-focus {{ margin:0; color:var(--ink); font-size:14px; overflow-wrap:anywhere; }}
    .session-focus span {{ display:block; margin-bottom:3px; color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.04em; }}
    .session-empty {{ margin:0; color:var(--muted); font-size:14px; }}
    .session-summary {{ margin:0 0 14px; color:var(--muted); font-size:13px; }}
    .session-warning {{ margin:0 0 14px; color:var(--red); font-size:13px; }}
    .question-table {{ max-width:100%; overflow-x:auto; }}
    .question-table:focus-visible {{ outline:3px solid #edb849; outline-offset:2px; }}
    .question-table table {{ min-width:680px; }}
    .view-tabs {{ display:flex; gap:8px; margin:0 0 14px; }}
    .view-tabs a {{ border:1px solid var(--line); background:var(--surface); border-radius:8px; padding:9px 14px; color:var(--ink); font:inherit; text-decoration:none; }}
    .view-tabs a[aria-current="page"] {{ background:#174c6b; border-color:#174c6b; color:white; }}
    .view-tabs a:focus-visible {{ outline:3px solid #edb849; outline-offset:2px; }}
    details {{ border-top:1px solid var(--line); margin-top:12px; padding-top:8px; }}
    summary {{ color:var(--muted); cursor:pointer; font-size:12px; }}
    details p {{ font-size:13px; margin:8px 0 0; }}
    pre {{ white-space:pre-wrap; overflow-wrap:anywhere; font:12px/1.45 ui-monospace,monospace; color:#43515b; }}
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
    .badge.done {{ background:#e4f4ed; color:#176849; }}
    .badge.in-progress,.badge.active {{ background:#e5f2fa; color:#175f89; }}
    .badge.queued {{ background:#f4f0e5; color:#796018; }}
    .badge.todo,.badge.pending {{ background:#f4f0e5; color:#796018; }}
    .badge.future {{ background:#f0ebf6; color:#685085; }}
    .badge.blocked {{ background:#fae9e8; color:#8a3030; }}
    .badge.goal-assigned {{ background:#f4f0e5; color:#796018; }}
    .badge.goal-active {{ background:#d9ecf7; color:#124f73; }}
    .badge.goal-blocked {{ background:#f6dedd; color:#782424; }}
    .badge.goal-idle {{ background:#edf1f4; color:#586773; }}
    .badge.handed-off {{ background:#eeeafa; color:#5b4b83; }}
    .badge.merged {{ background:#e4f4ed; color:#176849; }}
    .badge.unknown {{ background:#edf1f4; color:#586773; }}
    .note {{ font-size:12px; color:var(--muted); margin:12px 0 0; }}
    @media(max-width:760px) {{
      header {{ align-items:start; flex-direction:column; }}
      .freshness {{ text-align:left; }}
      .stage-grid, .session-grid {{ grid-template-columns:1fr; }}
      .panel {{ padding:14px; }}
      .panel-head {{ align-items:start; flex-direction:column; }}
      th,td {{ padding:8px 5px; }}
      table {{ font-size:12px; }}
      .slice-row {{ grid-template-columns:minmax(0,1fr) auto; }}
      .slice-row-owner {{ grid-column:1; grid-row:2; }}
      .slice-row-status {{ grid-column:2; grid-row:1; }}
      .slice-details {{ grid-column:2; grid-row:2; }}
      .slice-details[open] {{ grid-column:1/-1; grid-row:auto; }}
    }}
  </style>
</head>
<body>
<main>
  <header>
    <div>{'<p>Survival Simulator · manager board</p>' if view == "stages" else ''}<h1>{'Current sessions' if view == "sessions" else 'Roadmap stages'}</h1></div>
    <div class="freshness">{'Latest assignment update ' + escape(session_freshness) if view == "sessions" else '<span class=\"stage-meta\">Main ' + escape(source_sha[:8] if source_match else "unavailable") + ' · updated ' + escape(generated) + ' · refreshes every 30 seconds</span>'}</div>
  </header>
  <section class="hero" {'hidden' if view == "sessions" else ""}>
    <p><strong>{len(roadmap)} stages</strong> · {stage_status_counts['active']} active · {stage_status_counts['pending']} pending · {stage_status_counts['blocked']} blocked · {stage_status_counts['done']} done</p>
    <p><strong>{len(stage_slices)} sub-slices</strong> · {stage_slice_counts['active']} active · {stage_slice_counts['pending']} pending · {stage_slice_counts['blocked']} blocked · {stage_slice_counts['done']} done</p>
  </section>
  <nav class="view-tabs" aria-label="Roadmap dashboard view">
    <a id="tab-stages" href="/?view=stages" {'aria-current="page"' if view == "stages" else ""}>Stages</a>
    <a id="tab-sessions" href="/?view=sessions" {'aria-current="page"' if view == "sessions" else ""}>Sessions</a>
  </nav>
  {register_error_html if view == "stages" else ''}
  <section id="panel-stages" class="panel" aria-labelledby="tab-stages" {'hidden' if view != "stages" else ""}>
    <div class="panel-head"><h2>Stages and sub-slices</h2><p>Status is rolled up from the roadmap and current work-slice register. Completed rows are grouped below each stage.</p></div>
    <div class="stage-grid">{''.join(stage_cards)}</div>
    {cross_stage_html}
    <details class="stage-scope source-details"><summary>Sources and resource custody</summary><p>{escape(roadmap_source)}</p><p>{escape(register_source)}</p><p>{escape(str(ROOT))}</p><pre>{escape(resources)}</pre><p>{roadmap_link}</p></details>
  </section>
  <section id="panel-sessions" class="panel" aria-labelledby="tab-sessions" {'hidden' if view != "sessions" else ""}>
    <p class="session-summary">{escape(session_summary)}</p>
    {session_warnings}
    <div class="session-grid">{manager_card_html}{session_html}</div>
  </section>
  {'<section class="panel" aria-labelledby="open-design-questions"><div class="panel-head"><h2 id="open-design-questions">Open design questions</h2><p>The recommendation becomes a revisable working default after the response window.</p></div>' + questions + '</section>' if view in ("stages", "sessions") else ''}
</main>
</body>
</html>'''


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        request = urlsplit(self.path)
        if request.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        view = parse_qs(request.query).get("view", ["stages"])[0]
        content = render_dashboard(view).encode("utf-8")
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
