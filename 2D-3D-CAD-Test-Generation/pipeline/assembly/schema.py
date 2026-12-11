"""AssemblyIR (versioned): which components, where, and how they are mated.

One document per run revision (``ir/assembly_ir.json``). It is the contract between the editor/extraction, the analysis (validation, mate solver, degrees of freedom,
interference, BOM) and the CAD workers. Rules (docs/assembly/ARCHITECTURE.md):

- Canonical units are millimetres and radians; the original unit of a source file is kept as a string. The SolidWorks API is meters: conversion happens at the CAD
  boundary only (``transforms.pose_to_sw_array``).
- Right-handed frames and explicit transforms. A rotation must be a proper rotation (orthonormal, det +1); a mirror is rejected, never applied.
- Instances have unique ids (never part names); the same component may be instanced many times without duplicating its source file.
- A mate is stated between named reference geometry (point / axis / plane) of two instances, in the component's LOCAL frame. A reference may carry a native
  signature so the CAD worker can find the entity again without face indices.
- Nothing is invented: a missing component file or configuration is a finding / ``Unknown``, a constraint is never assumed to exist, and "fully constrained" is
  only ever reported from a measured degrees-of-freedom analysis.
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ASM_IR_VERSION = 1
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")

MateType = Literal["fixed", "coincident", "concentric", "parallel", "perpendicular", "distance", "angle"]
RefKind = Literal["point", "axis", "plane"]
Align = Literal["aligned", "anti_aligned", "closest"]
SourceKind = Literal["part", "assembly", "generated"]

#: which (kind a, kind b) pairs each supported mate type accepts. ``fixed`` has no second endpoint.
MATE_RULES: dict[str, set[tuple[str, str]]] = {
    "coincident": {("plane", "plane"), ("point", "point"), ("point", "plane"), ("plane", "point"), ("axis", "axis")},
    "concentric": {("axis", "axis")},
    "parallel": {("plane", "plane"), ("axis", "axis"), ("axis", "plane"), ("plane", "axis")},
    "perpendicular": {("plane", "plane"), ("axis", "axis"), ("axis", "plane"), ("plane", "axis")},
    "distance": {("plane", "plane"), ("point", "plane"), ("plane", "point"), ("point", "point")},
    "angle": {("plane", "plane"), ("axis", "axis")},
}


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_id(v: str) -> str:
    if not _ID.match(v):
        raise ValueError(f"bad id {v!r} (letters, digits, _ . - ; up to 48 characters)")
    return v


class Evidence(_M):
    source: Literal["user", "fixture", "drawing", "derived", "native_probe"] = "user"
    note: str = ""
    ref: str = ""


class RefGeom(_M):
    """A named point / axis / plane in the component's LOCAL frame (mm). ``native`` is the CAD signature used to find it again in SolidWorks."""
    id: str
    kind: RefKind
    point: tuple[float, float, float] = (0.0, 0.0, 0.0)
    direction: tuple[float, float, float] = (0.0, 0.0, 1.0)       # axis direction / plane normal (unit); unused for a point
    native: Optional[dict[str, Any]] = None                        # {"kind": "std_plane", "name": "Front Plane"} | {"kind": "cyl_face", ...} | {"kind": "planar_face", ...}
    note: str = ""

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)

    @model_validator(mode="after")
    def _unit(self) -> "RefGeom":
        if self.kind != "point":
            n = sum(c * c for c in self.direction) ** 0.5
            if n < 1e-9:
                raise ValueError(f"reference {self.id}: direction has zero length")
            if abs(n - 1.0) > 1e-6:
                self.direction = tuple(c / n for c in self.direction)  # type: ignore[assignment]
        return self


