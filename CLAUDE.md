# CLAUDE.md — mti-2d-3d

Guidance for Claude (and humans) working in this repo. Keep it current: when a
rule here turns out wrong, fix it here in the same change.

## What this project is

AI pipeline that turns a 2D engineering drawing (PDF/PNG, one or several
orthographic views) into a parametric **SolidWorks** part (written for 2024, verified on 2025 SP5) for MTI
(iNDustry Labs / AILOT). The hard problem is not reading dimensions — it is
**relative placement**: putting every feature in the right place, on the right
face, referenced from the right datum.

Current status, results, and open decisions live in [STATE.md](STATE.md).
Read it before starting non-trivial work.

## Repo layout

Full map: [REPOSITORY_MAP.md](REPOSITORY_MAP.md) (what moved: [FILE_MIGRATION_REPORT.md](FILE_MIGRATION_REPORT.md)). Reorganised 2026-11-27 (branch `ImprovementsV8`).

```
SolidFlow/                         (repo root, folder UI_Astra)
├── README.md, CLAUDE.md, STATE.md, CHANGELOG.md, REPOSITORY_MAP.md ← start here
├── .env.example                   template only; the real .env is 2D-3D-CAD-Test-Generation/.env (gitignored)
├── 2D-3D-CAD-Test-Generation/     ← all pipeline code (run commands from this dir)
│   ├── main.py, ir_run.py, ...    CLI entry points
│   ├── pipeline/                  2D->3D: extractor -> schema -> validator -> planner/ir -> macro_generator | solidworks_builder
│   ├── reverse/                   3D->2D: reference matching, layout, drawing, dimensioning, comparison, replication, costs
│   ├── bench/                     benchmark prep + scoring
│   ├── utils/paths.py             CENTRAL PATHS - use it, never the cwd
│   ├── config/                    models.json, pricing.json, materials/, drawing_templates/, mti/ (confidential, gitignored)
│   ├── tests/                     pytest suite + golden macro snapshots
│   ├── output/<Part>/             CLI run packages (extraction, report, macros, .SLDPRT)
│   └── Deliverables/<Part>/       hand-off copies (.SLDPRT + design decisions)
├── FINAL_UI/                      Solid Flow UI (server/ FastAPI, web/ vanilla JS, tests/)
├── FINAL_OUTPUTs/                 live generated parts shown in the UI (stored records point here: do not relocate casually)
├── data/inputs/                   source drawings: drawing_pdfs/, verified_drawings/, view_defined_drawings/, simple_parts/, mti_test_set.csv
├── docs/                          by topic: product/, guides/, mti/, scoring/, solidworks/, solidflow-upgrades/, superpowers/, test-reports/, reorg/ (index: docs/README.md)
├── scripts/maintenance/           check_md_links.py (run after moving any doc)
├── archive/                       superseded files, see ARCHIVE_MANIFEST.md
└── graphify-out/                  knowledge graph of the repo (GRAPH_REPORT.md, graph.html)
```

Conventions: no `new/final/copy/updated` names; part numbers, revisions and original drawing filenames are kept as-is for traceability; inputs go under `data/inputs/`, generated files under `output/` or `FINAL_OUTPUTs/`, never beside source. When you move a file, update every reference, run `python scripts/maintenance/check_md_links.py`, and record the move in `FILE_MIGRATION_REPORT.md`. `utils/paths.py::resolve_input` maps the pre-v8 folder names (`DrawingPDFs`, `Simple Parts`, ...) to their new locations.

## Pipeline in one line

`image_prep → extractor (Claude vision, forced tool call) → schema (Pydantic) →
validator (READY/BLOCKED gate) → macro_generator (VBA, default) | solidworks_builder (COM)`

`pipeline/schema.py` is the contract every stage shares. Change it
deliberately, and update the extraction prompt, validator, and generator together.

## Commands

Run from `2D-3D-CAD-Test-Generation/`. On Windows **always** set `PYTHONUTF8=1`
(see error log E008).

