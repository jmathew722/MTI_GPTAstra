"""Structural validation of an AssemblyIR (deterministic, no CAD, no LLM).

Findings carry a stable ``code``; ``error`` findings block the build (the run pauses or fails), ``warning`` findings are reported and the run continues.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional

import numpy as np

from pipeline.assembly import transforms as T
from pipeline.assembly.schema import MATE_RULES, AssemblyIR, Mate


@dataclass
class Finding:
    code: str
    severity: str            # error | warning | info
    message: str
    entity: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _dups(ids: list[str]) -> list[str]:
    seen, out = set(), []
    for i in ids:
        if i in seen and i not in out:
            out.append(i)
        seen.add(i)
    return out


def subassembly_cycles(ir: AssemblyIR, _path: tuple[str, ...] = ()) -> list[str]:
    """Cycles in the nesting graph (an assembly that contains itself, directly or through other subassemblies)."""
    out: list[str] = []

    def walk(asm: AssemblyIR, stack: tuple[str, ...]):
        for c in asm.components:
            if c.source_kind != "assembly":
                continue
            sid = c.subassembly or c.id
            if sid in stack:
                out.append(" -> ".join(stack + (sid,)))
                continue
            sub = ir.subassemblies.get(sid)
            if sub is not None:
                walk(sub, stack + (sid,))

    walk(ir, (ir.assembly_id,))
    return out


def validate(ir: AssemblyIR, *, known_files: Optional[set[str]] = None, _prefix: str = "") -> list[Finding]:
    """Every structural problem found. ``known_files``: when given, a component ``path`` not in the set is a missing-file finding (the CAD worker resolves
    real files; the pure analysis only checks what it is told exists)."""
    f: list[Finding] = []
    P = _prefix

    for d in _dups([c.id for c in ir.components]):
        f.append(Finding("DUP_COMPONENT", "error", f"duplicate component id {d}", P + d))
    for d in _dups([i.id for i in ir.instances]):
        f.append(Finding("DUP_INSTANCE", "error", f"duplicate instance id {d}", P + d))
    for d in _dups([m.id for m in ir.mates]):
        f.append(Finding("DUP_MATE", "error", f"duplicate mate id {d}", P + d))
    for cdef in ir.components:
        for d in _dups([r.id for r in cdef.references]):
            f.append(Finding("DUP_REF", "error", f"component {cdef.id}: duplicate reference id {d}", f"{P}{cdef.id}.{d}"))

    comps = {c.id: c for c in ir.components}
    insts = {i.id: i for i in ir.instances}

    for c in ir.components:
        if c.source_kind == "assembly":
            sid = c.subassembly or c.id
            if sid not in ir.subassemblies:
                f.append(Finding("SUBASM_MISSING", "error", f"component {c.id} is an assembly but subassembly {sid!r} is not defined", P + c.id))
        elif c.source_kind == "generated":
            if not c.generate:
                f.append(Finding("GENERATE_MISSING", "error", f"component {c.id} is generated but has no generate plan", P + c.id))
        elif not c.path:
            f.append(Finding("COMPONENT_NO_SOURCE", "error", f"component {c.id} has no source file", P + c.id))
        elif known_files is not None and c.path not in known_files:
            f.append(Finding("COMPONENT_FILE_MISSING", "error", f"component {c.id}: file {c.path!r} was not found", P + c.id))
        if c.configs and c.config and c.config not in c.configs:
            f.append(Finding("MISSING_CONFIG", "error", f"component {c.id}: configuration {c.config!r} is not offered by the file (it offers {c.configs})", P + c.id))

    for i in ir.instances:
        c = comps.get(i.component)
        if c is None:
            f.append(Finding("UNKNOWN_COMPONENT", "error", f"instance {i.id} names unknown component {i.component!r}", P + i.id))
            continue
        if i.config and c.configs and i.config not in c.configs:
            f.append(Finding("MISSING_CONFIG", "error", f"instance {i.id}: configuration {i.config!r} is not offered by component {c.id} ({c.configs})", P + i.id))
        try:
            T.check_rotation(i.pose.rotation)
        except T.TransformError as e:
            f.append(Finding("BAD_TRANSFORM", "error", f"instance {i.id}: {e}", P + i.id))
        if not np.all(np.isfinite(np.asarray(i.pose.position, dtype=float))):
            f.append(Finding("BAD_TRANSFORM", "error", f"instance {i.id}: non-finite position", P + i.id))

    for cyc in subassembly_cycles(ir):
        f.append(Finding("SUBASM_CYCLE", "error", f"cyclic subassembly nesting: {cyc}", P + ir.assembly_id))

    for m in ir.mates:
        _mate_findings(ir, m, comps, insts, f, P)

    if not ir.instances:
        f.append(Finding("NO_INSTANCES", "error", "the assembly has no instances", P + ir.assembly_id))

    # connectivity: every non-fixed instance should be tied to a fixed one through mates (a free-floating group is reported, never grounded silently)
    f.extend(_connectivity(ir, P))

    for u in ir.unknowns:
        if u.blocking:
            f.append(Finding("UNKNOWN", "error", u.question, u.field_path))

    # nested assemblies are validated with their own namespace
    for sid, sub in ir.subassemblies.items():
        f.extend(validate(sub, known_files=known_files, _prefix=f"{P}{sid}/"))
    return f


def _mate_findings(ir: AssemblyIR, m: Mate, comps, insts, f: list[Finding], P: str) -> None:
    ends = [("a", m.a)] + ([("b", m.b)] if m.b is not None else [])
    kinds: dict[str, str] = {}
    for tag, e in ends:
        inst = insts.get(e.instance)
        if inst is None:
            f.append(Finding("UNKNOWN_INSTANCE", "error", f"mate {m.id}: instance {e.instance!r} does not exist", P + m.id))
            continue
        cdef = comps.get(inst.component)
        if cdef is None:
            continue
        r = cdef.ref(e.ref)
        if r is None:
            f.append(Finding("UNKNOWN_REF", "error", f"mate {m.id}: component {cdef.id} has no reference {e.ref!r}", P + m.id))
        else:
            kinds[tag] = r.kind
    if m.type == "fixed":
        if m.b is not None:
            f.append(Finding("MATE_ENDPOINTS", "error", f"mate {m.id}: a fixed mate has one endpoint", P + m.id))
        return
    if m.b is None:
        f.append(Finding("MATE_ENDPOINTS", "error", f"mate {m.id}: a {m.type} mate needs two endpoints", P + m.id))
        return
    if m.a.instance == m.b.instance:
        f.append(Finding("SELF_MATE", "error", f"mate {m.id}: both endpoints are on instance {m.a.instance}", P + m.id))
    if "a" in kinds and "b" in kinds and (kinds["a"], kinds["b"]) not in MATE_RULES[m.type]:
        f.append(Finding("MATE_REFKIND", "error", f"mate {m.id}: a {m.type} mate cannot join a {kinds['a']} to a {kinds['b']}", P + m.id))
    if m.type == "distance" and m.offset_mm is None:
        f.append(Finding("MATE_PARAM", "error", f"mate {m.id}: a distance mate needs offset_mm", P + m.id))
    if m.type == "angle" and m.angle_rad is None:
        f.append(Finding("MATE_PARAM", "error", f"mate {m.id}: an angle mate needs angle_rad", P + m.id))


def _connectivity(ir: AssemblyIR, P: str) -> list[Finding]:
    ids = [i.id for i in ir.instances]
    if not ids:
        return []
    adj: dict[str, set[str]] = {i: set() for i in ids}
    fixed = {i.id for i in ir.instances if i.fixed}
    for m in ir.mates:
        if m.type == "fixed":
            fixed.add(m.a.instance)
            continue
        if m.b is not None and m.a.instance in adj and m.b.instance in adj:
            adj[m.a.instance].add(m.b.instance)
            adj[m.b.instance].add(m.a.instance)
    seen: set[str] = set()
    stack = [i for i in ids if i in fixed]
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(adj.get(n, ()))
    out = []
    if not fixed:
        out.append(Finding("NO_GROUND", "warning", "no instance is fixed: the whole assembly floats (its position in space is undefined)", P + ir.assembly_id))
    for i in ids:
        if i not in seen and fixed:
            out.append(Finding("DISCONNECTED", "warning", f"instance {i} is not connected to any fixed instance through mates", P + i))
    return out


def blocking(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "error"]
