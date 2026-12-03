# Drawing fidelity v2: implementation report (2026-12-03, branch `ImprovementsV10`)

Spec: the files in this folder (`00_README.md`, `02`-`09`, `CLAUDE.md`, `EXECUTE_CLAUDE_CODE.md`) and the two reference screenshots in `references/`.
Live environment: SOLIDWORKS 2025 SP5 (33.5.0) open on this machine; reference extractions came from the cache (no paid call in this task: the ledger stayed at $2.02).
**Status of the headline part, A001151E (input `data/inputs/simple_parts/A001151E.PDF` + the forward-built part `FINAL_OUTPUTs/A001151E/115C_ir.SLDPRT`): NEEDS_REVIEW, not VERIFIED.** Reasons are listed below; nothing was hidden or overridden to reach a pass.

## What changed, by spec item

| # | Item | Result |
|---|---|---|
| 1 | Native hidden lines | `fidelity.hidden_policy` picks the views that must show a blind / counterbored / intersecting bore (or a bore opening on the far side of a face-on view); `DrawingDoc.set_hidden_lines` sets `IView.SetDisplayMode3` mode 1 and reads it back; the exported PDF is parsed for dashed strokes. A001151E: lower view 38 dashed strokes, counterbores, the side port and their intersections visible (`screenshots/crop300_hidden_lines_lower_view.png`). A flat-ended cut stays flat. No sketch geometry. |
| 2 | Dimension completeness | `fidelity.pitch_audit` lists the pitch and the four edge offsets of every rectangular hole pattern as required items; a missing one is `MISSING_REQUIRED_DIMENSION` (P0). A blind depth / counterbore is covered only by an attached note that states the model's own number (checked numerically). A001151E (Optimized): 37 of 37. |
| 3 | Exact source notes | Raw note text is inserted verbatim (existing v9 path); `fidelity.parse_note` / `match_notes` read drill diameter, depth, quantity, C'BORE / THRU / thread / grind wording without altering the text. |
| 4 | Attached leaders | `DrawingDoc.add_note(anchor_ent=...)` selects the hole's circle (or the nearest silhouette edge for the grind note) before `InsertNote`; `GetAttachedEntityCount3` + `GetLeader` read back (E066). A001151E: all four machining notes attached (13/32 THRU, C'BORE, side port, GR. FLAT). A required note without a leader is `DETACHED_REQUIRED_LEADER` (P0). |
| 5 | Exterior radius | `anchors.add_fillet_dimension`: repeated exterior arcs of a face-on view -> native radius dimension, value read back against the arc (`4X R0.250` on A001151E), labelled supplemental. Reference Exact does not draw a radius the source does not print: it reports a `SUPPLEMENTAL_RADIUS_PENDING` candidate. Never guessed. |
| 6 | Horizontal dimension text | `OffsetText = True` + `SetBrokenLeader2(False, 2)` on every vertical dimension (E064); read back AND checked on the exported PDF (`rotated_in_pdf` empty on A001151E: 6 of 6 horizontal). |
| 7 | Layout | The existing measured layout loop is kept (real post-rebuild boxes, exported PDF, bounded passes). Collisions are P0 `CLIPPING` in the fidelity gate. See "Not achieved". |
| 8 | Modes | `fidelity.resolve_mode`; `layout_mode` on `POST /api/reverse/jobs` (form or JSON), recorded in `job.options`; default Reference Exact with a reference, Manufacturing Optimized without; Exact without a reference is refused and said so. |
| 9 | Score, gate, report | `reverse/fidelity_report.py`: six categories with the spec weights, per-requirement evidence, P0 gate, `fidelity.json` + `fidelity.md`, folded into `verification.fidelity`. VERIFIED also requires the existing replication gate to pass. Mismatched reference -> `REFERENCE_MISMATCH` (P0). Repair history is carried from the issue records. |
| 10 | UI | "Drawing quality" accordion in the 3D -> 2D setup (mode select, plain-language explanation); Verification tab: eight pipeline stages, state + score + mode, category table, P0 list, fidelity report downloads. Existing SLDDRW / PDF / ZIP / report exports untouched. Screenshots in `screenshots/`. |

## Before / after, A001151E (same part, same reference)

