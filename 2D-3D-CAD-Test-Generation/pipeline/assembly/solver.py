"""Independent mate solver and degrees-of-freedom analysis (no CAD).

Every non-fixed instance has six variables (a translation dx and a rotation vector w applied on top of its initial pose). A mate is a set of residual equations over
the world-space reference geometry of its two endpoints. The solver finds poses that satisfy all mates (nonlinear least squares), then the degrees of freedom are
the nullspace of the constraint Jacobian at the solution: ``dof = n_vars - rank(J)``. Per-instance freedom is the rank of the nullspace restricted to that instance.

Why independent of SOLIDWORKS: the native solver is the one that builds the part, so its own status cannot be the only evidence. This module predicts the poses,
the remaining freedom, redundant mates and conflicting mates; the SolidWorks worker compares its read-back against these (a mismatch is reported, not hidden).

Honesty rules: "fully constrained" is reported only from the measured rank; a mate that adds no rank is ``redundant``; a mate that makes the residual unsatisfiable is
``conflicting``; no instance is grounded to hide a solver defect.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from pipeline.assembly import transforms as T
from pipeline.assembly.schema import AssemblyIR, Mate, RefGeom

RES_TOL = 1e-6          # mm / dimensionless residual considered satisfied
RANK_TOL = 1e-6         # relative singular-value threshold for the constraint rank
FD_STEP = 1e-6


@dataclass
class MateStatus:
    mate_id: str
    status: str                       # satisfied | redundant | conflicting | unsatisfied
    residual: float = 0.0
    removes_dof: int = 0              # rank this mate adds on top of the mates before it
    own_rank: int = 0                 # rank of the mate alone
    note: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class InstanceDof:
    instance: str
    dof: int
    translational: int
    rotational: int
    status: str                       # fixed | fully_constrained | under_constrained | intended_motion | over_constrained
    allowed: Optional[int] = None

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SolveResult:
    poses: dict[str, T.Pose]
    converged: bool
    residual: float
    dof_total: int
    instances: dict[str, InstanceDof]
    mates: dict[str, MateStatus]
    fully_constrained: bool
    conflicts: list[str] = field(default_factory=list)
    redundant: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"converged": self.converged, "residual": self.residual, "dof_total": self.dof_total, "fully_constrained": self.fully_constrained,
                "conflicts": self.conflicts, "redundant": self.redundant, "notes": self.notes,
                "instances": {k: v.as_dict() for k, v in self.instances.items()}, "mates": {k: v.as_dict() for k, v in self.mates.items()},
                "poses": {k: v.as_dict() for k, v in self.poses.items()}}


class _Problem:
    def __init__(self, ir: AssemblyIR, scale_len: float):
        self.ir = ir
        self.insts = {i.id: i for i in ir.instances}
        self.comps = {c.id: c for c in ir.components}
        self.pose0 = {i.id: T.Pose(i.pose.position, i.pose.rotation) for i in ir.instances}
        fixed = {i.id for i in ir.instances if i.fixed}
        fixed |= {m.a.instance for m in ir.mates if m.type == "fixed"}
        self.fixed = fixed
        self.free = [i.id for i in ir.instances if i.id not in fixed]
        self.index = {iid: k for k, iid in enumerate(self.free)}
        self.L = max(scale_len, 1.0)               # rotation variables are scaled by a length so singular values are commensurate
        self.n = 6 * len(self.free)
        self.signs: dict[str, float] = {}

    # -- poses from a variable vector
    def pose_of(self, x: np.ndarray, iid: str) -> T.Pose:
        k = self.index[iid]
        p0 = self.pose0[iid]
        return T.Pose.unchecked(p0.position + x[6 * k: 6 * k + 3], T.exp_rotvec(x[6 * k + 3: 6 * k + 6] / self.L) @ p0.R)

    def poses(self, x: np.ndarray) -> dict[str, T.Pose]:
        out = dict(self.pose0)
        for iid in self.index:
            out[iid] = self.pose_of(x, iid)
        return out

    def ref_world(self, poses: dict[str, T.Pose], iid: str, rid: str) -> tuple[RefGeom, np.ndarray, np.ndarray]:
        inst = self.insts[iid]
        r = self.comps[inst.component].ref(rid)
        assert r is not None
        pose = poses[iid]
        return r, pose.apply_point(r.point), (pose.apply_dir(r.direction) if r.kind != "point" else np.zeros(3))

    # -- residuals
    def mate_residual(self, m: Mate, poses: dict[str, T.Pose]) -> np.ndarray:
        if m.type == "fixed" or m.b is None:
            return np.zeros(0)
        ra, pa, da = self.ref_world(poses, m.a.instance, m.a.ref)
        rb, pb, db = self.ref_world(poses, m.b.instance, m.b.ref)
        ka, kb = ra.kind, rb.kind
        off = float(m.offset_mm or 0.0)
        s = self.signs.get(m.id, 1.0)
        out: list[float] = []
        t = m.type
        if t in ("coincident", "distance") and ka == "plane" and kb == "plane":
            out += list(_cross(da, db)) + [float(da @ db) - s, float((pb - pa) @ da) - off]
        elif t in ("coincident", "distance") and ka == "point" and kb == "point":
            if t == "coincident" and off == 0.0:
                out += list(pb - pa)
            else:
                out += [float(np.linalg.norm(pb - pa)) - off]
        elif t in ("coincident", "distance") and ka == "point" and kb == "plane":
            out += [float((pa - pb) @ db) - off]
        elif t in ("coincident", "distance") and ka == "plane" and kb == "point":
            out += [float((pb - pa) @ da) - off]
        elif (t in ("coincident", "concentric")) and ka == "axis" and kb == "axis":
            d = pb - pa
            out += list(_cross(da, db)) + [float(da @ db) - s] + list(d - (d @ da) * da)
        elif t == "parallel":
            if ka == "axis" and kb == "plane":
                out += [float(da @ db)]
            elif ka == "plane" and kb == "axis":
                out += [float(da @ db)]
            else:
                out += list(_cross(da, db))
        elif t == "perpendicular":
            if {ka, kb} == {"axis", "plane"}:
                out += list(_cross(da, db))
            else:
                out += [float(da @ db)]
        elif t == "angle":
            out += [float(da @ db) - math.cos(float(m.angle_rad or 0.0))]
        else:
            raise ValueError(f"unsupported mate {t} between {ka} and {kb}")
        return np.asarray(out, dtype=float)

    def all_residuals(self, x: np.ndarray, mates: list[Mate]) -> np.ndarray:
        poses = self.poses(x)
        parts = [self.mate_residual(m, poses) for m in mates]
        return np.concatenate(parts) if parts else np.zeros(0)

    def jacobian(self, x: np.ndarray, mates: list[Mate]) -> np.ndarray:
        """Central finite differences. A variable of instance i only changes the mates that touch i, so only those rows are re-evaluated."""
        base = self.poses(x)
        sizes = [len(self.mate_residual(m, base)) for m in mates]
        offs = np.concatenate([[0], np.cumsum(sizes)]).astype(int)
        J = np.zeros((int(offs[-1]), self.n))
        touch: dict[str, list[int]] = {}
        for mi, m in enumerate(mates):
            for e in (m.a, m.b):
                if e is not None:
                    touch.setdefault(e.instance, []).append(mi)
        for iid, k in self.index.items():
            rows = touch.get(iid, [])
            if not rows:
                continue
            for c in range(6):
                col = 6 * k + c
                e = np.zeros(self.n)
                e[col] = FD_STEP
                pp, pm = dict(base), dict(base)          # only instance iid moves: rebuild just its pose (the others are unchanged)
                pp[iid], pm[iid] = self.pose_of(x + e, iid), self.pose_of(x - e, iid)
                for mi in rows:
                    if sizes[mi]:
                        J[offs[mi]: offs[mi + 1], col] = (self.mate_residual(mates[mi], pp) - self.mate_residual(mates[mi], pm)) / (2 * FD_STEP)
        return J

    def init_signs(self, mates: list[Mate]) -> None:
        """'closest' alignment: keep the orientation the initial placement already has; 'aligned' / 'anti_aligned' are explicit."""
        poses = self.pose0
        for m in mates:
            if m.b is None or m.type in ("parallel", "perpendicular", "angle", "fixed"):
                continue
            if m.align == "aligned":
                self.signs[m.id] = 1.0
            elif m.align == "anti_aligned":
                self.signs[m.id] = -1.0
            else:
                _, _, da = self.ref_world(poses, m.a.instance, m.a.ref)
                _, _, db = self.ref_world(poses, m.b.instance, m.b.ref)
                self.signs[m.id] = -1.0 if float(da @ db) < 0 else 1.0


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """3-vector cross product without np.cross's axis bookkeeping (the solver's hottest call)."""
    return np.array((a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]))


def _rank(J: np.ndarray, tol: float = RANK_TOL) -> tuple[int, np.ndarray, np.ndarray]:
    if J.size == 0:
        return 0, np.zeros(0), np.eye(J.shape[1])
    U, sv, Vt = np.linalg.svd(J, full_matrices=True)
    thr = max(sv[0], 1.0) * tol if len(sv) else tol
    r = int(np.sum(sv > thr))
    return r, sv, Vt


def _characteristic_length(ir: AssemblyIR) -> float:
    pts = [np.asarray(i.pose.position, dtype=float) for i in ir.instances]
    ext = 0.0
    if len(pts) > 1:
        P = np.vstack(pts)
        ext = float(np.max(P.max(axis=0) - P.min(axis=0)))
    refs = [np.linalg.norm(np.asarray(r.point, dtype=float)) for c in ir.components for r in c.references]
    return max(ext, max(refs, default=0.0), 100.0)


def _solve(prob: _Problem, mates: list[Mate], x0: np.ndarray) -> tuple[np.ndarray, float]:
    """Damped Gauss-Newton with minimum-norm steps (a rank-deficient Jacobian is the normal case: a mate leaves freedoms). Deterministic; no random restarts."""
    x = np.array(x0, dtype=float)
    if prob.n == 0 or not mates:
        return x, float(np.linalg.norm(prob.all_residuals(x, mates)))
    r = prob.all_residuals(x, mates)
    nr = float(np.linalg.norm(r))
    for _ in range(80):
        if nr < 1e-11:
            break
        J = prob.jacobian(x, mates)
        step = np.linalg.lstsq(J, -r, rcond=1e-9)[0]
        t, improved = 1.0, False
        while t > 1e-6:
            xn = x + t * step
            rn = prob.all_residuals(xn, mates)
            nn = float(np.linalg.norm(rn))
            if np.isfinite(nn) and nn < nr:
                x, r, nr, improved = xn, rn, nn, True
                break
            t *= 0.5
        if not improved:
            break
    return x, nr


def _solve_one(ir: AssemblyIR) -> SolveResult:
    """Solve ONE connected set of instances (see ``solve``)."""
    prob = _Problem(ir, _characteristic_length(ir))
    mates = sorted([m for m in ir.mates if m.type != "fixed" and m.b is not None], key=lambda m: (m.priority, m.id))
    prob.init_signs(mates)
    notes: list[str] = []

    # incremental pass: rank each mate adds, and whether the system stays satisfiable
    x = np.zeros(prob.n)
    status: dict[str, MateStatus] = {}
    applied: list[Mate] = []
    prev_rank = 0
    conflicts: list[str] = []
    redundant: list[str] = []
    for m in mates:
        own_J = prob.jacobian(x, [m])
        own_rank, _, _ = _rank(own_J)
        trial = applied + [m]
        x_try, res = _solve(prob, trial, x)
        J = prob.jacobian(x_try, trial)
        rank_now, _, _ = _rank(J)
        added = rank_now - prev_rank
        st = MateStatus(m.id, "satisfied", residual=res, removes_dof=added, own_rank=own_rank)
        if res > RES_TOL * max(1.0, len(trial)):
            st.status = "conflicting"
            others = [a.id for a in applied if {a.a.instance, (a.b.instance if a.b else "")} & {m.a.instance, m.b.instance}]
            st.note = f"cannot be satisfied together with {others or 'earlier mates'} (residual {res:.3g})"
            conflicts.append(m.id)
            status[m.id] = st
            continue                                   # a conflicting mate is NOT applied: the rest are analysed without it
        if added == 0 and own_rank > 0:
            st.status = "redundant"
            st.note = f"adds no constraint on top of the earlier mates (all {own_rank} of its constraints are already enforced)"
            redundant.append(m.id)
        elif added < own_rank:
            st.note = f"shares {own_rank - added} of its {own_rank} constraints with earlier mates (consistent, not an error)"
        applied.append(m)
        x, prev_rank = x_try, rank_now
        status[m.id] = st

    # final solution with every applicable mate
    x, residual = _solve(prob, applied, x)
    converged = residual <= RES_TOL * max(1.0, len(applied))
    J = prob.jacobian(x, applied)
    rank, sv, Vt = _rank(J) if J.size else (0, np.zeros(0), np.eye(prob.n))
    null = Vt[rank:].T if prob.n else np.zeros((0, 0))     # n x k nullspace basis
    dof_total = prob.n - rank if prob.n else 0

    allow = {a.instance: a for a in ir.dof_policy}
    idof: dict[str, InstanceDof] = {}
    for inst in ir.instances:
        if inst.id in prob.fixed:
            idof[inst.id] = InstanceDof(inst.id, 0, 0, 0, "fixed", allow[inst.id].allowed_dof if inst.id in allow else None)
            continue
        k = prob.index[inst.id]
        block = null[6 * k: 6 * k + 6, :] if null.size else np.zeros((6, 0))
        d, _, _ = _rank(block.T) if block.size else (0, None, None)
        tr, _, _ = _rank(block[:3, :].T) if block.size else (0, None, None)
        ro, _, _ = _rank(block[3:, :].T) if block.size else (0, None, None)
        a = allow[inst.id].allowed_dof if inst.id in allow else None
        if d == 0:
            stt = "fully_constrained" if (a in (None, 0)) else "over_constrained"
        elif a is not None and d == a:
            stt = "intended_motion"
        elif a is not None and d < a:
            stt = "over_constrained"
        else:
            stt = "under_constrained"
        idof[inst.id] = InstanceDof(inst.id, d, tr, ro, stt, a)

    free_ok = all(v.status in ("fixed", "fully_constrained") for v in idof.values())
    fully = bool(converged and not conflicts and dof_total == 0 and free_ok and ir.instances)
    if not converged:
        notes.append("the applicable mates could not all be satisfied")
    return SolveResult(prob.poses(x), converged, residual, int(dof_total), idof, status, fully, conflicts, redundant, notes)


def mate_residual_norm(ir: AssemblyIR, mate: Mate, poses: dict[str, T.Pose], offset_mm: Optional[float] = None) -> float:
    """Residual of ONE mate at the given poses (e.g. the poses SOLIDWORKS reports): the independent check that a native mate really holds. For ``closest`` alignment the
    orientation sign is taken from the poses themselves (the orientation the native solver chose), for explicit alignment it is the stated one."""
    prob = _Problem(ir, _characteristic_length(ir))
    prob.pose0 = {k: v for k, v in poses.items()}
    m = mate
    if offset_mm is not None:
        m = mate.model_copy(update={"offset_mm": offset_mm})
    prob.init_signs([m])
    return float(np.linalg.norm(prob.mate_residual(m, poses)))


def _partitions(ir: AssemblyIR) -> list[AssemblyIR]:
    """Split the assembly into independent sub-problems: instances connected through mates between non-grounded instances share unknowns; a grounded instance (fixed, or
    held by a ``fixed`` mate) adds none, so it does not connect them. Each part is solved on its own, which makes the cost grow with the largest connected group, not
    with the whole assembly (measured: tools/assembly_perf.py). A single connected assembly is returned as is."""
    fixed = {i.id for i in ir.instances if i.fixed} | {m.a.instance for m in ir.mates if m.type == "fixed"}
    parent = {i.id: i.id for i in ir.instances if i.id not in fixed}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    live = [m for m in ir.mates if m.type != "fixed" and m.b is not None]
    for m in live:
        a, b = m.a.instance, m.b.instance
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    groups: dict[str, list[str]] = {}
    for iid in parent:
        groups.setdefault(find(iid), []).append(iid)
    if len(groups) <= 1:
        return [ir]
    out = []
    used_mates: set[str] = set()
    for root, members in groups.items():
        ms = set(members)
        mates = [m for m in ir.mates if (m.a.instance in ms) or (m.b is not None and m.b.instance in ms)]
        used_mates |= {m.id for m in mates}
        need = set(ms) | {e.instance for m in mates for e in (m.a, m.b) if e is not None}
        out.append(ir.model_copy(update={"instances": [i for i in ir.instances if i.id in need], "mates": mates, "dof_policy": [d for d in ir.dof_policy if d.instance in need]}))
    rest_m = [m for m in ir.mates if m.id not in used_mates]
    rest_i = {i.id for i in ir.instances if i.id in fixed} | {e.instance for m in rest_m for e in (m.a, m.b) if e is not None}
    if rest_m or rest_i - {i for g in out for i in (x.id for x in g.instances)}:
        out.append(ir.model_copy(update={"instances": [i for i in ir.instances if i.id in rest_i], "mates": rest_m, "dof_policy": [d for d in ir.dof_policy if d.instance in rest_i]}))
    return out


def solve(ir: AssemblyIR) -> SolveResult:
    """Solve the placement from the mates and analyse the freedom that is left. Independent groups of instances are solved separately and merged."""
    parts = _partitions(ir)
    if len(parts) == 1:
        return _solve_one(ir)
    rs = [_solve_one(p) for p in parts]
    poses: dict = {}
    inst: dict = {}
    mates: dict = {}
    for r in rs:
        poses.update(r.poses)
        inst.update(r.instances)
        mates.update(r.mates)
    order = {i.id: n for n, i in enumerate(ir.instances)}
    morder = {m.id: n for n, m in enumerate(ir.mates)}
    inst = {k: inst[k] for k in sorted(inst, key=lambda k: order.get(k, 0))}
    mates = {k: mates[k] for k in sorted(mates, key=lambda k: morder.get(k, 0))}
    conflicts = [c for r in rs for c in r.conflicts]
    converged = all(r.converged for r in rs)
    free_ok = all(v.status in ("fixed", "fully_constrained") for v in inst.values())
    dof_total = sum(r.dof_total for r in rs)
    fully = bool(converged and not conflicts and dof_total == 0 and free_ok and ir.instances)
    return SolveResult({i.id: poses[i.id] for i in ir.instances if i.id in poses}, converged, max(r.residual for r in rs), int(dof_total), inst, mates, fully, conflicts,
                       [c for r in rs for c in r.redundant], [n for r in rs for n in r.notes])
