# Solid Flow: Accomplishments and Capabilities

**As of 2026-12-08 · branch `ImprovementsV10` · for MTI, iNDustry Labs and AILOT stakeholders**

Solid Flow turns engineering drawings into SolidWorks parts, SolidWorks parts back into drawings, and structural frame plans into weldments. A single web UI drives all three, and each result is checked and scored. This document lists what a user can do in the UI, what each section is for, and why the approach suits industry. Every claim is tied to a source in this repo. Limits are listed in section 9, and they matter.

---

## 1. The one-paragraph version

An engineer drops in a drawing (PDF, image, DWG or DXF) and gets a native, editable SolidWorks part (`.SLDPRT`), an STL for the 3D viewer, VBA macros and a verification report. Going the other way, they drop in a SolidWorks part and get a native drawing (`.SLDDRW` plus PDF), reconciled against MTI's original reference drawing where one exists. For frames, they get a multibody weldment with a cut list. Every output carries a 0-100 score and a plain-language list of what did not match. Missing evidence is shown as "unavailable" or "incomplete", never as a fake pass or a fake zero.

---

## 2. What the user can do in the UI

The sidebar holds the whole product: **Home, Workspace, Projects, Pipeline Results, Weldments, Weldment Pipeline Results, 3D to 2D, Scoring, Recent Files, Help, Settings.**

| Area | What the user does there |
|---|---|
| **Home** | Drop a drawing and press *Create 3D Model*; upload parts or a whole folder; run a labelled demo. Nothing paid starts without the explicit *Run Pipeline* press. |
| **Workspace** (2D to 3D) | Review and prepare the drawing, run the pipeline, watch it, and inspect the result (section 3). |
| **Projects** | The saved-parts library: real first-page previews, newest activity first, local date and time on every card; open, re-run, upload a parts folder. Only real persisted data appears. |
| **Pipeline Results** | The evidence behind a run, split into ten-plus sections (section 5). |
| **3D to 2D** | Turn SolidWorks parts into native drawings (section 4). |
| **Weldments** and **Weldment Pipeline Results** | Build and inspect structural frames (section 6). |
| **Scoring** | See how closely the real SolidWorks part matches what the drawing asked for (section 7). |
| **Recent Files, Help, Settings** | Reopen recent work; workflow help; server status and the scoped "clear all models" action. |

---

## 3. The Workspace: 2D drawing to 3D part

**Layout.** A thin header shows the part name, the engine name, deliverables and API status. All three come from the backend, never hard-coded. Below it is a five-stage tracker (**Extraction, Resolution, Build Plan, Generation, Verification**). The main area is a split canvas, **2D Drawing | 3D Model (STL)**, with a draggable, keyboard-accessible splitter. A Setup rail sits on the right and a Pipeline Results drawer along the bottom.

**What the user can do**
- **Import.** PDF (up to 12 pages), JPG, PNG, WEBP, BMP, TIF, DWG, DXF, eDrawings. DWG/DXF are converted on the server, with a sheet picker for multi-sheet files.
- **Crop and assign views.** The cropper lets the user draw a rectangle per view, rotate it, and assign a type (Front, Back, Left, Right, Top, Bottom, Full Overview, Marked View). Duplicate or unassigned views are caught before saving.
- **Mark regions and datums.** The user draws regions, sets an origin and datums A/B/C, and assigns roles. Marks autosave and travel with the part.
- **State must-meet specifications.** The user can type requirements the build must satisfy. They are treated as authoritative and checked afterwards.
- **Choose a material.** The MTI library (139 materials, 11 classes) can be browsed; a folder of `materials.json`, `.csv` or `.sldmat` files can be loaded; and a manual override requires a reason and is always labelled as an override.
- **See an estimate before paying.** Time and cost estimates come from finished runs. With no history, the UI says "insufficient history", never `$0.00`.
- **Run, watch, cancel.** The gold *Run Pipeline* button is the only paid action. Percent complete comes from real backend work units and never moves backwards. The Cancel button works as long as the backend supports it. *Run All Parts* runs a batch one part at a time (SolidWorks is serialized), keeps going after a failure, and *Retry failed* re-runs only the failures.
- **Correct and re-run.** The user types a correction, re-runs, and the earlier result stays on screen labelled "Previous run".
- **Record the run.** *Record Pipeline Run* captures the SolidWorks window through OBS Studio at full window size and 30 fps without moving the window. It covers both 2D to 3D and 3D to 2D runs. Verified on 5 parts, 55-113 s each.
- **Export.** SLDPRT, STL, macros and a ZIP, downloaded only when the file really exists.

