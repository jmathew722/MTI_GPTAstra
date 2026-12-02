"""Answer keys for any part folder (spec 2026-11-09, item 2): what `bench.prep keys-from` reads.

Source layout: ``<folder>/<part>/`` holding MTI's model (``*.SLDPRT``, or ``ground_truth.step`` /
``*.step`` / ``*.stp``) and the drawing (``*.DWG`` / ``*.DXF`` / ``*.PDF``, any case), directly or
in a ``source/`` subfolder (Ginger's output layout). The folder is only ever read.

Known model-vs-drawing parts (docs/mti-questions/2026-10-28-model-vs-drawing-mismatches.md, test
report 2026-10-28 section 6) get an unresolved ``model_drawing_mismatch`` flag: a drawing-checked
key then needs a person, a model-only key is scored with a warning. The drawing's values are not
recorded here: they come from the user or Ginger, as overrides, when the flag is resolved.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from bench.features import MODEL_DRAWING_MISMATCH, Flag

# part folder -> what differs (from the 2026-10-28 report and the questions sent to MTI)
REVIEW_LIST: dict[str, str] = {
    "SB12050": "MTI's models for SB12050 and SB12051 are swapped between the two Drive folders: the model "
               "in this folder is 3.50\" long, the drawing says 2.12\" (it matches SB12051's drawing)",
    "SB12051": "MTI's models for SB12050 and SB12051 are swapped between the two Drive folders: the model "
               "in this folder is 2.12\" long, the drawing says 3.50\" (it matches SB12050's drawing)",
    "SB12009": "MTI's model is 4.25\" long; the drawing gives 3.343\" overall length",
    "SB14306": "MTI's model bores (18.5, 19.0, 19.625, 19.999, 20.0; web centre bore 10.0; a 20.0 x .375 "
               "entry counterbore not drawn) differ from the drawing (18.250, 18.625, 18.125, 19.500, "
               "19.999; web centre bore 6.00)",
    "A00161E": "MTI's model has a 3.036 inside end radius and a .0598 wall; the drawing says 3.00 R, 16 ga (.060)",
}

MODEL_EXT = (".sldprt",)
STEP_EXT = (".step", ".stp")
DRAWING_EXT = (".dxf", ".dwg", ".pdf")
# files a pipeline run writes next to its part (never MTI's model)
_GENERATED = ("generated.step",)


@dataclass
class Sources:
    """What a part folder holds. ``drawing`` is the one the key is checked against: DXF over
    DWG over PDF (all of one sheet); ``pdf`` is that sheet's PDF, kept for a person to read."""
    model: Optional[Path] = None
    drawing: Optional[Path] = None
    pdf: Optional[Path] = None
    problems: list[str] = field(default_factory=list)

    @property
    def model_is_step(self) -> bool:
        return self.model is not None and self.model.suffix.lower() in STEP_EXT

    @property
    def drawing_kind(self) -> Optional[str]:
        return self.drawing.suffix.lower()[1:] if self.drawing is not None else None


def _files(d: Path) -> list[Path]:
    out = [p for p in sorted(d.iterdir()) if p.is_file()] if d.is_dir() else []
    if (d / "source").is_dir():
        out += [p for p in sorted((d / "source").iterdir()) if p.is_file()]
    return out


def _generated(p: Path) -> bool:
    n = p.name.lower()
    return n in _GENERATED or "_ir." in n or n.endswith(".tmp" + p.suffix.lower())


def find_sources(part_dir: Path) -> Sources:
    """The model and drawing in a part folder. Ambiguity (several models, drawings of more than
    one sheet) is a problem for a person (family folders need pairing by detail number)."""
    files = [p for p in _files(Path(part_dir)) if not _generated(p)]
    s = Sources()
    steps = [p for p in files if p.suffix.lower() in STEP_EXT]
    gt = [p for p in steps if p.name.lower() == "ground_truth.step"]
    steps = gt or steps
    sldprts = [p for p in files if p.suffix.lower() in MODEL_EXT]
    if len(steps) > 1:
        s.problems.append(f"several STEP models: {', '.join(p.name for p in steps)}")
    elif steps:
        s.model = steps[0]
    elif len(sldprts) > 1:
        s.problems.append(f"several models: {', '.join(p.name for p in sldprts)}; pair by detail number")
    elif sldprts:
        s.model = sldprts[0]
    else:
        s.problems.append("no model (*.SLDPRT or *.step)")
    drawings = [p for p in files if p.suffix.lower() in DRAWING_EXT]
    sheets = sorted({p.stem.lower() for p in drawings})
    if len(sheets) > 1:
        s.problems.append(f"several drawings: {', '.join(p.name for p in drawings)}; pair by detail number")
    elif not drawings:
        s.problems.append("no drawing (*.DWG, *.DXF or *.PDF)")
    else:
        by = {p.suffix.lower(): p for p in drawings}
        s.drawing = by.get(".dxf") or by.get(".dwg") or by.get(".pdf")
        s.pdf = by.get(".pdf")
    return s


def load_review_list(path: Optional[Path]) -> dict[str, str]:
    """REVIEW_LIST, extended by a JSON file {part: what differs} (same parts: the file wins)."""
    out = dict(REVIEW_LIST)
    if path is not None:
        extra = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(extra, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in extra.items()):
            raise ValueError(f"{path}: expected a JSON object {{part: description}}")
        out.update(extra)
    return out


def mismatch_flag(part: str, review: dict[str, str]) -> Optional[Flag]:
    """The unresolved "needs review" flag of a known model-vs-drawing part, else None."""
    detail = review.get(part)
    if not detail:
        return None
    return Flag(kind=MODEL_DRAWING_MISMATCH,
                detail=f"model and drawing disagree; score with care until a person records the drawing's "
                       f"values as overrides: {detail}")


def mismatch_warnings(key) -> list[str]:
    """Open model_drawing_mismatch flags of a key, as warning texts for a score row."""
    return [f.detail for f in key.flags if f.kind == MODEL_DRAWING_MISMATCH and not f.resolution]
