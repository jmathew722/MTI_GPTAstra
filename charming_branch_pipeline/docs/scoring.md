# Running and understanding the benchmark scorer (`bench.score`)

**Audience:** a Claude agent (or engineer) asked to score pipeline output, build answer keys, or explain
a score. Part A tells you how to operate the scorer safely. Part B is the reference for how every number
is computed. Read Part A fully before running anything; consult Part B when you need to explain or
change a score.

All code paths are relative to `2D-3D-CAD-Test-Generation/` unless they start with `../`. Every tunable
number lives in `bench/score_config.yaml`. Values below match it as of 2026-11-23.

Design specs:
- `../docs/superpowers/specs/2026-10-24-benchmark-scorer-design.md` (scorer)
- `…/2026-10-25-practices-score-design.md` (practices)
- `…/2026-11-09-scorer-in-pipeline-design.md` (pipeline integration)

---

# Part A — Operating the scorer

## A1. What the scorer does, in one paragraph

It takes a pipeline run folder and grades each part's SolidWorks result against a signed answer key for
its drawing:
- **Matching:** feature by feature (holes, bores, steps, chamfers…), after lining the two parts up.
- **Credit:** each error is graded against the drawing's own tolerance.
- **Weighting:** by feature importance.

It writes a 0–100 **geometry score**, an **exact** flag, a separate 0–100 **MTI practices score**,
and blames every lost point on a pipeline stage. **It makes no API calls and costs nothing.**
SolidWorks is used only to export parts to STEP and read feature trees.

## A2. Ground rules (follow these always)

1. **The scorer is free; the pipeline is not.** Never start `ir_run.py`, `mti_batch.py` or
   `demo.py --live` to get something to score without the user's go-ahead: they make paid API calls.
   Scoring an existing run folder is always fine.
2. **MTI data is confidential.** Answer keys, reference STEPs and MTI's drawings live outside git, in
   `MTI_BENCH_DATA` (default `C:\Users\USER\mti-bench-data` on the dev machine). Never copy them into
   the repo, never commit them, never paste their values into docs or prompts. The `output/` folder is
   **not** git-ignored, so never leave MTI drawings or keys there unless they're excluded locally
   (`.git/info/exclude`).
3. **Source folders are read-only.** MTI's OneDrive and Google Drive dataset folders must never be
   written to. `bench.prep keys-from` refuses to write into its source.
4. **Don't change `score_config.yaml` on your own.** The numbers were calibrated with the user. Propose
   changes; apply them only when asked.
5. **Held-out parts.** `bench/manifest.yaml` splits the 19 benchmark parts into 4 dev and 15
   held-out. Use held-out results as information. **Test and iterate on dev parts only**, and run
   held-out parts only in an official measurement run.
6. **Don't trust a surprising score until you've checked the key.** Twice, a "wrong" part was right and
   the key was wrong (§A8). Before reporting a bad result as a pipeline failure, look at the drawing.
7. **Report honestly.** Say which parts were not scored and why, and whether keys were drawing-checked
   or model-only.

## A3. Environment

Run every command from `2D-3D-CAD-Test-Generation/` with UTF-8 forced:

```powershell
cd <repo>\2D-3D-CAD-Test-Generation
$env:PYTHONUTF8 = 1          # mandatory on Windows (error log E008)
```

- **Python:** the project venv. On the dev machine this is
  `C:\Users\USER\mti-2d-3d\.claude\worktrees\repro-sw2024\2D-3D-CAD-Test-Generation\.venv\Scripts\python.exe`
  (Python 3.14), shared by the worktrees. It needs `scipy`, `numpy`, `cadquery` (OCP), `pyyaml`,
  `pymupdf`, `ezdxf` and `pywin32`. They're all in `requirements.txt`, except that
  `rapidocr-onnxruntime` has no Python 3.14 build; it's optional and the pipeline runs without it.
- **`.env`**, kept at the repo root (one `.env` only; CLAUDE.md):
  - `MTI_BENCH_DATA`: the folder with the 19 benchmark keys. **Required** unless you pass `--keys-dir`.
  - `ODA_CONVERTER`: path to ODA File Converter. Needed only to build keys from DWG drawings.
- **Check the data is reachable** before scoring:
  ```powershell
  python -m bench.prep status          # lists the 19 benchmark parts, their files, flags and sign-off
  ```

## A4. SolidWorks

- The scorer needs SolidWorks to **export each `*_ir.SLDPRT` to `generated.step`** and to **read its
  feature tree** (practices). With `--no-sw` it uses cached `generated.step` / `feature_tree.json`
  instead and never connects.