**Pre-validation.** While SolidWorks builds, a CadQuery reference model is shown, labelled *Pre-validated (CadQuery)*. The final STL is exported from the saved SolidWorks part and replaces it.

---

## 4. 3D to 2D: from a part to a native drawing

Reverse mode takes `.SLDPRT` files (one, many, or a folder) and produces native drawings. The SolidWorks part is the geometry authority, and the source part is opened silently and never saved (hash checked before and after).

**Setup rail:** drawing template (generated Solid Flow ANSI B/C and A3 templates), part selection, **reference drawing** (Standard or Match reference), advanced settings, runtime and cost, Run, Export.

**Match reference.** The reference can be found automatically (hash or filename), uploaded, or picked from a saved source. Ambiguous candidates need an explicit confirm. A part with no reference is blocked unless the user chooses Standard for that row.

**Ten tracked stages:** Preflight, STL export, Reference, Extraction, View planning, Native drawing, Dimension layout, Compare and correct, Verification, Publish.

**Files produced** (per part)
| File | What it is |
|---|---|
| `drawing.slddrw` | Native SolidWorks drawing, reopened and checked after saving |
| `drawing.pdf` | Vector PDF, checked for clipped text and overlaps |
| `model.stl` | Mesh exported from the saved part |
| `verification.json`, `qa.json`, `layout_report.json` | Comparison against the reference, the QA gate, the dimension layout |
| `reopen_check.json`, `pdf_check.json` | Proof the drawing opens and the PDF is clean |
| ZIP | Everything above, in one download |

**Reviewing.** The viewer offers a *3D Model | Source PDF* toggle plus side-by-side, overlay and difference modes against the reference. Each dimension is "covered" only after its value is read back and matches the model geometry.

**Export gating.** Every drawing is labelled **PRELIMINARY / FOR REVIEW**. An unapproved draft needs an explicit acknowledgement to download, and review actions are audited (who, when, note). A drawing is never labelled approved by the tool. Tolerances, finish, threads and datum intent are never invented; they become *review required* items. The 3D to 2D fidelity score requires 95 or more, no P0 findings and a passed replication gate before a drawing may be called VERIFIED.

**Live demo (2026-12-02):** `115C_ir.SLDPRT` ran in 5 min 34 s for $0.25. Reference auto-matched at 95% by file hash. The reopened drawing had 3 views, 15 dimensions and 1 sheet, and the PDF was clean. 15 of 20 reference characteristics matched, and the drawing ended at **Review required**. The reference prints .50 where the model is 0.4375, and the tool showed the mismatch instead of overriding it.

---

## 5. Pipeline Results: the evidence behind a run

Pipeline Results is a full page and also a condensed drawer in the Workspace. Both read from one state source. Every section has designed empty, loading and error states, a health colour and a word (colour is never the only cue).

| Group | Sections |
|---|---|
| **Overview** | Did it build, does it match, what needs attention |
| **Extraction** | Extraction JSON (tree/raw, search, copy, download, numbers untouched), Resolved Extraction, Overview Analysis |
| **Build and Verification** | Build Plan (each operation with the status SolidWorks reported, its resolved numbers and drawing callouts), Verification, **Engineering Flags**, Model Check |
| **Material** | What the drawing says (quote, page, region) kept apart from the catalog match, SolidWorks read-back and mass |
| **Automation and Files** | VBA Macros (copy/download per file), Files (downloads only when present) |
| **Diagnostics** | Token/Cost (measured vs estimated), Console (filter, search, copy), Run Log / Events |
| **Also** | Must-Meet Specs, Corrections, Scoring Rubric |

**Engineering Flags and Engineering Markup.** Findings are ranked by severity (Critical, High, Medium, Low). An automatic locator finds each one on the drawing by text layer or OCR, and says "not located" when it cannot. The result is a marked-up drawing plus a findings report. The user can download it as `<part>_engineering_markup.pdf`, stamped with part, run, drawing hash and times and marked **PRELIMINARY / FOR REVIEW**. The stored PDF is never modified. The control is disabled with the reason when there are no flags or the drawing is stale. Verified with API and real-browser download tests and on a real part (25207, 6 flags).

