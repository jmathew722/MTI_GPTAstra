"""Build order: fillets and chamfers last (MTI practice C4, docs/mti-modeling-standards.md).

A fillet or chamfer built before a later cut loses its edges when the cut runs through them:
SolidWorks then reports "Edge for fillet/chamfer does not exist" on rebuild and the finished part
has no fillet, although the feature passed its own volume check when it was built (SB18461 F040,
2026-11-30, E048). So every edge operation, and every feature that depends on one (a pattern of
it, a feature placed on it), moves to the end of the build, keeping their relative order. Both
compilers build the same reordered plan, so the reference and SolidWorks stay in step.

    plan, moved = edge_ops_last(plan)
"""
from __future__ import annotations

import re

_ID = re.compile(r"\bF\d{3,}\b")


def _deps(f) -> set[str]:
    out: set[str] = set()
    for r in f.refs() or []:
        out |= set(_ID.findall(str(r)))
    seed = getattr(f, "seed", None)
    if seed:
        out.add(seed)
    for e in getattr(f, "edges", None) or []:
        out |= set(_ID.findall(str(e)))
    out.discard(f.id)
    return out


def edge_ops_last(plan):
    """(plan with edge operations and their dependants moved to the end, ids that moved)."""
    feats = list(plan.features)
    late = {f.id for f in feats if f.kind == "edge_op"}
    if not late:
        return plan, []
    grew = True
    while grew:   # anything that depends on a late feature is late too
        grew = False
        for f in feats:
            if f.id not in late and _deps(f) & late:
                late.add(f.id)
                grew = True
    order = [f for f in feats if f.id not in late] + [f for f in feats if f.id in late]
    if [f.id for f in order] == [f.id for f in feats]:
        return plan, []
    first_late = next(i for i, f in enumerate(feats) if f.id in late)
    moved = [f.id for f in feats[first_late:] if f.id in late and
             any(g.id not in late for g in feats[feats.index(f) + 1:])]
    return plan.model_copy(update={"features": order}), moved