```bash
python setup.py                                              # deps + .env
python main.py --drawing <file> --validate-only --debug      # extract + verify, no build
python main.py --from-json output/<P>/<P>_extraction.json    # regenerate macros, no API cost
python main.py --views-folder <dir> --output ./output        # multi-view parts
python run_models.py <folder> --output ./output              # COM build, Windows + SolidWorks only
python rebuild_from_json.py output/<P>/<P>_extraction.json   # rebuild saved extractions in SW, no API cost
python ir_build.py tests/golden/ir/*.json --solidworks       # Feature IR: CadQuery reference + native SW, verified per feature
python ir_run.py --split dev --solidworks                    # drawing -> Astra extract+plan -> reference -> SW (paid, budget-guarded)
python ir_run.py --split held_out --solidworks --output <new dir> --reuse  # official benchmark run: MTI parts read drawing.pdf from MTI_BENCH_DATA (paid)
python main.py --drawing <file> --ir --engine com            # same, one drawing
python main.py --drawing <file> --ir --engine com --record-solidworks   # also record the SolidWorks window during the build (Windows; UI: Run options -> Record Pipeline Run)
python ir_compare.py                                         # v1 vs IR on the dev set (no API)
python mti_discrepancy.py --out ./output --all              # why each part differs from MTI's model; ranked causes (no API)
python mti_markup.py --out ./output <part> ...               # marked-up COPY of MTI's drawing (OCR positions; local only, never commit)
python -m pytest tests/ -v                                   # tests (1804 passing, 68 skipped, as of 2026-12-03)
python tools/v9_accept.py --run-id <id> [--mode reference_exact|manufacturing_optimized] block   # live 3D -> 2D acceptance on A001151E (SOLIDWORKS open); fidelity.json / fidelity.md per part
python -m bench.prep status                                  # benchmark data (needs MTI_BENCH_DATA + ODA_CONVERTER in .env)
python -m bench.prep <copy|dxf|pdf|step|keys|check|link|review|accept|signoff|profile>  # benchmark prep (no API cost)
python -m bench.score <run_dir> [--keys-dir DIR] [--no-sw]   # geometry score 0-100 + stage blame, plus a separate MTI practices score -> scores.json, report.html (no API cost)
python -m bench.fidelity <part_dir|--all run_dir>            # Extraction-to-Model Fidelity 0-100 of the REAL SolidWorks part (STL) vs the extraction; no key, no API cost -> fidelity_score.json (docs/scoring/scoring-rubric-emf.md)
python -m bench.calibrate                                    # planted-error table on real parts; tune bench/score_config.yaml
UPDATE_GOLDEN=1 python -m pytest tests/test_golden_macros.py # accept an intended macro change
python -m pipeline.token_report ./output --html output/usage/usage_report.html  # token & cost report
```

API budget: every paid call is checked BEFORE it is sent against a hard cap
(`API_BUDGET_USD`, default **$20**, across all runs on the machine; ledger
`~/.mti-2d-3d/budget_ledger.jsonl`, outside the repo). A call whose worst case would cross the cap raises
`BudgetExceeded` and the run stops with exit code 9 (`pipeline/budget.py`).
Unpriced models are charged at the highest listed rate, so the cap is conservative.

Token tracking: every model completion is appended to
`<output>/usage/usage_ledger.jsonl` (role, model, provider, part, arm, gate,
attempt, tokens, latency, cost). Prices live in `config/pricing.json` (per provider
and model, with `as_of` and `source`). A `null` price makes the row *unpriced*; it
is never guessed. Use `--reprice` after filling one in.

Env vars: `EXTRACTION_PROVIDER` (`openai` default | `anthropic`), `OPENAI_API_KEY`
(required for openai) / `ANTHROPIC_API_KEY` (required for anthropic), `EXTRACTION_MODEL`
(default `gpt-6.2-astra` / `claude-sonnet-4-6`), `EXTRACTION_CONFIDENCE_THRESHOLD`, `MAX_IMAGE_LONG_EDGE`
(2576), `MACRO_READINESS_THRESHOLD`, `SOLIDWORKS_TEMPLATE_PATH`, `MTI_CALLOUT_DEFAULTS` (`1` default;
`0` leaves vague callouts unresolved, see `pipeline/ir/defaults.py`). Never commit `.env`.

