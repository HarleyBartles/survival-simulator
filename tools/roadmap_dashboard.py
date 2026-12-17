"""Build a safe, structured snapshot for the React manager dashboard.

The dashboard endpoint exposes only allowlisted data from fetched ``origin/main``
and current shared coordination records. It does not read the resource ledger.
"""

from datetime import datetime
from pathlib import Path
import os
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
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


def canonical_roadmap(source=None):
    """Read fetched main, or the working tree when explicitly previewing a change."""
    preview = source == "checkout" or (
        source is None and os.environ.get("SURVIVAL_DASHBOARD_ROADMAP_SOURCE", "main").lower() == "checkout"
    )
    if preview:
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


LOCAL_PATH_PATTERNS = (
    re.compile(r"(?:\b[A-Za-z]:[\\/]|\\\\[^\\\s]+\\[^\\\s]+)[^\s|<>]*"),
    re.compile(r"(?<![:/\w])/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+"),
    re.compile(r"(?<![\w])~[\\/][^\s|<>]*"),
    re.compile(r"(?<![\w])(?:\.\.?[\\/])+(?:[^\s|<>]+)"),
)
SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Za-z0-9_-]*(?:api[_ -]?key|token|secret|password|credential)[A-Za-z0-9_-]*)\s*[:=]\s*[^\s,;|]+"
)


def _safe_display_text(value):
    """Keep shared-register display text while preventing path disclosure."""
    text = str(value or "").replace("\x00", "")
    for pattern in LOCAL_PATH_PATTERNS:
        text = pattern.sub("[local path omitted]", text)
    return SENSITIVE_ASSIGNMENT.sub(r"\1=[redacted]", text)


def _modified_at(path):
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    except OSError:
        return None


def _warning(code, message, line=None):
    result = {"code": code, "message": message}
    if isinstance(line, int):
        result["line"] = line
    return result


def _safe_work_slice_warnings(errors):
    warnings = []
    for error in errors:
        reason = str(error.get("reason", "")).casefold()
        line = error.get("line")
        if "missing `## work slice register`" in reason:
            code, message = "missing_register_section", "Work-slice register section is missing."
        elif "duplicate slice ids" in reason:
            code, message = "duplicate_slice_ids", "Rows with duplicate slice IDs were excluded."
        elif "expected" in reason and "cells" in reason:
            code, message = "invalid_row", "A malformed work-slice row was excluded."
        elif "missing required fields" in reason:
            code, message = "invalid_row", "A work-slice row missing required fields was excluded."
        else:
            code, message = "invalid_row", "An invalid work-slice row was excluded."
        warnings.append(_warning(code, message, line if isinstance(line, int) else None))
    return warnings


def _safe_queue_warnings(errors):
    warnings = []
    for error in errors:
        match = re.match(r"line (\d+):", str(error))
        line = int(match.group(1)) if match else None
        if "section or table header is missing" in str(error):
            code, message = "invalid_queue", "Manager queue section or table header is missing."
        else:
            code, message = "invalid_queue", "An invalid manager-queue row was excluded."
        warnings.append(_warning(code, message, line))
    return warnings


def _design_question_snapshot(directory):
    path = directory / "design-questions.md"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None, [_warning("source_unavailable", "Open design-question source is unavailable.")]
    rows = []
    warnings = []
    in_open_section = False
    for line_number, line in enumerate(lines, start=1):
        if line.startswith("## "):
            if in_open_section:
                break
            in_open_section = line.strip().lower() == "## open questions"
            continue
        if not in_open_section or not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        lowered = [cell.lower() for cell in cells]
        if lowered == ["details", "question", "consequence", "recommendation"]:
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if len(cells) != 4:
            warnings.append(_warning("invalid_row", "A malformed design-question row was excluded.", line_number))
            continue
        rows.append(dict(zip(("details", "question", "consequence", "recommendation"),
                             (_safe_display_text(cell) for cell in cells))))
    if not in_open_section:
        return None, [_warning("missing_question_section", "Open design-question section is missing.")]
    return rows, warnings


def _session_roster(directory):
    roster = directory / "current-sessions.txt"
    if not (directory / "sessions").is_dir():
        return None
    try:
        lines = roster.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    entries = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cells = [cell.strip() for cell in line.split("|", 1)]
        if len(cells) == 2 and cells[0] and cells[1]:
            entries.append({"session": cells[0], "owner_card": cells[1]})
        else:
            entries.append({"session": cells[0] or "Session ID unavailable", "owner_card": ""})
    return entries


def _slice_display_status(item):
    lifecycle = item["slice status"]
    goal = item["goal status"]
    if lifecycle == "merged":
        return "done"
    if lifecycle == "blocked" or goal == "blocked":
        return "blocked"
    if lifecycle == "active" and goal == "active":
        return "active"
    return "pending"


