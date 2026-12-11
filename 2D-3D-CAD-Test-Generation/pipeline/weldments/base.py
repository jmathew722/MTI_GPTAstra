"""Worker contract shared by the mock and the SolidWorks worker."""
from __future__ import annotations

from typing import Optional
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Protocol

from pipeline.weldments.schema import WeldmentIR


class Cancelled(Exception):
    """Raised by ``ctx.check_cancel()``; the orchestrator turns it into the ``cancelled`` state."""


class WorkerError(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


@dataclass
class WorkerContext:
    ir: WeldmentIR
    rev_dir: Path                                   # outputs go under this revision directory
    options: dict
    check_cancel: Callable[[], None]
    on_stage: Callable[[str, str, str], None]       # (stage, status, message)
    on_member: Callable[[str, str, str], None]      # (instance_id, status, message)
    log: Callable[[str], None]
    plans: Optional[dict] = None                    # instance_id -> trim.MemberPlan (end treatments, overall length); lets a worker build corner treatments natively


@dataclass
class WorkerResult:
    kind: str                                       # 'mock' | 'solidworks'
    native: Optional[dict] = None                   # {path, type, reopened, bodies, volume_m3, box_m, sha256, rebuild_issues, features}
    members: dict = field(default_factory=dict)     # instance_id -> {built, volume, extent, length, note, preview}  (IR units)
    stl: Optional[dict] = None                      # {path, sha256, native_sha256, units, stats, scale_to_native}
    previews: dict = field(default_factory=dict)    # instance_id -> relative path of a preview STL (preview, never final)
    cut_list: list = field(default_factory=list)    # native cut-list rows: {description, quantity, length, ...}
    notes: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    material: Optional[dict] = None                 # {resolution, native (assign + reopen read-back), bodies, sidecar}; never flattened


class Worker(Protocol):
    kind: str

    def available(self) -> tuple[bool, str]: ...

    def run(self, ctx: WorkerContext) -> WorkerResult: ...