---

## 6. Weldments: structural frames

**What it is for.** Welded frames are assemblies of cut tube. Solid Flow has a separate run type for them, with its own storage, its own routes (`/api/weldments/*`) and its own pages. A weldment run never reads or writes a part run's folder.

**Pipeline.** Drawing (or a hand-authored plan) → Weldment IR (members, instances, joints, weld symbols, unknowns, provenance) → structural members → native multibody SLDPRT → **closed and reopened from disk** → interrogated → STL exported from the reopened file → cut list and score.

**Weldments page (workspace).** Drawing on the left, model on the right. The model badge says **Preview: not final** for member previews, **Final STL (verified)** only for a mesh whose hash matches the saved native file, and **No model** otherwise. A mock run carries a visible warning and is never presented as real CAD. When a run is missing information (profile, endpoints, units), it pauses as **needs input**. The form lists each missing field with the question and the drawing evidence, and nothing is defaulted.

**Weldment Pipeline Results (10 tabs).** Members, joints, cut list, checks, logs, corrections, revision comparison, exports and more.
- **Corrections** are structured patches (path, old value, new value, unit, rationale, evidence) that create the next revision. Old revisions are never overwritten, and a stale edit returns a conflict with a *Load latest* action. Any two revisions can be compared.
- **Cut list** is grouped by length and profile, from the real saved part.
- **Exports** are real downloads from registered artifacts only.

**Weldment scoring.** Evidence checks (member count, lengths, native reopen, body count, STL identity, cut-list quantities, overall box) decide the state: completed, completed with warnings, or failed. An unknown is never a pass, and a critical unknown makes the score provisional. A correction cannot turn a failing check into a pass.

**Evidence.** A 27 x 21 in frame (5 members, 3x3x0.25 square tube) and a 36 x 24 in frame (6 members, 4x2x0.25 rectangular tube) were built natively with volumes matching independent calculation (256.3 in³ and 352.1 in³). A correction moved a cross bar 2 in and triggered a full native rebuild to a new revision, with revision 1 untouched. The live UI run (2026-12-02): 8 stages, 1:12, score **95/100**, API cost **$0.00**.

---

## 7. Scoring: how good is the model, in a number

**Extraction-to-Model Fidelity (EMF), 0-100.** It measures the **real SolidWorks part** (the STL exported from the SLDPRT) against what the drawing's extraction asked for. It needs no answer key, makes no API calls and costs nothing.

| Category | Points | Question |
|---|---|---|
| Build integrity | 15 | Did SolidWorks build every planned feature, and is the mesh from this build? |
| Overall size | 20 | Does the bounding box match the drawn overall dimensions? |
| Feature coverage | 20 | Is every requested feature in the model? |
| Hole and bore accuracy | 20 | Right diameters, depths and types? |
| Placement and patterns | 15 | Right spacing and concentricity? |
| Extraction reliability | 10 | How much rests on unclear, assumed or defaulted input? |

**Colour bands:** Green 90+ (Matches the drawing), Amber 75+ (Review recommended), Orange 60+ (Significant deviations), Red below 60 (Does not match). A critical issue caps the score at 49.9. Each issue has a severity, a stable code, evidence and the points it cost.

**Honesty rules.** No STL means *Incomplete*, never 0. A failed build is its own state. Scoring tolerances come from the drawing itself. Scores are stored append-only, so a rubric change never rewrites history. The rubric caught real problems: several output folders held an STL that belonged to a different part (reported as critical `STL_NOT_THIS_BUILD`).

**Two scores, never blended.** EMF is available for every built part. The optional answer-key benchmark (`bench.score`) exists for parts with signed keys and is shown separately.

**Measured result:** the 2026-12-02 demo part A001151E scored **93.2 (Excellent)**. The rubric also flagged 4 high-severity hole-depth deviations (for example H002 1.014 in vs 1.12 in).

---

## 8. Why this matters for industry

These benefits follow from how the system is built, not from marketing claims.

