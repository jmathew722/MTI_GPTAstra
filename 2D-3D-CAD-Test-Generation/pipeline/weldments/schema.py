"""Weldment IR (versioned): what a weldment drawing says, member by member.

One document per run revision (``ir/weldment_ir.json``). It is the contract between extraction,
the CAD workers, scoring and corrections. Rules (spec 01/04):

- Every value that came from somewhere carries provenance (page, bbox, raw text, source kind).
- Nothing is invented: a missing profile, length or weld size is an ``Unknown`` the run pauses on
  (``needs_input``), never a default.
- Four lengths are never mixed: the drawing's overall dimension (``expected.overall_box``), the
  nominal centerline length (the layout line), the raw stock length (``raw_length``) and the
  finished cut length (``finished_length``).
- Semantic identity (member / instance ids) is separate from CAD body identity (native names).
- Units are explicit (``inch`` | ``mm``). The SolidWorks API is meters; conversion happens at the
  CAD boundary only (pipeline/ir/compile_solidworks.py).
"""
from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WELD_IR_VERSION = 1

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")

SourceKind = Literal["drawing", "user_correction", "fixture", "derived"]
JointType = Literal["butt", "miter", "cope", "t", "lap", "corner", "unspecified"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(_M):
    source: SourceKind = "drawing"
    page: Optional[int] = Field(default=None, ge=1)
    bbox: Optional[list[float]] = None          # normalized page rect [x0, y0, x1, y1]
    raw_text: str = ""
    confidence: Optional[float] = Field(default=None, ge=0, le=1)


class ProfileRef(_M):
    """A library profile by exact standard / shape / size. Never rounded to the nearest one."""
    standard: str = "ansi inch"
    shape: str
    size: str


class WeldSymbol(_M):
    """A weld requirement as the drawing states it. Only stated values are filled in."""
    raw: str = ""
    type: Optional[str] = None                  # fillet, groove, plug, ...
    size: Optional[float] = Field(default=None, gt=0)
    length: Optional[float] = Field(default=None, gt=0)
    pitch: Optional[float] = Field(default=None, gt=0)
    side: Optional[Literal["arrow", "other", "both", "all_around"]] = None
    process: Optional[str] = None
    field_weld: Optional[bool] = None
    represent: Optional[Literal["none", "cosmetic", "bead"]] = None   # how the drawing REQUIRES it modeled
    evidence: Provenance = Field(default_factory=Provenance)


class MemberDef(_M):
    """A unique fabricated member (one item of the rough-size table / BOM)."""
    id: str
    profile: Optional[ProfileRef] = None
    material: str = ""                          # as printed, never guessed
    description: str = ""
    qty: Optional[int] = Field(default=None, ge=1)             # BOM quantity as printed
    raw_length: Optional[float] = Field(default=None, gt=0)    # stock length, only when stated
    finished_length: Optional[float] = Field(default=None, gt=0)   # cut length, only when stated
    end_treatment: str = ""                     # "square", "miter 45", ... as printed
    evidence: Provenance = Field(default_factory=Provenance)

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError(f"bad id {v!r}")
        return v


class Instance(_M):
    """One placed copy of a member: its layout line in the assembly frame (units of the IR)."""
    instance_id: str
    member_id: str
    start: Optional[tuple[float, float, float]] = None
    end: Optional[tuple[float, float, float]] = None
    roll_deg: float = 0.0
    evidence: Provenance = Field(default_factory=Provenance)

    @field_validator("instance_id", "member_id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError(f"bad id {v!r}")
        return v

    @property
    def length(self) -> Optional[float]:
        if self.start is None or self.end is None:
            return None
        return math.dist(self.start, self.end)

    @property
    def plane(self) -> Optional[str]:
        """The layout plane that holds the line (front: z const, top: y const, right: x const)."""
        if self.start is None or self.end is None:
            return None
        for name, i in (("front", 2), ("top", 1), ("right", 0)):
            if abs(self.start[i] - self.end[i]) <= 1e-9:
                return name
        return None


class Joint(_M):
    id: str
    a: str                                       # instance ids
    b: str
    type: JointType = "unspecified"
    weld: Optional[WeldSymbol] = None
    evidence: Provenance = Field(default_factory=Provenance)

    @field_validator("id", "a", "b")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError(f"bad id {v!r}")
        return v


class Unknown(_M):
    field_path: str
    question: str
    evidence: Provenance = Field(default_factory=Provenance)
    blocking: bool = True


class SourceInfo(_M):
    name: str = ""
    sha256: str = ""
    pages: int = 0


class Expected(_M):
    """What the drawing states, checked independently of the model that is built from the IR."""
    member_count: Optional[int] = Field(default=None, ge=1)         # total pieces (instances)
    overall_box: Optional[list[float]] = None                       # sorted overall dims, IR units
    overall_tol: Optional[float] = Field(default=None, gt=0)        # the drawing's tolerance, IR units
    overall_evidence: Provenance = Field(default_factory=Provenance)


class WeldmentIR(_M):
    schema_version: int = WELD_IR_VERSION
    assembly_id: str = "WELDMENT"
    source: SourceInfo = Field(default_factory=SourceInfo)
    units: Optional[Literal["inch", "mm"]] = None
    frame: dict[str, Any] = Field(default_factory=lambda: {
        "origin": "layout (as given)", "handedness": "right", "axes": "x right, y up, z toward viewer"})
    native_mode: Literal["auto", "part", "assembly"] = "auto"
    members: list[MemberDef] = Field(default_factory=list)
    instances: list[Instance] = Field(default_factory=list)
    joints: list[Joint] = Field(default_factory=list)
    expected: Expected = Field(default_factory=Expected)
    unknowns: list[Unknown] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    overrides: list[dict] = Field(default_factory=list)             # applied corrections (audit trail)

    @model_validator(mode="after")
    def _unique_and_linked(self) -> "WeldmentIR":
        mids = [m.id for m in self.members]
        if len(set(mids)) != len(mids):
            raise ValueError("duplicate member ids")
        iids = [i.instance_id for i in self.instances]
        if len(set(iids)) != len(iids):
            raise ValueError("duplicate instance ids")
        jids = [j.id for j in self.joints]
        if len(set(jids)) != len(jids):
            raise ValueError("duplicate joint ids")
        for i in self.instances:
            if i.member_id not in set(mids):
                raise ValueError(f"instance {i.instance_id} names unknown member {i.member_id}")
        for j in self.joints:
            for ref in (j.a, j.b):
                if ref not in set(iids):
                    raise ValueError(f"joint {j.id} names unknown instance {ref}")
        return self

    # ------------------------------------------------------------------ lookups
    def member(self, member_id: str) -> Optional[MemberDef]:
        return next((m for m in self.members if m.id == member_id), None)

    def instance(self, instance_id: str) -> Optional[Instance]:
        return next((i for i in self.instances if i.instance_id == instance_id), None)

    # ------------------------------------------------------------------- the gate
    def spec_gate(self) -> list[Unknown]:
        """Required specifications that are missing. Each becomes a ``needs_input`` question; the
        run does not proceed on a guess. Weld sizes are NOT gated here (a missing size leaves the
        joint 'unspecified' and is reported by scoring); a missing size is never invented."""
        out: list[Unknown] = [u for u in self.unknowns if u.blocking]
        if self.units is None:
            out.append(Unknown(field_path="units", question="Which units does the drawing use (inch or mm)?"))
        if not self.instances:
            out.append(Unknown(field_path="instances", question="No member instances were found on the drawing."))
        for k, ins in enumerate(self.instances):
            m = self.member(ins.member_id)
            base = f"instances[{ins.instance_id}]"
            if m is None or m.profile is None:
                out.append(Unknown(field_path=f"members[{ins.member_id}].profile",
                                   question=f"Profile (standard / shape / size) of member {ins.member_id} is not specified.",
                                   evidence=(m.evidence if m else Provenance())))
            if ins.start is None or ins.end is None:
                out.append(Unknown(field_path=f"{base}.start/end",
                                   question=f"Start and end points of {ins.instance_id} (member {ins.member_id}) are not given.",
                                   evidence=ins.evidence))
            elif ins.length is not None and ins.length <= 1e-9:
                out.append(Unknown(field_path=f"{base}.end", question=f"{ins.instance_id} has zero length.",
                                   evidence=ins.evidence))
            elif ins.plane is None:
                out.append(Unknown(field_path=f"{base}.end",
                                   question=(f"{ins.instance_id}'s line is not parallel to a principal plane; this build "
                                             "supports lines in the front, top or right plane. Give coordinates in one."),
                                   evidence=ins.evidence))
        seen: set[str] = set()
        return [u for u in out if not (u.field_path in seen or seen.add(u.field_path))]

    def unsupported_profiles(self) -> list[str]:
        """Members whose profile has no reference cross-section / bundled file in this build."""
        from pipeline.ir import sections
        bad = []
        for m in self.members:
            p = m.profile
            if p is None:
                continue
            if not sections.known_shape(p.standard, p.shape) or sections.section(p.standard, p.shape, p.size) is None:
                bad.append(m.id)
        return bad

    def lengths_in(self, units: str) -> dict[str, float]:
        f = {"inch": {"inch": 1.0, "mm": 25.4}, "mm": {"inch": 1 / 25.4, "mm": 1.0}}[self.units or "inch"][units]
        return {i.instance_id: i.length * f for i in self.instances if i.length is not None}


def load_ir(data: dict | str) -> WeldmentIR:
    import json
    if isinstance(data, str):
        data = json.loads(data)
    version = int(data.get("schema_version", 1))
    if version > WELD_IR_VERSION:
        raise ValueError(f"weldment IR schema_version {version} is newer than this build ({WELD_IR_VERSION})")
    return WeldmentIR.model_validate(data)