## Hard rules (learned the hard way — see docs/solidworks/solidworks-macro-error-log.md)

1. **No invented SolidWorks APIs.** Every API call must be verified against the
   SW API docs or a recorded macro. `macro_audit.py` bans known offenders
   (`GetModelBoundingBox`, by-name sketch reselection); add new offenders there.
2. **Mirror the macro recorder.** Call `FeatureExtrusion3`/`FeatureCut4` on the
   still-active sketch; never close-then-reselect a sketch by name (E005/E006).
3. **Plan in the drawing frame; model in MTI's frame.** Plans (IR, v1 JSON) keep
   the drawing frame: positions edge-referenced exactly like the drawing (E003).
   The IR SolidWorks compiler then maps the plan *rigidly* (rotation + translation,
   never a mirror) into MTI's convention: base body **centered on the origin**,
   base sketch on the **Top plane**, Mid Plane base, **Up To Next** through cuts,
   each verified by volume with a logged fallback (`convention="mti"`, default).
   The VBA path still uses the lower-left-corner origin. See
   `docs/mti/mti-modeling-standards.md`.
4. **Never select reference geometry by a single hard-coded name.** Always
   provide a position-in-tree fallback (E002; `select_ref_plane`, MTI's
   `SelectPlane` macro pattern).
5. **Cuts are direction-proof** (`ThroughAllBoth`, flip-and-retry) (E005).
6. **Never invent positions.** A position not grounded in extracted data is
   flagged `POSITION ASSUMED`, never guessed silently.
7. **Prohibited features** (loft, sweep, boundary, shell, draft, surfacing,
   helical threads) are never generated. Threads are cosmetic only.
8. **Units:** SW API is meters. Python path: every value through `to_meters()`
   + `assert_meters()`. VBA path: `<drawing value> * UNIT_FACTOR`.
9. **A paid extraction is never lost:** extraction JSON is written for every
   run, READY or BLOCKED. Fix BLOCKED parts by patching JSON + `--from-json`.
10. **Strict structured outputs reject this schema** — keep the forced tool
    call + Pydantic repair retry in `extractor.py`. **Caveat:** forced
    `tool_choice` (`any` / named tool) returns a 400 on Claude Opus 5.5,
    Sonnet 5.5 and Fable 5.1. It works only because extraction runs on
    `claude-sonnet-4-6`. Code on those models (the IR planner, any extractor
    model upgrade) must use `tool_choice: auto` + `strict: true` on the tool
    and an explicit instruction to call it, and keep the Pydantic repair retry.
11. **Every model call is recorded.** Call
    `pipeline.token_tracker.record_completion(response, model=..., provider=..., role=...)`
    right after each completion (roles: `extractor`, `planner`, `auditor_reviewer`,
    `jev`, `other`), inside `scope(gate=..., attempt=...)` where relevant. With no
    active tracker it does nothing, so it's always safe to call.
12. **Every paid call goes through the budget guard:** `budget.preflight(...)`
    before the request, `budget.charge(...)` after. Never catch `BudgetExceeded`
    in a per-item loop; it must stop the whole run.
13. **"Built" means it changed the part.** Check volume after bosses (E013).
    Never call a selection-based feature (fillet/chamfer) without a verified
    selection (E012). The validator FAILS a part missing any extracted feature.

16. **Drawing fidelity (3D -> 2D)**: every dimension / display-mode / attachment API call is proven by its read-back AND by the exported PDF, never by its return value
    (E064-E066: `SetBrokenLeader2(..., 2)` after `OffsetText`, `SetDisplayMode3` mode 1 for hidden lines, `InsertNote` with the edge selected). A required machining note
    without an attached leader, a hidden-line view that exports no dashed strokes, a missing pitch / edge-offset dimension, a clipped or overlapping annotation and a
    mismatched reference are P0: the drawing is never VERIFIED (`reverse/fidelity.py`, `reverse/fidelity_report.py`; VERIFIED = score >= 95, no P0, replication gate passed).
    Never change the model to fit the drawing and never alter a source note's text. A stale `_staging` drawing left open in SOLIDWORKS breaks the next run's reopen
    check (error 65536); `CadSession.close_stale_staging` clears this tool's own.

