"""Build a safe, structured snapshot for the React manager dashboard.

The dashboard endpoint exposes only allowlisted data from fetched ``origin/main``
and current shared coordination records. It does not read the resource ledger.
"""

from datetime import datetime, timezone
from pathlib import Path
import os
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
ROADMAP = ROOT / ".agents" / "roadmaps" / "version-two" / "roadmap.md"
COORDINATION = Path(os.environ.get("SURVIVAL_COORDINATION_ROOT", "Z:/_agent-scratch/survival-simulator/roadmap-coordination"))
ROADMAP_HEADERS = ("stage", "purpose", "next outcome", "scope and dependencies", "status")
SLICE_HEADERS = ("slice id", "stage", "sub-slice", "slice status",
                 "dependency / clears when", "evidence", "verified at (utc)")
LEGACY_SLICE_HEADERS = ("slice id", "stage", "sub-slice", "slice status", "current goal",
                        "goal status", "assigned session", "owner card", "evidence",
                        "blocker / clears when", "verified at (utc)")
SLICE_STATUSES = {"todo", "active", "blocked", "handed off", "merged"}
ROADMAP_STATUSES = {"active", "paused", "pending", "complete", "future"}
MANAGER_QUEUE_HEADERS = ("id", "status", "work item", "why it matters",
                         "next action", "clears when", "verified at (utc)",
                         "roadmap / pr association")
CURRENT_MANAGER_QUEUE_HEADERS = MANAGER_QUEUE_HEADERS[:-1]
LEGACY_MANAGER_QUEUE_HEADERS = ("id", "status", "work item", "why it matters",
                                "next action / clears when", "verified at (utc)")
MANAGER_QUEUE_STATUSES = {"active", "queued", "blocked", "done"}
CHECKPOINT_FIELDS = (
    "Session status", "Goal status", "Goal", "Stage", "Slice", "Current work",
    "Next action", "Branch", "Worktree", "PR", "Blocker", "Clears when",
    "Verified at (UTC)", "Notes",
)
SESSION_STATUSES = {"working", "blocked", "idle", "unknown"}
GOAL_STATUSES = {"active", "blocked", "paused", "complete", "none", "unknown"}


def roadmap_records(markdown):
    """Read explicit stage purpose, next outcome, scope, and status."""
    return _roadmap_records(markdown)[0]


