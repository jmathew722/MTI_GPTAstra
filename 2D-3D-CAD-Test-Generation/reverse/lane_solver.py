"""Annotation repair search for the drawing-quality gates (pure geometry, no SOLIDWORKS).

``refrun.layout_loop`` moves the text of a colliding annotation to a free position.  Its original search tried only four axis-aligned moves per distance step, so on a
dense sheet (a line of another dimension through the text, every neighbouring lane occupied) it found nothing and the collision stayed.  This module enumerates EVERY grid
position within a radius, ordered by a cost that prefers short moves and moves along the annotation's own lane, and returns the first one that ``layout.free_at`` accepts
(no text, stroke, keep-out, other-view or border collision).  Deterministic: same inputs, same answer.

Spec: docs/superpowers/specs/2026-12-10-dq-lane-solver-and-coverage-design.md (section 2.2).
"""
from __future__ import annotations

import math
import os
from typing import Callable, Iterable, Iterator, Optional

STEP_M = 0.004          # grid pitch of candidate positions (4 mm)
RADIUS_M = 0.100        # how far a text may move from where SOLIDWORKS put it (100 mm)
AXIS_BIAS = 0.85        # a move purely along one axis costs a little less than a diagonal one of the same length (keeps the lane readable)
DQ_ITERATIONS = 12


def solver_on() -> bool:
    """SOLIDFLOW_DQ_SOLVER=0 restores the previous 4-axis candidates and 3 iterations (rollback)."""
    return os.environ.get("SOLIDFLOW_DQ_SOLVER", "1") != "0"


def candidate_offsets(horizontal_text: bool, step_m: float = STEP_M, radius_m: float = RADIUS_M) -> list[tuple[float, float]]:
    """Every (dx, dy) on the grid within ``radius_m`` of the origin, cheapest first.  Cost = Euclidean length, x ``AXIS_BIAS`` for pure axis moves, and a
    tie-break that prefers the move perpendicular to the text direction first (a horizontal dimension changes lane by moving up/down, a vertical one left/right)."""
    n = int(radius_m / step_m)
    out: list[tuple[float, int, float, float]] = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            if i == 0 and j == 0:
                continue
            dx, dy = i * step_m, j * step_m
            d = math.hypot(dx, dy)
            if d > radius_m + 1e-9:
                continue
            cost = d * (AXIS_BIAS if (i == 0 or j == 0) else 1.0)
            perp_first = 0 if ((horizontal_text and i == 0) or (not horizontal_text and j == 0)) else 1
            out.append((round(cost, 9), perp_first, dx, dy))
    out.sort(key=lambda t: (t[0], t[1], abs(t[2]) + abs(t[3]), t[2], t[3]))
    return [(dx, dy) for _, _, dx, dy in out]


def find_position(candidates: Iterable[tuple[float, float]], is_free: Callable[[float, float], bool]) -> Optional[tuple[float, float]]:
    """The first candidate for which ``is_free(dx, dy)`` holds, else None."""
    for dx, dy in candidates:
        if is_free(dx, dy):
            return dx, dy
    return None


def iter_budget(requested: Optional[int], default: int) -> int:
    """Iterations for the repair loop: an explicit job option wins; otherwise the solver's own budget when it is on."""
    if requested is not None:
        return int(requested)
    return DQ_ITERATIONS if solver_on() else default
