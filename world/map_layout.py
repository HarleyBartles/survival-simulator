"""Geometry rules for the operator's top-down hotel plan."""

GRID_PITCH = 12
GRID_MARGIN = 8


def grid_capacity(geometry):
    """Return the number of people markers that fit inside a footprint."""
    columns = max(0, (geometry["width"] - 2 * GRID_MARGIN) // GRID_PITCH + 1)
    rows = max(0, (geometry["height"] - 2 * GRID_MARGIN) // GRID_PITCH + 1)
    return columns * rows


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