## When a macro fails on a real SolidWorks machine

1. Log it in `docs/solidworks/solidworks-macro-error-log.md` FIRST (next E-number, symptom,
   root cause, fix, generator rule, test name).
2. Fix `pipeline/macro_generator.py` — never hand-edit a generated `.vba`.
3. Add a regression test in `tests/test_macro_generator.py`.
4. Regenerate with `--from-json`; update golden snapshots only if intended.

## Working conventions

- **Tests:** the non-SolidWorks half (extraction logic w/ mocked API, schema,
  validator, macro generation) must pass on any OS. SolidWorks-only code
  imports `win32com` lazily inside functions — keep it that way.
- **Determinism:** generated macros contain no timestamps or absolute paths;
  golden tests depend on it.
- **Specs before code** for new subsystems: write
  `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`, get it reviewed.
- **Update STATE.md** whenever a milestone lands, a part's status changes, or
  an open decision gets made.
- **Knowledge graph:** `graphify-out/GRAPH_REPORT.md` summarizes structure; for
  "how does X connect to Y" questions run `graphify query "<question>"`. After
  large changes, refresh with `/graphify . --update`; where that skill isn't
  available, `python graphify-out/ast_update.py` refreshes the code layer (no LLM).
- **Test days:** record each one in `docs/test-reports/YYYY-MM-DD-test-report.md`
  (what ran, successes, failures, costs from `~/.mti-2d-3d/budget_ledger.jsonl`, decisions, next steps).

## MTI modeling standards (2026-10-11)

MTI's own practices: `docs/mti/mti-modeling-standards.md`; design and phases:
`docs/superpowers/specs/2026-10-11-mti-modeling-standards-design.md`.

- **"General best practices, not hard and fast rules."** Apply what the compiler
  can verify. Report the rest as advisory `mti_*` findings
  (`pipeline/ir/mti_review.py`). Never block a part over a practice.
- **MTI Std 202.02.0003 is confidential.** It lives only in
  `config/mti/*.local.json` (gitignored; a test checks this) and is read by
  `pipeline/mti_standards.py`. Never commit it, never put it in a model prompt, and
  never copy its values into tests or docs (tests use a synthetic table). Without
  it, the pipeline falls back to the generic chart in `fasteners.py`.
- **Hole Wizard for bolt holes, cut-extrude for the rest, Up To Next for through
  holes** (`swEndCondUpToNext` = 11, never 2; E021). Hole Wizard holes are always
  volume-verified and fall back to a plain cut. Use `solidworks_builder.typed()` for
  members late binding can't reach, and `com_doubles()` for double arrays.
  Tapped holes: Hole Wizard tap with a **cosmetic** thread (`Value7`), never real
  threads. Blind Hole Wizard holes keep the 118° drill point, credited exactly in
  the volume check. Hole + pattern = one feature on construction geometry (E022).
  **Programmatic sketches never rely on inference** (E020–E022): set coordinates
  explicitly and read them back. Every sketch is fully defined (`define_sketch`,
  E023): model-edge datums, then an origin anchor. Never an anchor in a Hole Wizard
  sketch. Batch builds close each part after saving (E024). Never generate MTI's "generally avoid" features (sweep, loft, shell,
  draft, ribs, splines, real threads, ...).

## MTI test files: "[MTI] Parts + Drawings Audit" (Google Drive, added 2026-10-26)

**Where.** Google Drive folder **[MTI] Parts + Drawings Audit**
(folder id `10wfwK0XK_IjcvvU84tfB7NDq0WqhpaKw`, owner account ggould@nd.edu).

- **Local sync.** It is meant to sync to `G:\My Drive\[MTI] Parts + Drawings Audit` or
  `G:\Shared drives\[MTI] Parts + Drawings Audit`. As of 2026-10-26 **Google Drive for
  desktop is not installed on this PC** (no G:, no DriveFS).