class ComponentDef(_M):
    """A reusable definition: a part / assembly file (or a generated part), the configurations it offers and the reference geometry mates may use."""
    id: str
    name: str = ""
    source_kind: SourceKind = "part"
    path: str = ""                                    # a file the run may read (resolved through the allowlist, never opened blindly)
    sha256: str = ""
    config: str = ""                                  # the configuration instances use unless they override
    configs: list[str] = Field(default_factory=list)  # configurations the file offers, when known (a missing one is a finding)
    material: str = ""
    mass_kg: Optional[float] = Field(default=None, ge=0)
    description: str = ""
    part_number: str = ""
    units: Literal["mm", "inch", "m"] = "mm"          # the source file's own unit (kept; geometry here is mm)
    subassembly: str = ""                             # id in AssemblyIR.subassemblies when source_kind == "assembly"
    generate: Optional[dict[str, Any]] = None         # {"plan": <PartIR BuildPlan dict>, "dims": {...}} built through the existing part compiler
    fixture_solid: Optional[dict[str, Any]] = None    # independent reference solid for the interference check: {"kind": "box"|"cylinder"|"tube", ...} (mm, local frame)
    references: list[RefGeom] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)

    def ref(self, ref_id: str) -> Optional[RefGeom]:
        return next((r for r in self.references if r.id == ref_id), None)


class PoseIR(_M):
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)          # mm
    rotation: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]] = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


class Instance(_M):
    id: str
    component: str
    pose: PoseIR = Field(default_factory=PoseIR)       # the INITIAL placement; mates move non-fixed instances from here
    fixed: bool = False                                # grounded (the one explicit way to remove all six DOF)
    config: str = ""                                   # overrides the component's configuration
    note: str = ""

    @field_validator("id", "component")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)


class MateRef(_M):
    instance: str
    ref: str


class Mate(_M):
    id: str
    type: MateType
    a: MateRef
    b: Optional[MateRef] = None
    align: Align = "closest"                           # SolidWorks default: keep the orientation the initial placement already has
    offset_mm: Optional[float] = None                  # distance mates (and coincident with an offset)
    angle_rad: Optional[float] = None                  # angle mates
    priority: int = 0                                  # lower is applied first
    for_positioning_only: bool = False
    evidence: Evidence = Field(default_factory=Evidence)

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)


class DofAllowance(_M):
    """An INTENDED freedom (a hinge turns): the analysis reports it as intended, it is never hidden by grounding the part."""
    instance: str
    allowed_dof: int = Field(ge=0, le=6)
    note: str = ""


class ContactAllowance(_M):
    a: str
    b: str
    kind: Literal["contact", "press_fit"] = "contact"
    max_overlap_mm3: float = Field(default=0.0, ge=0)   # press fits state how much overlap is intended
    reason: str


class BomPolicy(_M):
    subassemblies: Literal["expand", "flat", "rolled_up"] = "expand"
    exclude_components: list[str] = Field(default_factory=list)


class Unknown(_M):
    field_path: str
    question: str
    blocking: bool = True


class AssemblyIR(_M):
    schema_version: int = ASM_IR_VERSION
    assembly_id: str = "ASSEMBLY"
    revision: int = 1
    units: Literal["mm"] = "mm"
    frame: dict[str, Any] = Field(default_factory=lambda: {"origin": "assembly origin", "handedness": "right", "axes": "x right, y up, z toward viewer"})
    components: list[ComponentDef] = Field(default_factory=list)
    instances: list[Instance] = Field(default_factory=list)
    mates: list[Mate] = Field(default_factory=list)
    subassemblies: dict[str, "AssemblyIR"] = Field(default_factory=dict)
    bom_policy: BomPolicy = Field(default_factory=BomPolicy)
    dof_policy: list[DofAllowance] = Field(default_factory=list)
    contact_policy: list[ContactAllowance] = Field(default_factory=list)
    unknowns: list[Unknown] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provenance: Evidence = Field(default_factory=Evidence)

    @field_validator("assembly_id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)

    # ------------------------------------------------------------------ lookups
    def component(self, cid: str) -> Optional[ComponentDef]:
        return next((c for c in self.components if c.id == cid), None)

    def instance(self, iid: str) -> Optional[Instance]:
        return next((i for i in self.instances if i.id == iid), None)

    def mate(self, mid: str) -> Optional[Mate]:
        return next((m for m in self.mates if m.id == mid), None)


AssemblyIR.model_rebuild()


def load_ir(data: dict | str) -> AssemblyIR:
    import json
    if isinstance(data, str):
        data = json.loads(data)
    version = int(data.get("schema_version", 1))
    if version > ASM_IR_VERSION:
        raise ValueError(f"assembly IR schema_version {version} is newer than this build ({ASM_IR_VERSION})")
    return AssemblyIR.model_validate(data)
