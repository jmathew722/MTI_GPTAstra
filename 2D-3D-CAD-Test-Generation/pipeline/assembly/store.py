"""Run / revision store for assembly runs: its own run type, its own folder, its own run ids (``a-<sha8>-NNN``).

It reuses the weldment store's machinery (atomic manifest, sha256 registration, safe paths, events, revisions that are never rewritten) through the class attributes
that store exposes; nothing is shared on disk: ``<root>/assemblies/<run-id>/rev-NNN/...`` never touches ``weldments/`` or a part run's folder.
"""
from __future__ import annotations

import re

from pipeline.weldments.store import RunStore, StoreError  # noqa: F401  (StoreError re-exported)

ASM_SUBDIRS = ("input", "ir", "components", "native", "mesh", "bom", "validation", "logs")
ASM_RUN_ID = re.compile(r"^a-[0-9a-f]{8}-\d{3}$")
ASM_STAGES = (("import", "Import", 5), ("ir", "Assembly plan", 10), ("validate", "Validate", 10), ("analyze", "Solve mates and analyze", 15),
              ("components", "Prepare components", 15), ("build", "Build native assembly", 25), ("verify", "Verify", 15), ("publish", "Publish", 5))
STAGE_ORDER = [s[0] for s in ASM_STAGES]


class AssemblyRunStore(RunStore):
    DIR_NAME = "assemblies"
    PREFIX = "a"
    RUN_ID_RE = ASM_RUN_ID
    SUBDIRS_ = ASM_SUBDIRS
    STAGES_ = ASM_STAGES
    RUN_TYPE = "assembly"
