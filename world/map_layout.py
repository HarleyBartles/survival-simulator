"""Geometry and person-marker layout rules for the top-down hotel plan."""

MARKER_RADIUS = 8
SELECTED_MARKER_RADIUS = 10
MARKER_CLEARANCE = 2
GRID_PITCH = SELECTED_MARKER_RADIUS * 2 + MARKER_CLEARANCE
GRID_MARGIN = SELECTED_MARKER_RADIUS
GRID_TOP_MARGIN = 34


def grid_dimensions(geometry):
    """Return the marker columns and rows that fit after reserving the label area."""
    available_width = geometry["width"] - 2 * GRID_MARGIN
    available_height = geometry["height"] - GRID_TOP_MARGIN - GRID_MARGIN
    columns = max(0, available_width // GRID_PITCH + 1)
    rows = max(0, available_height // GRID_PITCH + 1)
    return columns, rows


def grid_capacity(geometry):
    """Return the maximum people markers that fit without overlap in a footprint."""
    columns, rows = grid_dimensions(geometry)
    return columns * rows


def marker_grid_for(geometry, people_count):
    """Choose a centered, aspect-aware grid for the visible occupants of a space."""
    max_columns, max_rows = grid_dimensions(geometry)
    capacity = max_columns * max_rows
    display_count = min(people_count, capacity)
    if not display_count:
        columns = rows = 0
    else:
        min_columns = max(1, (display_count + max_rows - 1) // max_rows)
        max_occupant_columns = min(display_count, max_columns)
        available_width = geometry["width"] - 2 * GRID_MARGIN
        available_height = geometry["height"] - GRID_TOP_MARGIN - GRID_MARGIN
        footprint_ratio = available_width / available_height
        columns = min(
            range(min_columns, max_occupant_columns + 1),
            key=lambda count: (abs(count / ((display_count + count - 1) // count) - footprint_ratio), count),
        )
        rows = (display_count + columns - 1) // columns
    available_width = geometry["width"] - 2 * GRID_MARGIN
    available_height = geometry["height"] - GRID_TOP_MARGIN - GRID_MARGIN
    first_x = geometry["x"] + GRID_MARGIN + (available_width - (columns - 1) * GRID_PITCH) / 2 if columns else 0
    first_y = geometry["y"] + GRID_TOP_MARGIN + (available_height - (rows - 1) * GRID_PITCH) / 2 if rows else 0
    slots = [{"x": first_x + (index % columns) * GRID_PITCH,
              "y": first_y + (index // columns) * GRID_PITCH}
             for index in range(display_count)]
    return {
        "columns": columns,
        "rows": rows,
        "max_columns": max_columns,
        "max_rows": max_rows,
        "display_count": display_count,
        "overflow_count": people_count - display_count,
        "pitch": GRID_PITCH,
        "margin": GRID_MARGIN,
        "top_margin": GRID_TOP_MARGIN,
        "marker_radius": MARKER_RADIUS,
        "selected_marker_radius": SELECTED_MARKER_RADIUS,
        "slots": slots,
    }


def doorway_between(first, second):
    """Find a centered opening on a shared wall, or an aligned stair transition."""
    ax, ay, aw, ah = (first[key] for key in ("x", "y", "width", "height"))
    bx, by, bw, bh = (second[key] for key in ("x", "y", "width", "height"))
    if ax + aw == bx or bx + bw == ax:
        low, high = max(ay, by), min(ay + ah, by + bh)
        if low < high:
            return {"axis": "vertical", "x": ax + aw if ax + aw == bx else ax,
                    "y": (low + high) / 2}
    if ay + ah == by or by + bh == ay:
        low, high = max(ax, bx), min(ax + aw, bx + bw)
        if low < high:
            return {"axis": "horizontal", "x": (low + high) / 2,
                    "y": ay + ah if ay + ah == by else ay}
    if first == second:
        return {"axis": "transition", "x": ax + aw / 2, "y": ay + ah / 2}
    raise ValueError("Connected spaces must share a wall or an aligned stair footprint")