- **Composio.** Access goes through the Composio Google Drive connection instead:
  `GOOGLEDRIVE_FIND_FILE` with `'<id>' in parents` to list, `GOOGLEDRIVE_DOWNLOAD_FILE` to
  fetch by file id.
- **If it ever syncs locally,** check both G: paths first. The folder name contains square
  brackets, so quote every path and use `-LiteralPath` in PowerShell.

**Layout.**

- `A-Series\<PartNumber>\`, `SB-Series\<PartNumber>\` and `Other-Series\<PartNumber>\`: one
  folder per part, holding the 2D drawing (`.PDF` scan or `.DWG`) and, if one exists, the 3D
  model (`.SLDPRT`/`.SLDASM`).
- `_Needs Review\`: old revisions and unrecognized names. **Skip it.**
- **Scan of 2026-10-26, excluding `_Needs Review`:** 301 part folders (242 A, 56 SB, 3 Other),
  443 files (186 PDF, 142 DWG, 114 SLDPRT, 1 SLDASM).
- **Test set: 63 parts with both a drawing and a model** (34 A, 27 SB, 2 Other; 39 PDF and 24
  DWG drawings). The drawing is the input; the existing SLDPRT is the ground truth.
  - Listed in **`2D-3D-CAD-Test-Generation/bench/mti_test_set.csv`** (identical copy at
    `data/inputs/mti_test_set.csv`): series, part number, drawing format,
    Drive paths, Drive file ids, notes.
  - 2 folders have a model but no drawing: A00687E and A09126 (an assembly).

**Naming rules.**

- **A-Series:** A + 5-digit part number + sheet digit + E/M suffix, e.g. `A001151E` = part
  A00115, sheet 1, E. **E and M are separate parts.** Models named `MTI0xxxxx` belong to part
  `A0xxxx` (`MTI004039E.SLDPRT` ↔ `A040391E.DWG`).
- **SB-Series:** SB + 5-digit number, with -dash detail numbers. Old 7-digit names are the same
  parts (`1367402E` = SB13674-02).
- **Family folders hold many details:** SB13674 has 12 sheets and 45 models, SB01783 2 and 5,
  SB12052 2 and 3, SB18461 5 sheets and 1 model. These need drawing-to-model pairing by
  detail number before they can be scored.

**Rules.**

- **The Drive folder is READ-ONLY.** Never modify, move, rename, upload to or save into it.
- Write every generated part and test result to `output/<PartNumber>/` in this project.
- **Macros:** run SolidWorks VBA macros over COM (`SldWorks.Application`, pywin32) with
  `RunMacro2` on MTI's `.swp` files. **They are not in this repo yet; ask the user where they
  are.** Ask before running any macro on the test set.
- **Tools:** `mti_batch.py` (drawing PDF → verified SolidWorks part, budget-guarded),
  `mti_groundtruth.py` (MTI's SLDPRT → `ground_truth.step`; open only in a SolidWorks
  session that is already up, E025), `mti_score.py` (IoU vs MTI's model). First batch:
  `docs/test-reports/2026-10-26-test-report.md`.

## Next phase (designed 2026-09-28 — read before building)

Roadmap: `docs/superpowers/specs/2026-09-28-ai-cad-roadmap-design.md`, with one spec
each for A (Feature IR v2), B (auditor loop + Jev) and C (placement benchmark).
Rules that already apply to new code:

- **IR numbers are expressions over dimension IDs** (`"D003 / 2"`), never free
  floats. A literal other than 0/1/2 needs a justification.
- **One part frame; global coordinates.** `on:` only picks the start face and
  the into-material direction. No per-face local sketch frames.
- **Deterministic audit findings can't be overruled** by Jev or the LLM reviewer.
  Those two can only add findings.
- **Jev is text-in, discrete-out.** Never ask it for or about numbers.
- **The benchmark split is fixed in `bench/manifest.yaml`.** Never tune prompts or
  the IR on held-out parts.
- **Model IDs are pinned in `config/models.json`** (`gpt-6.2-astra` since 2026-12-08), never hard-coded
  at call sites. **Decision 2026-10-04: GPT-6 Astra only.** No Anthropic/Opus path and no
  model benchmark.

## v5 additions (2026-11-25): materials and 3D -> 2D

New commands (run from `2D-3D-CAD-Test-Generation/`, `PYTHONUTF8=1`):

```bash
python tools/material_e2e.py --part A001151E --out <dir> [--scenarios steel copper pla none unmatched standard failassign]   # real SOLIDWORKS, no API cost
python -m reverse.cli template --out config/drawing_templates --variant solidflow-ansi-b|solidflow-ansi-c|solidflow-a3     # native .drwdot + .slddrt
python -m reverse.cli run --parts a.SLDPRT ... --out <dir> --template <abs .drwdot> --own-sheet-format                      # parts -> SLDDRW + PDF + STL
python -m reverse.cli fixtures --src <folder of .SLDPRT> --out <dir> --template <abs .drwdot> --own-sheet-format           # every fixture + summary.json/md
python -m pytest tests/test_materials.py tests/test_reverse.py -q                                                          # offline tests (no SOLIDWORKS)
```

Hard rules learned (see `docs/solidflow-upgrades/api_validation.md`):

14. **Material assignment**: `SetMaterialPropertyName2` needs the ACTIVE CONFIGURATION'S REAL NAME (not `""`) and only honours databases in a registered
    "Material Databases" folder; register the folder temporarily and restore the user's list (`pipeline/materials/native.registered_database`). Read back after
    save + reopen. Unknown density/price/material => the cost is *unavailable*, never $0. Demo prices are always labelled
    "Illustrative material estimate - not a supplier quote". Never guess a grade or temper; fuzzy matches are suggestions only.
15. **Reverse pipeline**: the native part is the geometry authority (never the STL). The source SLDPRT is only opened silently and never saved (hash before/after);
    never close a document the user opened; pass ABSOLUTE paths to SOLIDWORKS (it resolves relative ones against its own cwd); set view scale per view
    (`IView.ScaleDecimal`); build sketch geometry with `SketchManager.AddToDB = True`; clear the selection before `InsertNote`; re-read the title before closing a
    document that was saved as a template. A dimension is `covered` only after its read-back value matches the exact model-space geometry in the view plane.
    Tolerances, finish, threads and datum intent are never invented: they become `review_required` items. Output is always `PRELIMINARY / FOR REVIEW`.

## v12 additions (2026-12-09): reference planes for inclined features

Spec: `docs/superpowers/specs/2026-12-09-reference-plane-datum-design.md`; error log E067. An inclined or oblique feature is **never
"unsupported"**: the planner builds a `datum` (reference plane) square to its axis and sketches the feature on it
(`"on": "datum(F###)"`). Rules:

- **A datum is signless**: `base` plane + named `tilt` axis + `angle` in (0, 90] degrees; never a rotation sign.
- **A feature on a datum** is a prism (circle/rect/polygon) with offset 0 and a finite depth along the plane's +normal, (u, v) local to the
  plane. No `thru`, no patterns, no holes. Gate 1 rejects violations (`datum_*` codes).
- **SolidWorks** builds the plane as a designer would (hinge line mark 0 + base plane mark 1, `InsertRefPlane(4, 0, 16, rad, 0, 0)`) and
  READS IT BACK (normal, origin); a wrong plane is undone and the feature fails honestly. Never trust the return value (E067).

## v13 additions (2026-12-10): drawing standards review (3D -> 2D)

Report `docs/solidflow-upgrades/iso-3d-to-2d/FINAL_REPORT.md`, runbook `RUNBOOK.md`. Rules:

- **Advisory and flagged.** `SOLIDFLOW_ISO_REVIEW=1` writes `drawing_ir.json` + `iso_review.json`; default off. The review never changes a verification status.
- **No compliance claims.** Every rule in `config/iso_rules/registry.json` carries a `verification_status`; none says "ISO compliant". Do not copy standard text into the repo. `blocked` (data not recorded) is never a pass.
- **A new rule needs a check in `reverse/iso_review.CHECKS` and a named test** (a meta-test enforces both).

## v9 additions (2026-12-02): weldments

Docs: `docs/weldments/` (README, API, ARCHITECTURE_DECISIONS, MIGRATION_MATRIX, TEST_REPORT). Code: `pipeline/weldments/`, `weldment_run.py`, `FINAL_UI/server/weldments_api.py`.

```bash
python weldment_run.py --fixture frame --worker mock --out output/weld_runs                       # no SolidWorks, no API cost
python weldment_run.py --from-ir <plan.json> --worker solidworks --out ../FINAL_OUTPUTs           # real build, Windows + SolidWorks open
python weldment_run.py --drawing <pdf> --worker solidworks --out ../FINAL_OUTPUTs                 # PAID extraction (budget guard)
python weldment_run.py --correct <run-id>:<rev> --patch patches.json --worker solidworks --out ../FINAL_OUTPUTs
```

Rules (extend the hard rules above):

14. **A weldment run type is its own store** (`<root>/weldments/<run-id>/rev-NNN/`); never read or write a part run's folder from it, never fall back to one.
15. **A revision is never overwritten once terminal.** Corrections and retries create the next revision. Manifest paths are relative, every artifact has sha256 and size, nothing is served unless registered.
16. **The final STL comes from the REOPENED saved native file** and is `final` only when its recorded native hash equals the saved file's. A mock run is never final and never earns a definitive score.
17. **Never invent a weldment specification.** Missing profile / endpoints / units pause the run (`needs_input`); a missing weld size stays unknown; contact is not a weld; a weld the drawing requires modeled fails honestly (this build records welds, it does not model them).
18. **Model pins and the materials module are v8's.** The branch's GPT-6.2 pin and `materials.py` were not ported (see `docs/weldments/MIGRATION_MATRIX.md`).

## v14 additions (2026-12-10): drawing-quality hard gates (3D -> 2D)

Contract `01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/DRAWING_QUALITY_CONTRACT.md`; code `reverse/drawing_quality.py` (gates DQ01-DQ08), layout in `reverse/planner.py::_layout_dq`,
section placement in `reverse/section_views.py::_slide_along_alignment`. Rules:

- **No score overrides a gate.** `production_ready` is the AND of eight measured gates; a failed *or unmeasured* gate blocks production and keeps the verification status off `passed`.
- **The isometric is mandatory**: one native view, top-right of sheet 1, Shaded With Edges, proven by READ-BACK after reopen (`GetDisplayMode2`, `GetDisplayEdgesInShadedMode`, `GetOrientationName`, `GetOutline`) and by raster coverage in the exported PDF. Never a screenshot or overlay as a view.
- **Evidence comes from the reopened drawing and the PDF, never from the plan.** `reopen_check.json` carries per-view outline / display mode / orientation; `annotation_inventory.json` carries attachment and leader counts.
- **Tolerances, finish, thread specs and datums are never invented**: they stay review items and are excluded from DQ04's defect list (but listed in its evidence).
- Flags: `SOLIDFLOW_DQ_GATES=0` (no gate evaluation), `SOLIDFLOW_DQ_LAYOUT=0` (previous planner placement). Reference replication keeps the source scale/layout and does not use the DQ layout.
- A section view stays on its parent's alignment line; its label band (`SECTION_LABEL_BAND`) must be clear and on the sheet.
- **Instance and raster hygiene (v14.1):** shaded views only rasterise on a VISIBLE SOLIDWORKS instance; the connector makes a hidden attached instance visible and `SOLIDFLOW_SW_PID=<pid>` picks one explicitly (never kill an automation instance from code). DQ01 reads the isometric raster pixels (`drawing_quality.raster_health`): a black or empty shaded image blocks production. The repair loop exports raster-free (isometric on hidden-lines) and the final PDF goes through `engine._export_final_pdf`.
- **Use `ViewCtx.real_axes()`, never `planner.VIEWS`, to decide a view's horizontal/vertical axes** (the view projected beside a *Top base is the *Right view turned).

## v15 additions (2026-12-10): Assembly and Weldments

Docs `docs/assembly/` (README, ARCHITECTURE, API, FINAL_REPORT, evidence/); plan `02_Assembly_and_Weldments/`. Code `pipeline/assembly/`, `pipeline/weldments/{profiles,paths,trim}.py`, `FINAL_UI/server/assembly_api.py`.

```bash
MCAGENT_ASSEMBLY=1 ./run.sh --repo <repo>                                        # Assembly routes are OFF without the flag
python tools/assembly_live.py --out ../outputs/assembly_live --all               # real SolidWorks, every fixture, no API cost
python -m pytest tests/test_assembly_core.py tests/test_weldments_v15.py -q      # no SolidWorks
```

- **An assembly run type is its own store** (`<data>/assemblies/a-*/rev-NNN/`); never read or write a part or weldment run folder from it. Terminal revisions are never rewritten; corrections create the next revision.
- **DOF, redundancy and conflicts come from the independent solver** (`pipeline/assembly/solver.py`), never from `GetRemainingDOFs` (unreliable). A conflicting mate is withheld from the native build and reported; intended motion is reported, never silently constrained.
- **Mirrors are never applied** (proper rotations only). A missing configuration, reference or pose is a blocking finding that pauses the run (`needs_input`); nothing is guessed.
- **Native placement is proven by read-back**, not return values: write the transform with `Transform2` after `AddComponent5` (it centres the bounding box), match faces in the component's local frame, use typed COM calls for `AddMate5`, check a distance mate's sign against the solver (`IMate2.Flipped`).
- **The mock worker is a reference preview**: native checks are `unknown`, never final, no definitive score; its model is served only with `?preview=1`.
- **Weldments build members at their finished extents** (`trim.effective_ir`) because SolidWorks merges overlapping members; the IR stays the centerline record. The independent cut list is the check on the native one. A joint treatment that is not stated is never trimmed. Native miter is built for planar (z = 0) layouts through a corner-treated structural-member group (`weldments/native_corners.py`; read back, expected length = overall); cope / extend and other layouts stay square and fail `TRIM-native-miter`.
- **A profile with no reference cross-section is listed but unbuildable**; never substitute the nearest size. Mass only with an explicit density.
- **UI selectors**: the Assembly page reuses `wf-*` classes; scope specs to `#page-assembly` / `#page-weldments`.
- **Optional run outputs (v15.2)**: run option `record` / `SOLIDFLOW_ASM_RECORD=1` records the SolidWorks window; `export_drawing` adds an overview drawing + PDF proven by read-back after reopen. Neither is required for a run. Never run two live SolidWorks batches at once (the RPC link dies); a stale same-named document from another run blocks the reopen check, so the worker closes this tool's own twins.
- **Solver**: independent groups are solved separately and merged; a connected group stays ~O(mates^2).