- It connects to an already running SolidWorks through COM (`bench.sw_tasks.connect()`).
- **Known quirk:** SolidWorks drops out of COM after a few idle minutes ("Operation unavailable").
  - **Fix:** stop it, start it again, wait about 35 s, then connect.
  - **The user has allowed restarting SolidWorks** when needed. Still never kill it while the user is
    working in it unasked.

  ```powershell
  $ok = python -c "from bench import sw_tasks; sw_tasks.connect(); print('ok')" 2>$null
  if ($ok -ne 'ok') {
      Stop-Process -Name SLDWORKS -Force -ErrorAction SilentlyContinue; Start-Sleep 3
      Start-Process "C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\SLDWORKS.exe"; Start-Sleep 35
  }
  ```
- Parts are opened read-only for export and closed afterwards; nothing is saved.

## A5. Commands — common tasks

| Task | Command |
|---|---|
| Score a whole run folder | `python -m bench.score <run_dir>` |
| Score some parts | `python -m bench.score <run_dir> --parts A050211E A050471E` |
| Score without SolidWorks (cached STEPs) | `python -m bench.score <run_dir> --no-sw` |
| Use keys from another folder | `python -m bench.score <run_dir> --keys-dir <dir>` (e.g. `<MTI_BENCH_DATA>/audit` for audit parts) |
| Try a config change without editing the file | `python -m bench.score <run_dir> --config my_overrides.yaml` (deep-merged over the defaults) |
| Score automatically after a pipeline run | Default for `ir_run.py`, `mti_batch.py`, `demo.py`; `--no-score` skips it, `--keys-dir` overrides |
| See the planted-error calibration table | `python -m bench.calibrate` |
| Run the scorer's tests | `python -m pytest tests -k "bench" -q -p no:cacheprovider` (full suite ≈ 2 min) |

### Exit codes (`python -m bench.score`)

| Code | Meaning |
|---|---|
| 0 | Every part was scored, or reported as not scored for a known reason |
| 1 | At least one part errored (e.g. unreadable STEP). See its `error` field |
| 2 | Configuration problem, missing run folder, or no part with a key |
| 3 | SolidWorks was needed for an export but is unreachable. Nothing was written. Restart SolidWorks (§A4) or use `--no-sw` |

### "Not scored" statuses (a part row with `status` instead of `score`)

| Status | Meaning | What to do |
|---|---|---|
| `not scored (no key)` | No `key.json` for this part in the keys folder (or `MTI_BENCH_DATA` unset) | Build a key (§A7) or pass the right `--keys-dir` |
| `not scored (unsigned key)` | The key has open flags nobody resolved | Review and sign (§A7); don't sign without the user |
| `not scored (needs SolidWorks export)` | There's an SLDPRT but no `generated.step`, and SolidWorks was off or unreachable | Run without `--no-sw` with SolidWorks up |

A part whose pipeline run **failed to produce any part** is scored **0**, with blame from its
`ir_report.json` (e.g. planner or cadquery). That's a real result, not "not scored".

## A6. Run folder layout

`bench.score` expects one folder per part: `<run_dir>/<part>/`, as written by `ir_run.py` and
`mti_batch.py`.