def _roadmap_records(markdown):
    rows = []
    errors = []
    in_table = False
    found_table = False
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        if line.startswith("## Current sequence"):
            in_table = True
            found_table = True
            continue
        if in_table and line.startswith("## "):
            break
        if not in_table:
            continue
        if not line.strip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        lowered = tuple(cell.casefold() for cell in cells)
        if lowered == ROADMAP_HEADERS or all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        stage = cells[0] if cells else ""
        stage_match = re.match(r"^(\d+)\.", stage)
        if not stage_match:
            errors.append({"line": line_number, "reason": "invalid stage identifier"})
            continue
        if len(cells) != len(ROADMAP_HEADERS):
            errors.append({"line": line_number, "reason": "invalid roadmap row width"})
            rows.append({"stage": stage, "stage_id": stage_match.group(1),
                         "purpose": "unknown", "next_outcome": "unknown",
                         "scope": "unknown", "status": "unknown",
                         "status_detail": "unknown", "owner_work": [],
                         "manager_queue": []})
            continue
        _, purpose, next_outcome, scope, status_text = cells
        missing = [name for name, value in (("purpose", purpose), ("next outcome", next_outcome),
                                             ("scope", scope), ("status", status_text)) if not value]
        for name in missing:
            errors.append({"line": line_number, "reason": f"missing roadmap {name}"})
        purpose = purpose or "unknown"
        next_outcome = next_outcome or "unknown"
        scope = scope or "unknown"
        status_text = status_text or "unknown"
        status_match = re.match(r"^(active|paused|pending|complete|future)(?::|[,;.]|$)",
                                status_text.casefold())
        status = status_match.group(1) if status_match else "unknown"
        if not status_match:
            errors.append({"line": line_number, "reason": "invalid roadmap status"})
        rows.append({"stage": stage, "stage_id": stage_match.group(1),
                     "purpose": purpose, "next_outcome": next_outcome,
                     "scope": scope, "status": status,
                     "status_detail": status_text, "owner_work": [],
                     "manager_queue": []})
    if not found_table:
        errors.append({"line": None, "reason": "missing current sequence section"})
    return rows, errors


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
        if lowered in (SLICE_HEADERS, LEGACY_SLICE_HEADERS) or all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        slice_id = cells[0] if cells else ""
        if slice_id:
            id_lines.setdefault(slice_id.casefold(), {"id": slice_id, "lines": []})["lines"].append(line_number)
        raw_rows.append((line_number, line, cells, slice_id.casefold()))
        if len(cells) not in (len(SLICE_HEADERS), len(LEGACY_SLICE_HEADERS)):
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
        if slice_id in duplicate_ids or len(cells) not in (len(SLICE_HEADERS), len(LEGACY_SLICE_HEADERS)):
            continue
        if len(cells) == len(LEGACY_SLICE_HEADERS):
            legacy = dict(zip(LEGACY_SLICE_HEADERS, cells))
            row = {"slice id": legacy["slice id"], "stage": legacy["stage"],
                   "sub-slice": legacy["sub-slice"], "slice status": legacy["slice status"],
                   "dependency / clears when": legacy["blocker / clears when"],
                   "evidence": legacy["evidence"], "verified at (utc)": legacy["verified at (utc)"]}
        else:
            row = dict(zip(SLICE_HEADERS, cells))
        row["line number"] = line_number
        missing = [key for key in ("slice id", "stage", "sub-slice", "slice status")
                   if not row[key]]
        if missing:
            errors.append({"line": line_number, "reason": f"missing required fields: {', '.join(missing)}",
                           "raw": line})
            continue
        row["slice status"] = row["slice status"].lower()
        invalid = []
        if row["slice status"] not in SLICE_STATUSES:
            invalid.append(f"invalid slice status: {row['slice status']}")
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
    header_cell_count = None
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
        if lowered in (MANAGER_QUEUE_HEADERS, CURRENT_MANAGER_QUEUE_HEADERS,
                       LEGACY_MANAGER_QUEUE_HEADERS):
            seen_headers = True
            header_cell_count = len(lowered)
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if len(cells) != header_cell_count:
            errors.append(f"line {line_number}: expected {header_cell_count or 0} cells for the declared manager queue schema, found {len(cells)}")
            continue
        if header_cell_count == len(MANAGER_QUEUE_HEADERS):
            row = dict(zip(MANAGER_QUEUE_HEADERS, cells))
        elif header_cell_count == len(CURRENT_MANAGER_QUEUE_HEADERS):
            row = dict(zip(CURRENT_MANAGER_QUEUE_HEADERS, cells))
            row["roadmap / pr association"] = ""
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
        association = _parse_queue_association(row.get("roadmap / pr association", ""))
        row.update(association)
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


def _parse_queue_association(value):
    """Parse optional manager-owned roadmap/PR metadata without guessing."""
    if not value.strip():
        return {"roadmap_stage_id": None, "pr_numbers": [], "association_valid": True,
                "association_present": False}
    match = re.fullmatch(
        r"\s*stage\s*=\s*(cross-stage|none|[1-9]\d*)\s*;\s*pr\s*=\s*(none|[1-9]\d*(?:\s*,\s*[1-9]\d*)*)\s*",
        value, re.IGNORECASE,
    )
    if not match:
        return {"roadmap_stage_id": None, "pr_numbers": [], "association_valid": False,
                "association_present": True}
    stage_id = match.group(1).casefold()
    pr_value = match.group(2).casefold()
    return {"roadmap_stage_id": None if stage_id == "none" else stage_id,
            "pr_numbers": [] if pr_value == "none" else [int(part.strip()) for part in pr_value.split(",")],
            "association_valid": True, "association_present": True}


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
                          "body": None, "readable": False})
            continue
        cards.append({"session": current[path.name], "name": path.stem, "modified": modified.strftime("%Y-%m-%d %H:%M:%S %Z"),
                      "path": str(path), "body": body, "readable": True})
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