## v16 additions (2026-12-11): Parts to Assembly

Docs `docs/parts-to-assembly/` (README, UI); code `2D-3D-CAD-Test-Generation/pipeline/parts_to_assembly/`, `FINAL_UI/server/parts_assembly_api.py`.

```bash
python -m pipeline.parts_to_assembly.run_benchmark --level 3|4     # live: SolidWorks + OBS; reads ONLY Input_Parts / Assembly_Drawing / BOM; old Output moved to Output/_previous_runs/
python -m pipeline.parts_to_assembly.score --output <Output> --evaluator <Evaluator_Only/Level_N> --level N   # separate final stage; needs QA/outputs_frozen.json
python -m pytest tests/test_parts_assembly_core.py tests/test_parts_assembly_sw_mock.py -q   # no SolidWorks
```

- **No benchmark-specific knowledge.** Relationships come from drawing/BOM evidence + B-rep geometry + the numerical solver; never read `Evaluator_Only` or reference CAD while building. Ambiguity (e.g. which holes of a pattern) is an assumption to report, never tuned to the reference.
- **Full definition is proven by `IComponent2.GetConstrainedStatus == 3` (swFullyConstrained) after rebuild, reopen and Pack-and-Go reopen**, not by the independent DOF model alone. Only the base is fixed.
- **Auto-space in a native exploded step is kept only if read-back matches the swept-path-checked plan**; otherwise the step is removed and redone plain (logged).
- Recordings land in `<Output>/Recordings/` (MKV + MP4). Stop only OBS recordings this tool started.