| File | Required? |
|---|---|
| `*_ir.SLDPRT` (the SolidWorks part) | Yes, unless `generated.step` exists |
| `generated.step` | Written by the scorer; reused when newer than the SLDPRT. Flagged `stale` if older under `--no-sw` |
| `reference.step` | For blame (if missing, blame can't tell planner from SolidWorks) |
| `plan.json`, `ir_report.json` | For blame and practices C1/C2/C6 |
| `<part>_extraction.json` | For extraction blame. Also found via `ir_report.json`'s `extraction` path |
| `feature_tree.json` | Written by the scorer (practices cache) |

## A7. Answer keys

- **Benchmark parts (19):** `MTI_BENCH_DATA/<part>/key.json`, plus `reference.step`, `drawing.pdf`,
  `drawing.dxf` and `review.html`. All 19 are signed. Don't rebuild them unless asked.
- **Other parts:** build keys from any folder of MTI models and drawings:
  ```powershell
  python -m bench.prep keys-from "<folder>" [--out DIR] [--parts P ...] [--no-sw] [--units mm]
  ```
  - **Input:** `<folder>/<part>/` holding a model (`ground_truth.step`, `*.step` or `*.SLDPRT`) and a
    drawing (`*.DWG`, `*.DXF` or `*.PDF`).
  - **Output** goes to `<MTI_BENCH_DATA>/audit/<part>/` by default.
  - **DWG/DXF drawings** are crosschecked and auto-signed if clean; if not, the key needs a person.
  - **PDF scans** get a **model-only** key.
  - **Several drawings or models in one folder** fail with "pair by detail number". Pairing is never
    guessed.
  - **SLDPRT models** need SolidWorks; **DWG drawings** need `ODA_CONVERTER`.
- **Overlapping tool:** Ginger's `mti_keys.py` does the same for DWG audit parts. Both are kept until the
  team decides.
- **Status:** `python -m bench.prep status [--root <MTI_BENCH_DATA>/audit]`.
- **Sign / promote:**
  - `python -m bench.prep signoff --parts P --by NAME [--root …]`: **only on the user's instruction.**
  - `python -m bench.prep accept --by NAME …` resolves open flags by the drawing-wins policy, also
    only when told to. A human-signed key that gained flags keeps its sign-off (`signoff.amended`
    records the policy resolution); an auto-signed one becomes human-signed (`signoff.previous`).
- **Re-link tolerances** after any `check`: `python -m bench.prep link`.
- **After the cross-check grows** (new checks, as on 2026-11-30): `python -m bench.prep recheck
  [--parts …]` runs it again on the existing keys **without rebuilding them**: every resolution,
  override and sign-off is kept; only new flags are added, open. Then resolve them:
  - by policy (`accept`, when the user says so), or one by one. `accept` resolves *everything*
    drawing-wins, so for flags the drawing does not pin down, write
    `bench.prep.drawing_only_resolution(detail, why, by, date)` on the flag instead (`drawing-only:`
    = listed with the score, never scored). Never run either on a parked part (`1807408E`,
    `1801901E`): it would sign it.
  - Back up every `key.json` and `prep_log.jsonl` first, and log each change
    (`bench.prep.log_line(…, "drawing-wins", part, …)`).
- **Adding a drawing-wins override** (when the user decides the drawing beats MTI's model). Edit the key
  through code, never by hand-editing geometry:
  ```python
  from bench.features import Key
  p = r"<MTI_BENCH_DATA>\A050481E\key.json"
  k = Key.load(p)
  k.overrides.append({"feature": "K004", "attr": "depth", "value": 0.098,
                      "source": "drawing", "note": "drawing: inner step 0.098 (model 0.220); user decision <date>"})
  k.save(p)
  ```
  - **Override forms:**
    - value `{"feature","attr","value"}`; silent `{"feature","attr","silent":true}`;
    - expected count `{"type","expected_count"}`;
    - **envelope** (the drawing's overall size differs from the model's)
      `{"envelope_axis": 0|1|2|"thickness"|"width"|"length", "value": v, "model_value": e}`. Check
      the axis in `key.envelope`; `model_value` guards against a rebuilt key (a mismatch errors).
    - **edge feature** (the drawing calls for chamfers/fillets the model lacks)
      `{"edge_feature": "chamfer"|"fillet", "size": leg or radius, "count": n, "tol": t,
      "edges": [...]}`. On a turned part, name the edges so the chamfers are placed and the turned
      sections shortened: `"outer"` (OD ends on the end faces), `"bore"` (bore ends on the faces),
      each optionally `@start` / `@end` (the face at the frame origin, i.e. where coordinates are 0,
      or the far one); `count` must equal what the edges give. Without `edges` they are matched by
      size only (position not scored). Look at the drawing to count: "TYP", "BOTH SIDES" and leaders
      to several edges are why the policy cannot do it alone.
  - **`attr`** is a key field: `d`, `depth`, `cbore_d`, `cbore_depth`, `csink_d`, `thread`, `center`,
    or `size` with a list.
  - **Afterwards:** keep the sign-off, write the note as `"drawing-wins correction <date>,
    user-approved: <what the drawing says> (MTI model <value>)"`, log it in `prep_log.jsonl`, and
    re-run the identity tests: `python -m pytest tests/test_bench_score_planted.py -q -p no:cacheprovider`.

## A8. Before you report a score: sanity checks

1. **Any part `not scored`?** Say so and why.
2. **Key kind:**
   - `model-only` scores weren't drawing-checked, so report them separately (the summary already splits
     the means);
   - `human` and `auto` keys were checked against the drawing.
3. **A surprisingly low part:** read its blame. Then:
   - **If points are blamed on `ground_truth`**, the drawing and MTI's model disagree. That's reported,
     not a pipeline failure.
   - **If a lot is missing + extra on the same feature type**, the feature may have been built slightly
     wrong (beyond the match gate), or the **key may be wrong**. Open the drawing (`drawing.pdf`) and
     check.
   - **Precedents:**
     - **A050131M** scored 47: the drawing says `.030 X 45°` chamfers, MTI's obsolete model had 30°,
       and the pipeline was right. Fixed with an override; the part now scores 100.
     - **Golden plans as keys:** they skipped chamfers marked unresolved, so correct parts lost points.
       Never key from golden plans without checking the drawing.
     - **2026-11-30, official run:** most "planner" losses on A050311E, A050081M, A050031E/M,
       A050071E, A050471E/481E were the pipeline following the drawing (a .375 ring the model has
       0.5 thick, a 2.500 plate the model has 2.25 wide, `.12 X 45° BOTH SIDES` chamfers the model
       lacks; a chamfered OD also reads shorter, so the turned section lost position and depth).
       The cross-check now flags both kinds (`overall_size_mismatch`, `missing_edge_feature`) and
       the envelope / edge overrides correct the keys.
4. **A surprisingly perfect part:** the scorer is placement-aware, so 100 is real. The practices score
   is separate; report both.

## A9. Reading the output

The console prints one line per part (geometry, exact, practices, top blame stage, key kind) and the means.

### `scores.json`

```text
{
  "parts": [ {
    "part", "score" (0-100 or null), "exact" (bool), "error" (null or text), "status" (null or not-scored reason),
    "key_kind" ("human" | "auto" | "model-only"), "reference_score" (the CadQuery reference's score),
    "generated", "extraction_found",
    "multi_body", "stale", "warnings",   # only present when relevant (several solids / old generated.step / review-list key)
    "rows": [ {                       # one per key feature (BASE = base body; EXPECT-<type>-n = drawing-only instances)
        "feature_id", "type", "tier_weight", "weight", "status" ("matched" | "missing"),
        "matched_id", "errors": {attr: [abs error, error / tolerance]},
        "attr_credits": {position|size|depth|type: 0..1}, "credit", "points_lost", "blame", "reason" } ],
    "extras": [ {"feature_id", "type", "weight", "points_lost", "blame"} ],
    "blame": { feature_id or "extra:<id>": {"stage", "reason", "points"} },
    "unresolved": [ {"id", "kind", "question"} ],      # features the planner asked about instead of building
    "drawing_only": [ ... ],
    "practices": { "score", "checked", "note", "rows": [ {"id" C1..C7, "name", "credit", "applicable", "source", "stage", "reason"} ] },
    "pose_rotation", "pose_translation" } ],
  "summary": {
    "n_scored", "mean", "median", "exact_rate", "practices_mean", "errors",
    "n_drawing_checked", "mean_drawing_checked", "n_model_only", "mean_model_only", "n_not_scored",
    "rollup": { "by_stage": {stage: points}, "by_type": {type: points}, "by_tier": {tier: points} } },
  "skipped_unsigned": [...], "no_key": [...]
}
```

`report.html` shows the same: a summary table, rollups, a per-feature table for every part, extras,
open questions and practices checks.

### Explaining a result to the user

- Lead with the **geometry score and exact**, then the **practices score** separately.
- Explain the biggest `points_lost` rows in plain words ("the outer diameter is 0.03 in too large: 6×
  its tolerance; blamed on the planner because the plan already had it wrong").
- Use `rollup.by_stage` for "where the pipeline loses points" and `by_type` for "which features".
- Mention any `unresolved` questions: the planner refused to guess there.

## A10. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Exit 3, "SolidWorks is not reachable over COM" | COM dropped after idle | Restart SolidWorks (§A4), rerun |
| Every part `not scored (no key)` | `MTI_BENCH_DATA` not set, or wrong `--keys-dir` | Check `.env` at the repo root; `python -m bench.prep status` |
| `UnicodeEncodeError` printing | `PYTHONUTF8` not set | `$env:PYTHONUTF8=1` |
| A part shows `stale: true` | `--no-sw` used a `generated.step` older than the SLDPRT | Rerun with SolidWorks up |
| A part `error`s: unreadable STEP | Export failed or the file is corrupt | Delete its `generated.step`, rerun with SolidWorks |
| `ModuleNotFoundError: rapidocr_onnxruntime` (pipeline, not scorer) | OCR has no Python 3.14 build | Already handled: OCR is optional since 2026-11-19; update the code |
| Score changes between identical runs | Shouldn't happen: alignment and matching are deterministic | Report it as a bug with both `scores.json` files |

---

# Part B — How every number is computed

## B1. The short version

- A generated SolidWorks part is compared **feature by feature** with an **answer key** for its
  drawing.
- **The drawing is the authority.** Where MTI's model and the drawing disagree, the key is corrected
  to the drawing (overrides), and the difference is reported rather than charged.
- Each matched feature earns a **credit** between 0 and 1 from four attributes: position, size, depth
  and type. Each attribute is graded against the **drawing's own tolerance**: full credit within
  tolerance, 0.5 just past it, then a slow fade.
- Features are **weighted by importance** (body ≫ through holes > bores/steps > small holes > chamfers,
  and bigger features of a kind weigh more). Missing features earn 0; extras cost half their weight.
- **Geometry score** = weighted credit, 0–100. **Exact** = every feature in tolerance and nothing extra.
- **Every lost point is blamed** on the first stage that got it wrong.
- A separate **practices score** grades modeling habits from the feature tree; it is never blended in.

## B2. Inputs per part

| Input | Used for |
|---|---|
| `*_ir.SLDPRT` → `generated.step` | **The part being graded** |
| `reference.step` (CadQuery reference of the same plan) | Blame: tells planner errors from SolidWorks errors |
| `plan.json` | Blame (which plan feature a key feature came from), practices C6 |
| `<part>_extraction.json` | Blame (was a drawing value read at all?) |
| `ir_report.json` | Blame (skipped/unresolved features), practices C1/C2 |
| `feature_tree.json` | Practices C3–C7 |
| `key.json` | The truth |

## B3. Reading features from shape (`bench/keygen.py`)

The same reader turns both the key's model and the generated part into feature lists. It uses **only the
final solid** (faces, edges, surfaces), never the feature tree, so it works on models without history
and on any CAD system's STEP.

| Type | Recognized from |
|---|---|
| `base_body` | Synthetic: the overall envelope. Always present |
| `thru_hole`, `blind_hole` | Cylinders into the material; blind if there is a floor |
| `tapped_hole` | A hole whose key carries a thread (from the drawing). See B13 |
| `counterbore` | Two coaxial cylinders, the larger stepped over the smaller |
| `countersink` | A cone at a hole mouth |
| `bore` | A large internal cylinder |
| `turned_diameter` | An external cylinder section on a turned part |
| `boss` | A raised cylinder |
| `slot` | Two half-round ends joined by straight walls |
| `pocket_step` | A flat face inside the envelope, including large oblique faces |
| `flat` | A flat on a turned part, parallel to its axis |
| `chamfer` | A cone on a round edge, or a narrow oblique flat band along an edge (any angle) |
| `fillet` | A torus / rounded edge band |
| `hole_pattern` | Repeated identical holes (circle/line/grid). Used for blame only |

**What each feature records** (part frame, drawing units):
- `center`: for holes, the start point at the open end;
- `axis`;
- `d`: diameter;
- `depth`;
- `thru`;
- `cbore_d`, `cbore_depth`, `csink_d`: for counterbores and countersinks;
- `size`: extents, chamfer legs;
- `normal` and `offset`: for flat features.

**Multi-body parts:** every solid is read into one list over the combined envelope.

**Planar chamfers:** an oblique flat band no wider than 0.125 in (3.175 mm) and no wider than ¼ of its
length is a `chamfer`. Its `center` is the sharp edge it replaced and its `size` is its two legs, so a
30° and a 45° chamfer on the same edge are the same feature with different sizes.

## B4. Drawing overrides (`bench/overrides.py`)

| Override | Effect | Example |
|---|---|---|
| **Value** | Replaces a key value with the drawing's | A050481E inner step 0.220 → 0.098 |
| **Silent** | The drawing doesn't state that attribute, so it isn't scored | An undimensioned counterbore depth |
| **Expected count** | The drawing calls for more instances than the model; extras are added as required `EXPECT-…` features | A050411E: 12 countersinks vs 8 |
| **Envelope** | The body takes the drawing's overall size along one axis, and the features that depend on it follow | A050311E thickness 0.5 → .375; A050081M width 2.25 → 2.500 |
| **Edge feature, placed** | Chamfers on named turned-part edges are added to the key (`EDGE<n>`), and the sections they cut are shortened | A050311E `.03 X 45 TYP.` on the OD and bore edges |
| **Edge feature, by count** | n chamfers/fillets of the callout's size are required (`EDGE-<type>-<size>-<i>`); a generated one of that size fills each, position not scored | A050081M / A050081E_OLD: one `.06 X 45°` plate edge |
| **Drawing-only** | A drawing value tied to no feature; listed, not scored | A note dimension; a TYP radius nobody can count; A050061E `.060 R.` (a torus) |

Overrides come from explicit `key.overrides` entries and from flag resolutions. The resolution prefix
decides (`bench/overrides.py from_resolutions`):

| Flag | `drawing-silent:` | `drawing-wins:` | `drawing-only:` |
|---|---|---|---|
| `unexplained_key_value`, `unexplained_position` | that attribute not scored | — | listed |
| `count_mismatch` | — | expected count | listed |
| `overall_size_mismatch` | — | envelope override when the flag names **one** drawing value; else listed | listed |
| `missing_edge_feature` | — | edge feature by count when the callout states a count (none = 1); TYP / BOTH SIDES, or a fillet on a turned part (below): listed | listed |
| `unexplained_drawing_value` | — | listed | listed |

An explicit override beats a derived one with the same target. A drawing value that an override ties
to the key (a value, envelope or edge size) is no longer listed as drawing-only, and a derived edge
feature whose size a person already gave a key feature (A050131M's 30° → 45° chamfers) is dropped.
Overrides are applied to a copy at scoring time, in the order values → envelope → edges; the key file
is never changed by scoring.

**Envelope override, what follows the body** (`set_envelope`): the frame origin (near face) stays.
A feature on the far face moves with it; one centred on the old extent stays centred; one spanning
the old extent (a thru hole or bore depth, a full-length turned section, a planar face's extent)
spans the new one; a plane at the far face moves. Everything else keeps its coordinate from the near
face. That is what "the body is thicker/wider than MTI's model" means; anything subtler needs value
overrides.

**Placed edge features** (`edge_features`): keygen reads a chamfered turned part as a chamfer cone
(`center` = its low end on the axis, `d` = its wide diameter, `depth` = the axial leg) plus a turned
section shortened by a leg at each chamfered end (and starting a leg later at a chamfered near end);
a bore keeps its mouth on the face and loses a leg per chamfered end. The override builds exactly
that, so a part built to the drawing scores 100 against a chamfer-less model key
(`tests/test_bench_drawing_wins.py`, CadQuery parts).

## B5. Alignment (`bench/align.py`)

1. **Rotation:** all **24 proper rotations** of a box are tried. A mirror image is not a rotation, so a
   mirrored part never aligns perfectly, which is correct.
2. **Translation:** each matched pair proposes a shift. The shift that brings the most pairs within
   tolerance wins (ties go to the smaller shift). **A shift may not exceed the difference in overall
   size between the two parts**, so if the envelopes match, the parts line up box to box. A hole set
   that is uniformly misplaced still loses points.
3. **Pose:** the rotation and shift with the highest score win. On symmetric parts, ties give the same
   score.

## B6. Matching (`bench/match.py`)

One-to-one optimal assignment (Hungarian algorithm), within families:

| Family | Types |
|---|---|
| hole | thru_hole, blind_hole, tapped_hole, counterbore, countersink |
| round | bore, turned_diameter, boss |
| slot | slot |
| planar | flat, pocket_step |
| edge | chamfer, fillet |

**Pair cost:**

```
cost = position error / position tol + size error / size tol + (2.0 if the types differ)
```

**Position error:**
- **Holes:**
  - both through: the distance across the axis;
  - otherwise: the full 3D distance between start points, so a blind hole from the wrong face is wrong;
  - non-parallel axes never pair.
- **Chamfers and fillets:** across the edge only.
- **Flats:** the offset difference (normals must be parallel).

**Gate:** a pair is allowed only if the position error is under
`min(20 × position tol, 10% of the part's largest dimension)`.

**Unmatched:**
- **missing:** a key feature with no partner, credit 0;
- **extra:** a generated feature with no partner, penalised (B9).

A feature built too far off becomes missing + extra, the most expensive outcome.

## B7. Credit (`bench/credit.py`)

**Tolerance per attribute**, recorded in the key by `bench.prep link`:
1. the printed tolerance;
2. else the title-block general tolerance for the decimal places printed;
3. else the fallback ±0.005 in / ±0.1 mm.

If several drawing values support one attribute, the tightest tolerance is used.

**Curve**, with e = |error| / tolerance:

```
credit = 1                             if e ≤ 1
credit = 0.5 × exp(−(e − 1) / 4.48)    if e > 1
```

| e | ≤1 | just >1 | 1.5 | 2 | 5 | 10 | 20 |
|---|---|---|---|---|---|---|---|
| credit | 1.00 | 0.50 | 0.45 | 0.40 | 0.20 | 0.07 | 0.01 |

**Attributes:**

| Attribute | Share | Measures |
|---|---|---|
| position | 55% | Where the feature is (B6 rules) |
| size | 25% | Diameter, cbore/csink diameter, slot width, chamfer legs, extents (the worst counts) |
| depth | 10% | How far into the material: blind depth, cbore depth, turned-section length. Through vs through: **full credit**. Through vs blind: **0** |
| type | 10% | 1 if right, else 0. A key tapped hole matched by a plain hole of the tap-drill size counts as right |

**Feature credit** = Σ share × attribute credit over the attributes that **apply**. Shares of attributes
that don't apply (a chamfer has no depth; the base body has only size) or that are "silent" are dropped,
and the rest are rescaled to sum to 1.

**Base body:** size only. Each of its 3 dimensions is graded on the curve, and its credit is the **mean**.

## B8. Weights (`bench/weights.py`)

```
weight = tier × clamp( sqrt(feature size / part size), 0.5, 1 )      (base body: always 10)
```

| Tier | Types |
|---|---|
| 10 | base body |
| 5 | thru hole |
| 3 | bore, turned diameter, slot, pocket/step, flat, boss |
| 2 | tapped hole, counterbore, countersink, blind hole |
| 1 | chamfer, fillet |
| 0 | hole pattern (scored via its members) |

- **Feature size:**
  - holes: the diameter (the largest of d, cbore_d and csink_d; length is ignored);
  - other features: their largest dimension, including length.
- **Part size:** the envelope's largest dimension.
- **Example:** a 0.344 in hole on a 6 in part → 5 × 0.5 = 2.5; a 3 in bore → 3 × 0.71 = 2.1.

## B9. Part score (`bench/scoring.py`)

```
W     = Σ weight of all key features (incl. base body and EXPECT instances)
score = clamp( 100 × (Σ weight × credit − 0.5 × Σ extra weight) / W , 0, 100 )
points lost by a feature = 100 × weight × (1 − credit) / W      (rows + extras sum to 100 − score)
exact = every credit is 1 and there are no extras
```

## B10. Stage blame (`bench/blame.py`)

The CadQuery reference (same plan, before SolidWorks) is scored the same way. Each key feature that lost
points is assigned the **first** match, in this order:

| # | Stage | Condition |
|---|---|---|
| 1 | `ground_truth` | An override touches an attribute that lost credit (model ≠ drawing; not charged to the pipeline) |
| 2 | `solidworks` | The reference has this feature right, so the SolidWorks build differs |
| 3 | `unsupported` | Type in `unsupported_types` (currently empty) |
| 4 | `extraction` | A drawing value linked to a losing attribute isn't in the extraction **as a compatible dimension** (below) |
| 5 | `unresolved` | Missing, and a matching plan feature was skipped as "unresolved: <question>" |
| 5 | `cadquery` | Missing, and a matching plan feature failed to build in the reference |
| 6 | `planner` | Otherwise: the plan itself has the error |

**Compatible extraction (since 2026-11-30, `blame.compatible`):** a linked drawing value counts as
extracted only when the extraction read it as the right kind of number:
- a **size** (diameters: hole, bore, turned, cbore/csink, fillet as 2r) needs a `diameter` or `thread`
  dimension, a `radial` one doubled, or a hole callout's diameter fields;
- a **depth** needs a `linear` / `depth` dimension or a callout depth;
- a **position** may be any length, diameter (bolt circle) or radius;
- `angular` dimensions state no length; an untyped dimension counts as any kind (older extractions);
- a dimension the extraction attached (`feature_ref`) to a chamfer/fillet feature explains only a key
  chamfer/fillet. Views are not compared: a key has none.

**Extras:**
- `planner`, if the reference also has an extra of that type;
- otherwise `solidworks`.

**Rollups:** points lost by stage, type and tier, per part and per run. Unresolved questions are listed
per part even when they cost nothing.

## B11. Practices score (`bench/practices.py`)

Separate from geometry, never blended. Read from the feature tree (`bench/sw_tree.py`), the build report
and the plan:

| Check | Practice | Credit | Source | Blame |
|---|---|---|---|---|
| C1 | Origin centered | 1/0 | build report (self-reported) | solidworks |
| C2 | Base on Top plane, Mid Plane extrude | 1/0 | build report (self-reported) | solidworks |
| C3 | Sketches fully defined | fraction | feature tree | solidworks |
| C4 | Fillets and chamfers after every cut, extrude and hole | 1/0 | feature tree | planner |
| C5 | Hole Wizard from 2D sketches | 1/0 | feature tree | solidworks |
| C6 | One Hole Wizard feature per size per face | 1 − dup/feat | plan + build report | planner |
| C7 | No avoided features (sweep, loft, shell, draft, rib, surfaces, real threads…) | 1/0 | feature tree | planner if planned, else solidworks |

- Checks that don't apply are dropped.
- Score = 100 × Σ weight × credit / Σ weight, with weights of 1.
- SolidWorks type names come from the local SolidWorks API help (`GetTypeName2` table).
- MTI practices the pipeline breaks **by design** are excluded:
  `../docs/mti-practices-big-problems.md`.

## B12. Answer keys

**How a key is made:**
1. Read MTI's model (keygen).
2. Crosscheck every quantity against the drawing (`bench/crosscheck.py`, `bench/dxfread.py`).
   Disagreements become flags. Besides hole sizes, positions, counts and unexplained values, two
   checks added 2026-11-30:
   - **overall size:** every envelope extent must be a drawing value (on a turned part, the OD
     instead of the extents across its axis). Else `overall_size_mismatch`, naming the drawing value
     that should replace it when exactly one fits (not another extent, within ½–2× the extent, big
     enough to hold the holes located across that axis);
   - **edge breaks:** every chamfer callout (`.06 X 45°`, `.03 X 45 TYP.`, `2X …`) and plain radius
     callout (`.060 R.`; not `MAX`/`MIN`/`REF`/`APPX`) needs a key chamfer/fillet of that size (a 45°
     planar chamfer: both legs; a radius may also be a slot end or other round). Else
     `missing_edge_feature` with the size, tolerance and count (`2X`/`(2)`/`n PLCS` → n; `TYP`,
     `BOTH SIDES`, `ALL AROUND` → unknown; nothing → 1). A key chamfer/fillet whose size no drawing
     value states is an `unexplained_key_value`.
3. Link drawing values and tolerances.
4. Resolve the flags (a person, or the drawing-wins policy, which records overrides).
5. Sign.

**Key kinds:**
- `human`: a person signed it;
- `auto`: a CAD drawing agreed on every value;
- `model-only`: a scanned drawing that couldn't be crosschecked. Scored, labelled and averaged
  separately; it can be promoted.

## B13. Known limits

- **Threads:** STEP has no threads, so tapped holes are graded on drill size and position.
- **Model-only keys** aren't drawing-checked.
- **Orientation-dependent reading:** keygen reads A050071E and A050061E differently when they are
  turned upside down (tie-breaking). This is known, tested as an expected failure, and not yet fixed.
- **Small parts:** with few features, one error is a large share of the score.
- **C1 and C2 are self-reported** by the build.
- **Axis-aligned parts only:** alignment tries the 24 box rotations, not arbitrary angles.
- **Fillets on circular edges are invisible:** keygen reads cylinders and cones, not tori, so a
  radius on a turned part (a groove corner, a hub-to-flange blend) is never a feature on either side.
  Such `missing_edge_feature` fillets are listed, not scored. A torus between two bore steps can also
  split them into two chains that keygen locates differently from MTI's unfilleted model (A050481E's
  1.562 bore, 2026-11-30).
- **Edge features by count** are not placed: a generated chamfer of the right size anywhere fills
  them. Only chamfers on turned-part edges can be placed (`edges`); planar edges and fillets go by
  count. If the key already has a chamfer that the matcher pairs with the generated one, a by-count
  row can stay unfilled; use a value override on that key chamfer instead (A050221E).
- **The edge check can't see leaders:** a callout whose size some key chamfer already has
  (A050031M `.06 X 45° BOTH SIDES` on bore *and* OD, model chamfers only the bore) raises no flag,
  and a qualifier on a separate, non-stacked text line ("BOTH SIDES" under A050031E's `.12 x 45°`)
  is not read, so the count comes out 1. Look at the drawing.

## B14. Worked examples

A plate: base body (weight 10) + four 0.344 in through holes on a 6 in part (2.5 each). W = 20.
Position tolerance ±0.005 in.

| Case | Credit on that feature | Points lost | Score |
|---|---|---|---|
| Nothing wrong | all 1 | 0 | 100, exact |
| Hole 0.0025 in off (0.5×) | 1 | 0 | 100, exact |
| Hole 0.010 in off (2×) | position 0.40 → 0.55×0.40 + 0.25 + 0.10 + 0.10 = **0.67** | 100×2.5×0.33/20 = **4.1** | 95.9 |
| Through hole built blind | depth 0 → **0.90** | 100×2.5×0.10/20 = **1.25** | 98.75 |
| Hole missing | 0 | **12.5** | 87.5 |
| Extra hole | — | 0.5×2.5/20×100 = **6.25** | 93.75 |
| Counterbore built as plain hole (cbore weight 1.0, W = 18.5) | type 0 → **0.90** | 100×1.0×0.10/18.5 = **0.5** | 99.5 |

## B15. How we know it's right

| Test | Shows |
|---|---|
| Identity | All 19 benchmark parts score exactly 100 against their own model, including when rotated and moved |
| Planted errors | Moved/filled/extra holes, counterbore→plain, chamfer angle, mirror: each costs exactly what B7–B9 predict |
| Properties | A larger error never raises the score; feature order doesn't matter; 0 ≤ score ≤ 100 |
| Blame fixtures | Every stage is produced by a constructed case |
| Calibration | Settings tuned with the project lead on real parts (`python -m bench.calibrate`) |
| Real runs | It caught answer-key errors and separated planner from SolidWorks errors on the official run |

## B16. Glossary

| Term | Meaning |
|---|---|
| Answer key | The features a part should have, from MTI's model, checked and corrected against the drawing |
| Drawing wins | Policy: where model and drawing disagree, the drawing is the truth |
| e | Error divided by the drawing's tolerance |
| Credit | 0…1 grade for a feature or attribute |
| Weight | Importance of a feature (tier × size factor) |
| Missing / extra | A key feature with no match / a built feature with no match |
| Exact | All features in tolerance, nothing extra |
| CadQuery reference | The plan built before SolidWorks; separates planner errors from SolidWorks errors |
| Unresolved | A feature the planner asked about instead of guessing |
| Model-only key | A key whose drawing couldn't be crosschecked automatically |
| Dev / held-out | The benchmark split in `bench/manifest.yaml`: test on dev; held-out only in official runs |