def _safe_roadmap_warnings(errors):
    warnings = []
    for error in errors:
        reason = str(error.get("reason", ""))
        line = error.get("line")
        if "invalid roadmap status" in reason or "missing roadmap status" in reason:
            code, message = "invalid_roadmap_status", "A roadmap stage has an unknown or missing status."
        elif "missing roadmap" in reason:
            code, message = "invalid_roadmap_field", "A required roadmap stage field is missing."
        elif "missing current sequence" in reason:
            code, message = "missing_roadmap_section", "Current sequence section is missing."
        else:
            code, message = "invalid_roadmap_row", "A malformed roadmap stage row needs correction."
        warnings.append(_warning(code, message, line if isinstance(line, int) else None))
    return warnings


def _parse_owner_checkpoint(body):
    """Return only a valid, allowlisted checkpoint from an owner card."""
    lines = body.splitlines()
    headings = [index for index, line in enumerate(lines)
                if line.strip() == "## Current checkpoint (dashboard)"]
    if not headings:
        return {"state": "legacy"}
    if len(headings) != 1:
        return {"state": "malformed"}
    start = headings[0] + 1
    end = next((index for index in range(start, len(lines))
                if lines[index].startswith("## ")), len(lines))
    fields = {}
    allowed = set(CHECKPOINT_FIELDS)
    for line in lines[start:end]:
        match = re.fullmatch(r"\s*-\s*([^:]+):\s*(.*?)\s*", line)
        if not match:
            continue
        name, value = match.group(1), match.group(2)
        if name not in allowed:
            continue
        if name in fields:
            return {"state": "malformed"}
        fields[name] = value
    if set(fields) != allowed or any(not value for value in fields.values()):
        return {"state": "malformed"}

    session_status = fields["Session status"].casefold()
    goal_status = fields["Goal status"].casefold()
    if session_status not in SESSION_STATUSES or goal_status not in GOAL_STATUSES:
        return {"state": "malformed"}
    stage = fields["Stage"].casefold()
    if stage not in {"cross-stage", "none"} and not re.fullmatch(r"[1-9]\d*", stage):
        return {"state": "malformed"}
    slice_id = fields["Slice"]
    if slice_id.casefold() != "none" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slice_id):
        return {"state": "malformed"}
    verified_at = fields["Verified at (UTC)"]
    try:
        parsed_time = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
    except ValueError:
        return {"state": "malformed"}
    if parsed_time.tzinfo is None or parsed_time.utcoffset().total_seconds() != 0:
        return {"state": "malformed"}

    pr = fields["PR"]
    if pr.casefold() == "none":
        pr_number = None
        pr_base = None
        pr_head = None
    else:
        pr_match = re.fullmatch(r"#([1-9]\d*)\s+base=([0-9a-f]{40})\s+head=([0-9a-f]{40})", pr,
                                re.IGNORECASE)
        if not pr_match:
            return {"state": "malformed"}
        pr_number = int(pr_match.group(1))
        pr_base = pr_match.group(2).lower()
        pr_head = pr_match.group(3).lower()
    values = {name: _safe_display_text(value) for name, value in fields.items()}
    values.update({"session_status": session_status, "goal_status": goal_status,
                   "stage_id": None if stage == "none" else stage,
                   "slice_id": None if slice_id.casefold() == "none" else values["Slice"],
                   "pr_number": pr_number, "pr_base": pr_base, "pr_head": pr_head,
                   "verified_at": parsed_time.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")})
    return {"state": "valid", "values": values}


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
    if lifecycle == "merged":
        return "done"
    if lifecycle == "blocked":
        return "blocked"
    if lifecycle == "active":
        return "active"
    return "pending"


def _snapshot_slice(item):
    return {
        "slice_id": _safe_display_text(item["slice id"]),
        "stage": _safe_display_text(item["stage"]),
        "sub_slice": _safe_display_text(item["sub-slice"]),
        "lifecycle_status": item["slice status"],
        "status": _slice_display_status(item),
        "dependency": _safe_display_text(item["dependency / clears when"]),
        "evidence": _safe_display_text(item["evidence"]),
        "verified_at": _safe_display_text(item["verified at (utc)"]),
    }


def _queue_association_warnings(queue_rows, valid_stage_ids):
    warnings = []
    for row in queue_rows:
        stage_id = row["roadmap_stage_id"]
        if not row["association_valid"]:
            warnings.append(_warning("invalid_queue_association",
                                     "A manager-queue roadmap/PR association is malformed and remains unassigned."))
        elif stage_id not in {None, "cross-stage"} and stage_id not in valid_stage_ids:
            row["association_valid"] = False
            row["roadmap_stage_id"] = None
            warnings.append(_warning("invalid_queue_association",
                                     "A manager-queue association names a stage that is not in the roadmap."))

    pr_stages = {}
    for row in queue_rows:
        if row["status"] == "done" or not row["association_valid"] or not row["roadmap_stage_id"]:
            continue
        for number in row["pr_numbers"]:
            pr_stages.setdefault(number, set()).add(row["roadmap_stage_id"])
    conflicting_prs = {number for number, stages in pr_stages.items() if len(stages) > 1}
    for row in queue_rows:
        if row["status"] == "done" or not conflicting_prs.intersection(row["pr_numbers"]):
            continue
        row["association_valid"] = False
        row["roadmap_stage_id"] = None
        warnings.append(_warning("queue_pr_stage_conflict",
                                 "A PR has conflicting stage associations in manager-queue rows; affected work is unassigned."))
    return warnings


def build_dashboard_snapshot(coordination_root=None):
    """Compose a path-free, allowlisted dashboard view from current sources."""
    directory = Path(COORDINATION if coordination_root is None else coordination_root)
    generated = datetime.now().astimezone().isoformat(timespec="seconds")
    roadmap_text, roadmap_source = canonical_roadmap(source="main")
    roadmap_revision_match = re.search(r"\b[0-9a-f]{40}\b", roadmap_source or "")
    roadmap_rows, roadmap_errors = _roadmap_records(roadmap_text or "")
    roadmap_warnings = _safe_roadmap_warnings(roadmap_errors)
    roadmap_available = roadmap_text is not None and bool(roadmap_rows)
    if not roadmap_available:
        roadmap_warnings.append(_warning("roadmap_unavailable",
                                         "Fetched roadmap source is unavailable or has no valid stages."))
    valid_stage_ids = {row["stage_id"] for row in roadmap_rows}

    register_text, _register_source = current_work_slice_register(directory)
    if register_text is None:
        slices = []
        slice_warnings = [_warning("source_unavailable", "Work-slice register is unavailable.")]
        register_available = False
    else:
        slices, slice_errors = work_slice_records(register_text, valid_stage_ids)
        slice_warnings = _safe_work_slice_warnings(slice_errors)
        register_available = not any(
            error.get("line") == "source" and "missing `## work slice register`" in error.get("reason", "")
            for error in slice_errors
        )
    slice_snapshots = [_snapshot_slice(item) for item in slices]
    lifecycle_names = ("todo", "active", "blocked", "handed off", "merged")
    work_slice_snapshot = {
        "available": register_available,
        "status_counts": ({status: sum(item["lifecycle_status"] == status for item in slice_snapshots)
                           for status in lifecycle_names} if register_available else None),
        "items": slice_snapshots,
        "cross_stage_items": [item for item in slice_snapshots if item["stage"].casefold() == "cross-stage"],
        "warnings": slice_warnings,
        "freshness": _modified_at(directory / "work-slices.md"),
    }
    slice_by_id = {item["slice id"].casefold(): item for item in slices}

    roster = _session_roster(directory)
    if roster is None:
        session_items = []
        session_warnings = [_warning("source_unavailable",
                                     "Session roster or cards directory is unavailable.")]
        session_available = False
    else:
        card_entries = session_cards(directory) or []
        cards_by_session = {card["session"]: card for card in card_entries}
        session_items = []
        session_warnings = []
        for entry in roster:
            session_name = _safe_display_text(entry["session"])
            card = cards_by_session.get(entry["session"])
            checkpoint = ("unreadable" if card is not None and not card.get("readable", True)
                          else _parse_owner_checkpoint(card["body"]) if card else {"state": "missing"})
            checkpoint_state = checkpoint if isinstance(checkpoint, str) else checkpoint["state"]
            item = {
                "session": session_name, "session_status": "unknown", "goal_status": "unknown",
                "goal": "unknown", "stage_id": None, "slice_id": None,
                "current_work": "Owner-reported status is unknown.",
                "next_action": "unknown", "branch": "unknown", "worktree": "unknown",
                "pr": None, "pr_number": None, "pr_base": None, "pr_head": None,
                "blocker": "unknown", "clears_when": "unknown", "notes": "unknown",
                "verified_at": None, "legacy_card": checkpoint_state == "legacy",
                "_group_stage_id": None,
            }
            if checkpoint_state == "missing":
                session_warnings.append(_warning("owner_card_missing", "A rostered owner card is missing."))
            elif checkpoint_state == "unreadable":
                session_warnings.append(_warning("owner_card_unreadable", "A rostered owner card could not be read."))
            elif checkpoint_state == "malformed":
                session_warnings.append(_warning("owner_card_malformed",
                                                 "A rostered owner card has a malformed current checkpoint."))
            elif checkpoint_state == "valid":
                values = checkpoint["values"]
                item.update({
                    "session_status": values["session_status"], "goal_status": values["goal_status"],
                    "goal": values["Goal"], "stage_id": values["stage_id"],
                    "slice_id": values["slice_id"], "current_work": values["Current work"],
                    "next_action": values["Next action"], "branch": values["Branch"],
                    "worktree": values["Worktree"], "pr": None if values["PR"].casefold() == "none" else values["PR"],
                    "pr_number": values["pr_number"], "pr_base": values["pr_base"],
                    "pr_head": values["pr_head"], "blocker": values["Blocker"],
                    "clears_when": values["Clears when"], "notes": values["Notes"],
                    "verified_at": values["verified_at"], "legacy_card": False,
                })
                reported_stage = str(values["stage_id"] or "none").casefold()
                if reported_stage not in {"none", "cross-stage"} and reported_stage not in valid_stage_ids:
                    session_warnings.append(_warning("owner_stage_invalid",
                                                     "A card names a roadmap stage that is not present."))
                elif reported_stage not in {"none", "cross-stage"}:
                    item["_group_stage_id"] = reported_stage
                elif reported_stage == "cross-stage":
                    item["_group_stage_id"] = "cross-stage"
                if item["slice_id"]:
                    slice_row = slice_by_id.get(item["slice_id"].casefold())
                    if register_available and slice_row is None:
                        session_warnings.append(_warning("owner_slice_missing",
                                                         "A card names a slice absent from the current lifecycle register."))
                        item["_group_stage_id"] = None
                    elif slice_row is not None and slice_row["stage"].casefold() != reported_stage:
                        session_warnings.append(_warning("owner_slice_stage_mismatch",
                                                         "Card and lifecycle-register stage associations disagree."))
                        item["_group_stage_id"] = None
                elif reported_stage == "none":
                    item["_group_stage_id"] = None
                if item["session_status"] in {"working", "blocked"}:
                    owner_work = {key: item[key] for key in (
                        "session", "session_status", "goal_status", "goal", "slice_id",
                        "current_work", "next_action")}
                    if item["_group_stage_id"] in valid_stage_ids:
                        next(row for row in roadmap_rows if row["stage_id"] == item["_group_stage_id"])["owner_work"].append(owner_work)
                    elif item["_group_stage_id"] == "cross-stage":
                        pass
                    else:
                        pass
            session_items.append(item)
        session_available = True
        session_warnings.extend(slice_warnings)

    queue_rows, _queue_source, queue_errors = manager_queue(directory)
    queue_source_available = queue_rows is not None
    queue_available = queue_source_available and not queue_errors
    queue_rows = queue_rows or []
    queue_warnings = _safe_queue_warnings(queue_errors)
    queue_warnings.extend(_queue_association_warnings(queue_rows, valid_stage_ids))
    cross_stage_owner_work = []
    unassigned_owner_work = []
    for item in session_items:
        if item["session_status"] not in {"working", "blocked"}:
            continue
        owner_work = {key: item[key] for key in (
            "session", "session_status", "goal_status", "goal", "slice_id",
            "current_work", "next_action")}
        if item["_group_stage_id"] == "cross-stage":
            cross_stage_owner_work.append(owner_work)
        elif item["_group_stage_id"] is None:
            unassigned_owner_work.append(owner_work)

    for row in queue_rows:
        if row["status"] == "done" or not row["association_valid"] or not row["roadmap_stage_id"]:
            continue
        for item in session_items:
            if (item["pr_number"] in row["pr_numbers"] and item["_group_stage_id"]
                    and item["_group_stage_id"] not in {"cross-stage", row["roadmap_stage_id"]}
                    and row["roadmap_stage_id"] != "cross-stage"):
                row["association_valid"] = False
                row["roadmap_stage_id"] = None
                queue_warnings.append(_warning("owner_queue_stage_conflict",
                                               "Owner-card and manager-queue stage associations disagree for a PR."))
                session_warnings.append(_warning("owner_queue_stage_conflict",
                                                 "Owner-card and manager-queue stage associations disagree for a PR."))
                break

    queue_items = []
    completed_items = []
    for row in queue_rows if queue_available else []:
        item = {
            "status": row["status"], "work_item": _safe_display_text(row["work item"]),
            "why_it_matters": _safe_display_text(row["why it matters"]),
            "next_action": _safe_display_text(row["next action"]),
            "clears_when": _safe_display_text(row["clears when"]),
            "verified_at": _safe_display_text(row["verified at (utc)"]),
            "stage_id": row["roadmap_stage_id"] if row["association_valid"] else None,
            "pr_numbers": row["pr_numbers"],
            "association_state": ("invalid" if not row["association_valid"] else
                                   "valid" if row["association_present"] else "missing"),
        }
        if row["status"] == "done":
            completed_items.append({"work_item": item["work_item"],
                                    "verified_at": item["verified_at"]})
        else:
            queue_items.append(item)

    for row in roadmap_rows:
        stage_queues = [item for item in queue_items if item["stage_id"] == row["stage_id"]]
        row["manager_queue"] = stage_queues
        row["stage_status"] = {"complete": "done", "active": "active", "paused": "blocked",
                               "pending": "pending", "future": "future", "unknown": "unknown"}[row["status"]]
        for field in ("stage", "purpose", "next_outcome", "scope", "status_detail"):
            row[field] = _safe_display_text(row[field])
    stage_status_names = ("active", "pending", "blocked", "done", "future", "unknown")
    stage_status_counts = {status: sum(row["stage_status"] == status for row in roadmap_rows)
                           for status in stage_status_names}

    if roster is None:
        session_snapshot = {
            "available": False, "summary": "Session status unknown", "status_counts": {},
            "items": [], "warnings": session_warnings, "freshness": None,
        }
    else:
        session_status_names = ("working", "blocked", "idle", "unknown")
        session_status_counts = {status: sum(item["session_status"] == status for item in session_items)
                                 for status in session_status_names}
        count_parts = [f"{len(session_items)} sessions"]
        for status in session_status_names:
            if session_status_counts[status]:
                count_parts.append(f"{session_status_counts[status]} {status}")
        verified_values = [item["verified_at"] for item in session_items if item["verified_at"]]
        session_snapshot = {
            "available": session_available, "summary": " · ".join(count_parts),
            "status_counts": session_status_counts,
            "items": [{key: value for key, value in item.items() if not key.startswith("_")}
                      for item in session_items],
            "warnings": session_warnings,
            "freshness": max(verified_values, default=None),
        }

    queue_snapshot = {
        "available": queue_available,
        "status_counts": {status: sum(row["status"] == status for row in queue_rows)
                          for status in ("active", "queued", "blocked", "done")},
        "items": queue_items,
        "unassigned": [item for item in queue_items if item["stage_id"] is None],
        "completed": completed_items,
        "warnings": queue_warnings if queue_source_available else [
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
            "freshness": None,
            "revision": roadmap_revision_match.group() if roadmap_revision_match else None,
            "source": "Fetched origin/main" if roadmap_revision_match else "Fetched origin/main unavailable",
            "stages": roadmap_rows,
            "status_counts": stage_status_counts,
            "cross_stage_work": cross_stage_owner_work,
            "unassigned_work": unassigned_owner_work,
            "cross_stage_queue": [item for item in queue_items if item["stage_id"] == "cross-stage"],
            "unassigned_queue": [item for item in queue_items if item["stage_id"] is None],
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