1. **It attacks the hard problem.** Reading dimensions is easy. Placing every feature on the right face from the right datum is hard, and the pipeline is built around it (drawing-frame plans, MTI-frame models, volume-verified features).
2. **It fits how engineers already work.** The output is a native, parametric SolidWorks part following MTI's own modeling standards (base body centered on the origin, Top plane, Mid Plane base, Up To Next through cuts, Hole Wizard for bolt holes, cosmetic threads). Nothing needs converting or re-drawing.
3. **It works in both directions.** 2D to 3D, 3D to 2D and weldments share one UI, one scoring philosophy and one set of honesty rules.
4. **It never fakes it.** Missing information pauses the run, unknown cost reads "unavailable", an unverified material reads "not verified", and welds that are recorded but not modeled are said to be so. For a manufacturing customer, a tool that says "I don't know" is safer than one that guesses.
5. **Every result is auditable.** Extraction JSON, build plan, per-feature SolidWorks status, verification checks, hashes, cost ledger and event log are all inspectable. Revisions are never overwritten.
6. **It is measurable.** A 0-100 score with named issues turns "does it look right?" into a number a reviewer can act on, and it catches stale or wrong files.
7. **Costs are bounded and visible.** A hard API budget cap ($20 by default, checked before every paid call), per-call token tracking and pre-run estimates. The 2026-12-02 demo spent $0.49 for one forward and one reverse run.
8. **Human review is built in.** Drawings are labelled PRELIMINARY / FOR REVIEW, exports need acknowledgement, and engineering flags are located on the drawing. The tool speeds engineers up and leaves final approval with them.
9. **It handles real inputs and scale.** Scanned PDFs, DWG/DXF, multi-sheet files, whole folders, batch runs that survive a failed part, and a serialized SolidWorks worker that never closes a document it did not open.
10. **Confidential data is protected.** MTI's proprietary standard stays in gitignored local config, never in prompts, tests or docs, and the MTI part-model drawings are kept local.
11. **It is tested.** As of 2026-12-03 the pipeline suite shows 1,804 passed and 68 skipped. The UI server suite showed 180 passed on 2026-12-02. UI unit and Playwright suites cover the frontend, including accessibility checks.
12. **It is accessible and consistent.** Keyboard operation, ARIA states, visible focus, WCAG AA contrast, reduced-motion support, one design-token source, a 0-100 grade colour scale shared everywhere.

**Earlier benchmark results (dated, from STATE.md).** On MTI's parts audit (2026-10-26/28), 38 PDF parts ran and all built and verified. 23 of 28 compared parts matched MTI's own models at IoU 0.979 or better, and two misses were MTI model-vs-drawing differences, not pipeline errors. These are historical figures from earlier builds, not from the 2026-12-02 demo.

---

## 9. Limits (read before relying on it)

- **Reverse (3D to 2D) never reaches "verified" yet.** The demo ended at *Review required* (63.3% coverage, 23 open items). Section and detail views are not rebuilt, and GD&T and diameter glyphs are not printed.
- **One material per part.** The SolidWorks 2025 API reads a body's material but has no setter.
- **Weldments:** square and rectangular tube only (ANSI inch, 2/3/4 in square, 3x2, 4x2, 4x3 rectangular, 0.25 wall). Welds are recorded in the plan, cut list and exports but not modeled. Output is a multibody part, not an assembly. Live runs used hand-authored plans. Extraction from a real weldment drawing has not been exercised.
- **Forward fidelity:** the demo part's hole depths deviated from the drawing in four places (a model accuracy item).
- **Learning loop:** "Save all to Learning Loop" is shown disabled because the server has no endpoint for it.
- **Known UI defects on 2026-12-02,** not fixed: empty engineering-flag bodies for A001151E, a wrong filename label on the matched reference (the hash was correct), and a stale "Running" label on the weldment run selector.
- **Environment:** needs Windows with SolidWorks for real builds. The demo was run on SolidWorks 2025 SP5, with an Educational licence watermark on exported drawings.
- **Numbers come from one simple part in the demo,** not a benchmark run.

---

## 10. Sources

`FINAL_UI/README.md`, `FINAL_UI/docs/FEATURE_INVENTORY.md`, `docs/weldments/` (README, UI, ARCHITECTURE_DECISIONS, TEST_REPORT), `docs/scoring/scoring-rubric-emf.md`, `STATE.md`, `CLAUDE.md`, `Presentation Decks/Demo_Run_Report.md`, `Demo_Talking_Points.md`, `evidence/UI_Changes_Last_7_Days.md`.