def _snapshot_slice(item):
    return {
        "slice_id": _safe_display_text(item["slice id"]),
        "stage": _safe_display_text(item["stage"]),
        "sub_slice": _safe_display_text(item["sub-slice"]),
        "lifecycle_status": item["slice status"],
        "goal_status": item["goal status"],
        "status": _slice_display_status(item),
        "current_goal": _safe_display_text(item["current goal"]),
        "assigned_session": _safe_display_text(item["assigned session"]),
        "evidence": _safe_display_text(item["evidence"]),
        "blocker": _safe_display_text(item["blocker / clears when"]),
        "verified_at": _safe_display_text(item["verified at (utc)"]),
    }


def build_dashboard_snapshot(coordination_root=None):
    """Compose a path-free, allowlisted dashboard view from current sources."""
    directory = Path(COORDINATION if coordination_root is None else coordination_root)
    generated = datetime.now().astimezone().isoformat(timespec="seconds")
    roadmap_text, roadmap_source = canonical_roadmap(source="main")
    roadmap_revision_match = re.search(r"\b[0-9a-f]{40}\b", roadmap_source or "")
    roadmap_rows = roadmap_records(roadmap_text or "")
    roadmap_available = roadmap_text is not None and bool(roadmap_rows)
    roadmap_warnings = []
    if not roadmap_available:
        roadmap_warnings.append(_warning("roadmap_unavailable", "Fetched roadmap source is unavailable or has no valid stages."))

    register_text, _register_source = current_work_slice_register(directory)
    valid_stage_ids = {row["stage_id"] for row in roadmap_rows}
    if register_text is None:
        slices = []
        slice_warnings = [_warning("source_unavailable", "Work-slice register is unavailable.")]
        register_available = False
    else:
        slices, errors = work_slice_records(register_text, valid_stage_ids)
        slice_warnings = _safe_work_slice_warnings(errors)
        register_available = not any(
            error.get("line") == "source" and "missing `## work slice register`" in error.get("reason", "")
            for error in errors
        )
    snapshots = [_snapshot_slice(item) for item in slices]
    stage_slices = [item for item in snapshots if item["stage"].casefold() != "cross-stage"]
    cross_slices = [item for item in snapshots if item["stage"].casefold() == "cross-stage"]

    status_names = ("active", "pending", "blocked", "done")
    for row in roadmap_rows:
        row_slices = [item for item in snapshots if item["stage"] == row["stage_id"]]
        row["slices"] = row_slices
        row["slice_counts"] = ({status: sum(item["status"] == status for item in row_slices)
                                for status in status_names} if register_available else None)
        row["stage_status"] = {"complete": "done", "active": "active", "paused": "blocked"}.get(
            row["status"], "blocked" if register_available and row["slice_counts"]["blocked"] else "pending")
        row["stage"] = _safe_display_text(row["stage"])
        row["scope"] = _safe_display_text(row["scope"])
        row["evidence"] = _safe_display_text(row["evidence"])
    stage_status_counts = {status: sum(row["stage_status"] == status for row in roadmap_rows)
                           for status in ("active", "pending", "blocked", "done")}

    work_status_counts = ({status: sum(item["status"] == status for item in snapshots)
                           for status in status_names} if register_available else None)
    work_slice_snapshot = {
        "available": register_available,
        "status_counts": work_status_counts,
        "stage_status_counts": {
            row["stage_id"]: {status: row["slice_counts"][status] for status in status_names}
            for row in roadmap_rows
        } if register_available else None,
        "items": stage_slices,
        "cross_stage_items": cross_slices,
        "warnings": slice_warnings,
        "freshness": _modified_at(directory / "work-slices.md"),
    }

    roster = _session_roster(directory)
    card_entries = session_cards(directory) if roster is not None else None
    if roster is None:
        session_snapshot = {
            "available": False, "summary": "Session status unknown", "status_counts": {},
            "items": [], "warnings": [_warning("source_unavailable", "Session roster or cards directory is unavailable.")],
            "freshness": None,
        }
    else:
        cards_by_session = {card["session"]: card for card in (card_entries or [])}
        session_items = []
        session_warnings = []
        for entry in roster:
            session_name = _safe_display_text(entry["session"])
            card = cards_by_session.get(entry["session"])
            current_card = Path(card["path"]).name.casefold() if card else ""
            declared_card = Path(entry["owner_card"].replace("\\", "/")).name.casefold()
            assigned = [item for item in slices
                        if item["assigned session"] == entry["session"]
                        and item["goal status"] in {"active", "blocked", "assigned", "idle"}
                        and entry["session"] != "Session Manager"]
            matched = []
            mismatched = []
            for item in assigned:
                if declared_card and declared_card == current_card and item["owner card"].replace("\\", "/").split("/")[-1].casefold() == current_card:
                    matched.append(item)
                else:
                    mismatched.append(item)
            if not card:
                session_warnings.append(_warning("owner_card_missing", "A rostered owner card is missing."))
            if mismatched:
                session_warnings.append(_warning("owner_card_mismatch", "A work-slice owner card does not match the current roster card."))
            if card and not declared_card:
                session_warnings.append(_warning("owner_card_unrecorded", "A roster entry has no owner-card filename."))
            status_rows = sorted(matched, key=lambda item: item["verified at (utc)"], reverse=True)
            if mismatched:
                state, focus, verified = "needs_check", "Work assignment needs manager verification.", None
            elif status_rows:
                latest = status_rows[0]
                tied = [item for item in status_rows if item["verified at (utc)"] == latest["verified at (utc)"]]
                if len({item["goal status"] for item in tied}) > 1:
                    state, focus, verified = "needs_check", "Work assignment needs manager verification.", latest["verified at (utc)"] or None
                else:
                    state = latest["goal status"]
                    focus = ("No active assignment" if state == "idle" else
                             ("Cross-stage: " if latest["stage"].casefold() == "cross-stage" else f"Stage {latest['stage']}: ")
                             + (latest["sub-slice"] or latest["current goal"] or "Assigned work"))
                    verified = latest["verified at (utc)"] or None
            else:
                state, focus, verified = "unknown", "No current assignment recorded", None
            session_items.append({"session": session_name, "status": state,
                                  "focus": _safe_display_text(focus), "verified_at": verified})
        unrostered = [item for item in slices if item["assigned session"]
                      and item["assigned session"] not in {entry["session"] for entry in roster}
                      and item["goal status"] in {"active", "blocked", "assigned", "idle"}
                      and item["assigned session"] != "Session Manager"]
        unassigned = [item for item in slices if not item["assigned session"]
                      and item["goal status"] in {"active", "blocked", "assigned", "idle"}]
        if unrostered:
            session_warnings.append(_warning("unrostered_assignment", "Work is assigned to a session absent from the current roster."))
        if unassigned:
            session_warnings.append(_warning("unassigned_work", "Current work has no assigned session."))
        session_warnings.extend(slice_warnings)
        session_status_counts = {status: sum(item["status"] == status for item in session_items)
                                 for status in ("active", "blocked", "assigned", "idle", "needs_check", "unknown")}
        count_parts = [f"{len(session_items)} sessions"]
        for state, label in (("active", "working"), ("assigned", "assigned"), ("blocked", "blocked"),
                             ("idle", "idle"), ("needs_check", "need status"), ("unknown", "need status")):
            if session_status_counts[state]:
                count_parts.append(f"{session_status_counts[state]} {label}")
        verified_values = [item["verified_at"] for item in session_items if item["verified_at"]]
        session_snapshot = {
            "available": True,
            "summary": " · ".join(count_parts),
            "status_counts": session_status_counts,
            "items": session_items,
            "warnings": session_warnings,
            "freshness": max(verified_values, default=None),
        }

    queue_rows, _queue_source, queue_errors = manager_queue(directory)
    queue_warnings = _safe_queue_warnings(queue_errors)
    queue_available = queue_rows is not None and not queue_errors
    queue_rows = queue_rows if queue_available else []
    queue_snapshot = {
        "available": queue_available,
        "status_counts": {status: sum(row["status"] == status for row in queue_rows)
                          for status in ("active", "queued", "blocked", "done")},
        "items": [{
            "status": row["status"], "work_item": _safe_display_text(row["work item"]),
            "why_it_matters": _safe_display_text(row["why it matters"]),
            "next_action": _safe_display_text(row["next action"]),
            "clears_when": _safe_display_text(row["clears when"]),
        } for row in queue_rows if row["status"] != "done"],
        "completed": [{"work_item": _safe_display_text(row["work item"]),
                       "verified_at": _safe_display_text(row["verified at (utc)"])}
                      for row in queue_rows if row["status"] == "done"],
        "warnings": queue_warnings if queue_rows is not None else [
            _warning("source_unavailable", "Manager queue source is unavailable.")],
        "freshness": _modified_at(directory / "manager-queue.md") if queue_available else None,
    }
    if not queue_available and not queue_snapshot["warnings"]:
        queue_snapshot["warnings"] = [_warning("invalid_queue", "Manager queue needs verification.")]

    question_rows, question_warnings = _design_question_snapshot(directory)
    question_snapshot = {
        "available": question_rows is not None,
        "items": question_rows or [],
        "warnings": question_warnings,
        "freshness": _modified_at(directory / "design-questions.md") if question_rows is not None else None,
    }

    return {
        "generated_at": generated,
        "roadmap": {
            "available": roadmap_available,
            "revision": roadmap_revision_match.group() if roadmap_revision_match else None,
            "source": "Fetched origin/main" if roadmap_revision_match else "Fetched origin/main unavailable",
            "stages": roadmap_rows,
            "status_counts": stage_status_counts,
            "cross_stage_slices": cross_slices,
            "warnings": roadmap_warnings,
        },
        "work_slices": work_slice_snapshot,
        "sessions": session_snapshot,
        "manager_queue": queue_snapshot,
        "design_questions": question_snapshot,
        "sources": {
            "roadmap_revision": roadmap_revision_match.group() if roadmap_revision_match else None,
            "generated_at": generated,
            "work_slices_modified_at": _modified_at(directory / "work-slices.md"),
            "sessions_roster_modified_at": _modified_at(directory / "current-sessions.txt"),
            "manager_queue_modified_at": _modified_at(directory / "manager-queue.md"),
            "design_questions_modified_at": _modified_at(directory / "design-questions.md"),
        },
    }
