"""Read a weldment's cut list from an open SolidWorks part (Windows + SolidWorks only).

Each cut-list folder (``IFeature.GetTypeName2() == "CutListFolder"``) is one item of identical
bodies. Its properties (MATERIAL, LENGTH, Description, ...) come from the typed
``ICustomPropertyManager``: late-bound ``GetNames`` / ``Get6`` fail (E044, verified live on MTI's
models 2026-11-24). The body count comes from the folder's ``IBodyFolder`` (``GetBodyCount``,
sldworks.tlb; verified live on SB18966, 2026-11-29).

    items = read_cut_list(doc)   # [{"folder", "bodies", "properties"}, ...]
"""
from __future__ import annotations

CUT_LIST_TYPES = ("CutListFolder", "SubWeldFolder")


def _props(feat) -> dict[str, str]:
    from pipeline.solidworks_builder import typed
    try:
        mgr = typed(feat.CustomPropertyManager, "ICustomPropertyManager")
        names = mgr.GetNames() or ()
    except Exception:
        return {}
    out: dict[str, str] = {}
    for n in names:
        try:
            res = mgr.Get6(n, False)    # (ret, raw, resolved, was_resolved, link)
            out[str(n)] = str(res[2] or res[1] or "")
        except Exception:
            continue
    return out


def _body_count(feat) -> int | None:
    from pipeline.solidworks_builder import typed
    try:
        return int(typed(feat.GetSpecificFeature2(), "IBodyFolder").GetBodyCount())
    except Exception:
        return None


def update_cut_list(doc) -> bool:
    """Refresh the cut list (``IBodyFolder.UpdateCutList`` on the Solid Bodies folder,
    sldworks.tlb) so it groups the bodies just built. False if there is no such folder."""
    from pipeline.solidworks_builder import _g, typed
    f = _g(doc, "FirstFeature")
    while f is not None:
        tf = typed(f, "IFeature")
        if tf.GetTypeName2() == "SolidBodyFolder":
            try:
                return bool(typed(tf.GetSpecificFeature2(), "IBodyFolder").UpdateCutList())
            except Exception:
                return False
        f = tf.GetNextFeature()
    return False


def read_cut_list(doc) -> list[dict]:
    """The cut list, top to bottom: folder name, number of bodies, resolved properties."""
    from pipeline.solidworks_builder import _g, typed
    items: list[dict] = []

    def visit(tf):
        if tf.GetTypeName2() in CUT_LIST_TYPES:
            items.append({"folder": str(tf.Name), "bodies": _body_count(tf), "properties": _props(tf)})

    # top level with GetNextFeature; inside a feature with GetNextSubFeature (one level: cut-list
    # folders sit under the Solid Bodies folder). GetNextFeature on a sub-feature walks back to
    # the top level, which recursed without end (2026-11-29).
    f = _g(doc, "FirstFeature")
    while f is not None:
        tf = typed(f, "IFeature")
        visit(tf)
        sub = tf.GetFirstSubFeature()
        while sub is not None:
            ts = typed(sub, "IFeature")
            visit(ts)
            sub = ts.GetNextSubFeature()
        f = tf.GetNextFeature()
    seen, unique = set(), []
    for it in items:   # a folder can be reached at top level and as a sub-feature
        if it["folder"] not in seen:
            seen.add(it["folder"])
            unique.append(it)
    return unique