| | Before (v9, `references/generated_A001151E.png` + live baseline) | After |
|---|---|---|
| Hidden geometry in the lower view | none (hidden lines removed) | bores, counterbores, port, intersections dashed (38 strokes in the PDF) |
| Machining notes | floating text, detached | verbatim, leader attached to the hole / edge (4 of 4) |
| Vertical dimension text | rotated 90 degrees | horizontal (6 of 6, PDF-verified) |
| Exterior corner radius | none | `R0.250` native (Optimized) / reported candidate (Exact) |
| Drawing score | none existed | Exact 94.0, Optimized 96.7 (target 95) |
| State | needs_review | NEEDS_REVIEW (see below) |

Scores (`evidence/exact/fidelity.json`, `evidence/optimized/fidelity.json`):

| Category (weight) | Exact | Optimized |
|---|---|---|
| Views and projection (20) | 3/3 | 3/3 |
| Dimensions (25) | 33/37 | 37/37 |
| Machining notes (20) | 4/4 | 4/4 |
| Hidden edges and centrelines (15) | 3/3 | 3/3 |
| Leaders and text (10) | 10/10 | 10/10 |
| Layout and readability (10) | 2/3 | 2/3 |
| **Score** | **94.0** | **96.7** |

## Why A001151E is still NEEDS_REVIEW (honest)

1. **The model differs from the drawing.** The reference prints `.50` and `1.38`; the forward-built model has 0.4375 and 1.5. The replication gate reports "1 unresolved critical mismatch" and the fidelity state cannot be VERIFIED while it stands. Nothing was overridden.
2. **Collisions counted as P0 `CLIPPING`:** `0.938`, `.50` and `2.750` have a drawn line through their text (their text was moved off the dimension line by the horizontal-text change and the layout loop did not clear them), plus text-on-text overlaps INSIDE the generated title-block template (ANGULAR DIM. / SCALE, the proprietary-rights paragraph, CHG.) and `CHARTPAK LEEDS, MASS. SPH 10732`, which the SOURCE prints at its own page edge. The template and source items are not defects of this change but they do block VERIFIED.
3. One low-confidence text item from the source scan needs a human check.

## Matrix (spec 09)

