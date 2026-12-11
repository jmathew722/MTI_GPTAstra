"""Worker contract shared by the mock and the SolidWorks assembly workers."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Protocol

from pipeline.assembly.schema import AssemblyIR


class Cancelled(Exception):
    """Raised by ``ctx.check_cancel()``; the orchestrator turns it into the ``cancelled`` state."""


class WorkerError(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


@dataclass
class WorkerContext:
    ir: AssemblyIR
    rev_dir: Path                                   # outputs go under this revision directory
    options: dict
    check_cancel: Callable[[], None]
    on_stage: Callable[[str, str, str], None]       # (stage, status, message)
    on_item: Callable[[str, str, str], None]        # (instance or mate id, status, message)
    log: Callable[[str], None]
    allowed_roots: list = field(default_factory=list)   # directories a component file may be read from (the allowlist)


@dataclass
class WorkerResult:
    kind: str                                       # 'mock' | 'solidworks'
    native: Optional[dict] = None                   # {path, type, reopened, components, mates, sha256, ...}
    instances: dict = field(default_factory=dict)   # instance id -> {native_name, pose_native, pose_predicted, delta_mm, delta_deg, constrained_status, remaining_dof, ...}
    mates: list = field(default_factory=list)       # [{id, type, status, error, note, entities}]
    constraint: dict = field(default_factory=dict)  # {native_status_by_instance, ...}
    interference: Optional[dict] = None             # {pairs:[{a,b,volume_mm3}], count, method}
    bom_native: list = field(default_factory=list)  # [{component, name, quantity}] read back from the reopened assembly
    stl: Optional[dict] = None
    previews: dict = field(default_factory=dict)
    components: dict = field(default_factory=dict)  # component id -> {path, sha256, built, note}
    notes: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    drawing: Optional[dict] = None                  # optional assembly drawing (option `export_drawing`): {slddrw, pdf, model_views, bom_rows} read back from the reopened drawing, or {error}
    recording: Optional[dict] = None                # OBS recording manifest of the SolidWorks window during the build (option `record`); never a fabricated video


class Worker(Protocol):
    kind: str

    def available(self) -> tuple[bool, str]: ...

    def run(self, ctx: WorkerContext) -> WorkerResult: ...
