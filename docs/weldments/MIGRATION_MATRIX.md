# Weldment migration matrix

Source: branch `claude/charming-brahmagupta-p1yjaw` of `INDL-AILOT/mti-2d-3d` at `ac45d4c` (reference copy of the
weldment-relevant files in `charming_branch_pipeline/`, read-only; full history via `git fetch indl`).
Target: this repository (v8, `ImprovementsV8` lineage, base `eea7e45`).

**Method.** Not a wholesale merge and not a file copy. For each pipeline file the branch changed, a 3-way merge was
made against the common ancestor `eea7e45` (line endings normalised first: the branch mixes CRLF and LF), so v8's own
changes (recording, telemetry, Hole Wizard preflight, materials package, markup, reverse pipeline) are preserved.
Conflicts were resolved by hand (below). Branch changes unrelated to weldments were excluded.

| Source (branch) | Target (v8) | Disposition | Behaviour change | Test |
|---|---|---|---|---|
| `pipeline/weldment_members.py` | same | **ported** (new) | none to existing code; SolidWorks Weldments toolset builder, verified live (E046) | `tests/test_weldment_members.py` (branch) |
| `pipeline/cut_list.py` | same | **ported** (new) | none; reads / refreshes the native cut list | `test_weldment_members.py`; native run |
| `pipeline/ir/model.py` | same | **merged** (clean) | adds `structural` feature kind, `Member`, `weldment`/`members`, `check_weldment`, path profiles; old plans still validate (`ir_version` unchanged for them) | `tests/test_ir_weldment.py` (branch) + v8 IR tests |
| `pipeline/ir/compile_cadquery.py`, `cq_runtime.py` | same | **merged** (clean) | `Model.structural`, weldment rules, fixes E041-E043, E049 | `test_ir_compile_cadquery.py`, `test_ir_weldment.py` |
| `pipeline/ir/compile_solidworks.py` | same | **merged, 6 conflicts resolved by hand** | weldment handlers (`insert_weldment`, `structural`, `check_members`, member bodies, edge ops last / E048, rebuild check). Kept v8: Hole Wizard preflight, material hook (`material=`), `on_ready/on_built/on_action` recording hooks. Dropped the branch's `assign_material` / `pipeline.materials.assign_plan_material` (the branch's `materials.py`) | `test_ir_compile_solidworks.py` (both sides' tests kept), native runs |
| `pipeline/ir/sections.py`, `member_score.py`, `order.py`, `plan_checks.py` | same | **ported** (new) | profile cross-section table; per-member scoring; fillets/chamfers last; plan self-checks | `test_member_score.py`, `test_plan_checks.py` |
| `pipeline/ir/{expr,defaults,from_v1,score}.py` | same | **merged** (clean) | trig in plan expressions, callout defaults, scoring helpers | `test_ir_expr.py`, `test_ir_defaults.py` |
| `pipeline/ir/mti_review.py` | same | **merged**, branch material call removed | countersink Hole Wizard advice, `mti_material` info finding. Removed `materials.plan_findings` (branch module not ported) | `test_mti_standards.py` |
| `pipeline/mti_standards.py` | same | merged (clean) | countersink table lookups | `test_mti_standards.py` |
| `pipeline/planner.py` | same | merged (clean) | weldment / structural prompt, `history`, `max_repairs`, trig; **model pin NOT changed** (see below) | `test_planner.py` (pin assertions kept at `gpt-6-astra`) |
| `pipeline/extractor.py` | same | merged (clean), default model restored to `gpt-6-astra` | truncation detection, `drop_nonpositive`, `user_text`/`requery` for tiles, MATERIAL box text verbatim | `test_extractor.py` |
| `pipeline/schema.py` | same | **merged, 1 conflict**: kept v8 `material_extraction`, took the branch's verbatim `material` description | description only | schema tests |
| `pipeline/ocr_locate.py`, `utils/image_prep.py` | same | merged (clean) | OCR optional (no wheel for Python 3.14); image prep fixes | `test_ocr_locate.py` |
| `pipeline/staged/*` | same | **ported** (new) | staged (tiled) extraction + planning for large weldments; **not wired into `ir_pipeline.run_part`** (see below) | `tests/test_staged.py` (branch) |
| `pipeline/ir_pipeline.py` | same | **hybrid, by hand**: kept v8 `run_part` (telemetry, recording, materials); added `Built`, `gate_and_build`, `self_check`, `plan_check_lines` and the plan self-check step | plan self-checks run once per part (a flawed plan goes back to the planner once, never blocks). Staged route, autonomous `decision_log` and per-part budget were **not** ported | `test_plan_checks.py` |
| `pipeline/validator.py` | same | **not ported** (only the branch's `_check_material`, which needs `pipeline/materials.py`) | none | - |
| `pipeline/materials.py`, `config/mti/materials.example.json`, `config/mti/README.md` | - | **not ported** | v8 has `pipeline/materials/` (a package; a same-named module cannot coexist). Material assignment stays v8's | - |
| `config/models.json`, `config/pricing.json` | - | **not ported** | the branch pins GPT-6.2 Astra (ggould, 2026-11-24, no A/B); v8 rule: pins are a benchmark-visible change. Left at `gpt-6-astra` | `test_planner.py` |
| `bench/*`, `mti_*.py`, `demo*.py`, `weldment_demo.py`, `public_*`, `ir_run.py` changes | - | **not ported** | benchmark/scoring and demo work, out of scope for the weldment feature | - |
| `docs/solidworks-macro-error-log.md` E040-E050 | `docs/solidworks/solidworks-macro-error-log.md` | **appended**, original numbers kept (branch E037-E039 are different entries and were not ported) | docs only | - |
| `weldment_demo.py` (hard-coded 27 x 21 frame) | `pipeline/weldments/fixtures.py` | **converted into a fixture**, not a UI demo | the same frame is now a hand-authored IR fixture used by tests and `weldment_run.py --fixture` | `tests/test_weldments.py`, native smoke |
| `mti_survey.py` | - | **not ported** | read-only MTI library survey; reads Drive-synced customer data, not needed by the weldment pipeline | - |

## New in this repository (not from the branch)

| Path | Role |
|---|---|
| `pipeline/weldments/schema.py` | versioned Weldment IR (members, instances, joints, weld symbols, unknowns, provenance) and the specification gate |
| `.../store.py` | run / revision store, atomic manifest, sha256, safe paths, events, cancel flag |
| `.../orchestrator.py` | stages, state machine, publication, retry, cut list export |
| `.../extract.py` | drawing -> IR through the existing extractor and planner (paid; budget-guarded) |
| `.../to_plan.py` | Weldment IR -> Feature IR `BuildPlan` (the one bridge to the existing compilers) |
| `.../reference.py`, `mesh.py` | independent CadQuery member solids; STL parser and checks |
| `.../worker_mock.py`, `worker_solidworks.py` | labelled mock worker; real native worker (build, save, reopen, STL from the reopened file) |
| `.../scoring.py`, `corrections.py`, `snapshot.py`, `fixtures.py`, `base.py` | rubric and gates; revisioned corrections; API view; fixtures; worker contract |
| `weldment_run.py` | CLI |
| `FINAL_UI/server/weldments_api.py` | routes, mounted behind `MCAGENT_WELDMENTS` |

## Deliberately not carried, and why

- **Staged large-weldment route, autonomous decisions, per-part budget** (`ir_pipeline.run_part` in the branch): they rewrite
  `run_part`, which v8 has since extended (telemetry, recording, materials). The building blocks (`pipeline/staged/`) are in
  the tree and tested, so wiring them into the weldment extractor is a follow-up, not a rewrite.
- **Non-structural features** (plates, holes) in a weldment plan are not carried by the Weldment IR v1; the extractor reports them as warnings.
- **Weld symbols** are not read by the v1 vision schema; welds enter the IR only through a correction or a hand-authored plan.