| Test | Status | Evidence |
|---|---|---|
| Source PDF extraction | PASS (cached extraction, v9 path) | `evidence/*/qa.json` |
| Fraction / tolerance round trip | PASS | notes inserted verbatim; `test_note_parsing_reads_the_numbers_without_changing_the_text` |
| Transform / projection | PASS (existing v9 tests, 3/3 views, centre dev <= 0.43 mm) | v9 report |
| Hidden geometry | PASS on A001151E and 117-C (8 of 8 holes) | PDF dashed strokes |
| Four-hole pattern | PASS (pitch + offsets audited, no duplicates) | `fidelity.json` `pitch_audit` |
| Side-port note | PASS (leader attached to the port circle) | `crop300_side_port_leader_and_note.png` |
| Grinding note | PASS (attached to the lower view's right silhouette edge; the model carries no process intent, basis stated) | `crop300_grind_note_leader.png` |
| Outside radius | PASS (Optimized: native R0.250; Exact: candidate reported) | `crop300_exterior_radius_callout.png` |
| Horizontal dimensions | PASS on A001151E; a CAD-only part (115C_ir in standard mode) also 0 rotated; two section-view depth dimensions on a part of the earlier `wrongref` run were rotated before the orientation labelling fix (`dimension.py` now records section / extent dimensions as vertical); not re-run live after that fix | `fidelity.json` |
| Layout stress | **FAIL (honest)**: P0 collisions listed above | `fidelity.md` |
| Strict vs optimized | PASS: Exact keeps source layout and reports the radius as a candidate; Optimized draws it | `evidence/exact`, `evidence/optimized` |
| Mismatched part / PDF | PASS: A001651E's drawing against A001151E's model is rejected as unrelated (0 of 14 dimensions exist), standard drawing produced, never verified | v2_cases `wrongref` |
| Missing PDF (CAD-only) | PASS: three-part batch in standard mode: `cad_only`, no machining notes invented, never VERIFIED | `evidence/cad_only_batch/` |
| Unsupported API | PASS: `SetBrokenLeader2(..., 4)` and preference 372 are not trusted (read-back -1 / refused), documented as E064; the used mode 2 reads back | E064 |
| Repeat generation | PASS: two identical Exact runs give the same requirement statuses, score 94.0 and the same PDF text positions (4 pt cells) | `v2_det1`, `v2_det2` |
| Native reopen | PASS: SLDDRW reopens, rebuilds, notes / dimensions counted (engine `reopen_check.json`) | evidence |
| Export | PASS: valid PDF per run, sheet counts checked | `pdf_check.json` |
| Batch / cancel | PASS: 3-part CLI batch (CAD-only) all built; cancellation covered by the existing v8 R02 gates | `evidence/cad_only_batch/` |
| Existing pipeline | PASS: see tests | below |
| 117-C (a second part with its own PDF) | NEEDS_REVIEW 79.1: P0 `CLIPPING` and `MISSING_REQUIRED_DIMENSION` (the pitch of the H005/H007 pattern in X is not dimensioned), 4 callouts attached | `outputs/solidflow_upgrade/v2_cases` (local) |

## Tests

- `2D-3D-CAD-Test-Generation`: `PYTHONUTF8=1 python -m pytest tests -q` -> **1804 passed, 68 skipped, 0 failed** (1777 before this task + 27 new in `tests/test_reverse_v2.py`).
- `FINAL_UI`: `.venv/Scripts/python.exe -m pytest tests/server -q` -> **189 passed** (184 + 5 new in `test_v2_fidelity_reverse.py`).
- `FINAL_UI`: `node --test tests/unit/*.test.js` -> **323 passed, 0 failed**.
- Browser suite: see the section appended by the final run (`E2E` below).

## Defects found and fixed on the way

- **E064-E066** (macro error log): linear-dimension text orientation, hidden-line modes, attached notes.
- **Stale SOLIDWORKS documents broke the reopen check** (`OpenDoc6` error 65536, "file with the same title already open"): a run that crashed left its `drawing` open and every later run failed its reopen. `CadSession.close_stale_staging` now closes documents in `_staging` folders of this tool's own job stores at the start of each drawing; the user's own documents are never touched.
- **`reverse.cli --out` relative paths** were handed to SOLIDWORKS unresolved (rule 15); now resolved to absolute.
- Dimension orientation was recorded wrongly for extent / section dimensions (they never got horizontal text); fixed.

## Not achieved / open

- **Layout collisions** (P0 `CLIPPING`) are detected and reported but the optimizer does not yet clear the three annotation-over-line cases, and it cannot change the template's own title-block text. A001151E cannot reach VERIFIED until they are cleared and the `.50` / `1.38` model mismatch is resolved by the engineer.
- **Section / detail / auxiliary views** are still not rebuilt (v9 limitation); `117-C`'s missing pitch dimension is the same family.
- **`IDrawingDoc.AutoDimension`** stays unused (E061: a no-op in drawing views); dimensions come from the feature-aware dimensioner.
- The grind note's surface is chosen by proximity to the source note, because neither the model nor the extraction carries the leader's target.
- A flat-ended bore is drawn flat; if the drawing's own dashed geometry shows a drill cone the model does not have, that is a model difference, reported not faked.
- The `evidence/` PDFs / SLDDRW of 116-C and 117-C are from parts already in `data/inputs`.

## Reproduce

```
cd 2D-3D-CAD-Test-Generation            # PYTHONUTF8=1, SOLIDWORKS open
python tools/v9_accept.py --run-id my_exact block                                   # Reference Exact (default with a reference)
python tools/v9_accept.py --run-id my_opt --mode manufacturing_optimized block      # Manufacturing Optimized
python -m reverse.cli run --parts <part.SLDPRT> --out <dir> --template <abs .DRWDOT> --own-sheet-format     # CAD-only batch
python tools/probe_dimtext.py <part.SLDPRT> <template.DRWDOT>                       # E064 probe
cd ../FINAL_UI && .\run.ps1 -Repo ..\2D-3D-CAD-Test-Generation                       # UI: 3D -> 2D, Drawing quality, Verification tab
```

Outputs: `evidence/{exact,optimized,cad_only_batch}/` (SLDDRW, PDF, `fidelity.json`/`.md`), `screenshots/` (300 DPI crops, full pages, live UI), local `outputs/solidflow_upgrade/v2_*` (git-excluded).
