# Demo run report — SolidFlow live demonstration and MTI deck V2

Executed 2026-12-02, 02:21–03:05 EST (UTC-5). Everything below was run for real on this machine; blocked or weak points are stated as such.

## 1. Environment (baseline)

| Item | Value |
|---|---|
| Branch / commit | `ImprovementsV9` @ `16ce4d7` (pushed to `jmathew722/MTI_GPTAstra`) |
| Working tree at start | dirty only in generated `FINAL_OUTPUTs/A001151E/*` (rewritten by this demo's run); no source edits made for the demo |
| UI served | `FINAL_UI/run.ps1 -Repo ..\2D-3D-CAD-Test-Generation`, port **8251** (the user's server on 8200 was left alone). Checked it is this branch: `/api/weldments/capability` returns `solidworks:true, contract:1`; sidebar shows Weldments + Weldment Pipeline Results |
| Python / Node | 3.12.10 / 24.18.0 |
| Browser | Playwright Chromium 159 in a **new headed window** (`evidence/scripts/keeper.js`, CDP :9333, kept alive), viewport 1920x1080, DSF 2, dark scheme, 100% zoom |
| SolidWorks | 2025 SP5 (33.5.0), attached to the running session (2 user documents were open and were not touched) |
| Provider / model | OpenAI `gpt-6-astra` (`config/models.json`), key from `.env` (never printed) |
| Budget | hard cap `API_BUDGET_USD` default **$20**; ledger total after the demo **$2.02** |
| Original deck | `Solid_Flow_MTI_Presentation_Final_Georgia.pptx` (repo root) = `source/Solid_Flow_MTI_Presentation_Final_Georgia (1).pptx`, SHA-256 `762eed4e24e56ec0c450662231cdd989952bd32686ef5c8444ac144f9cc710a8`, **unchanged** after the build (re-hashed) |

## 2. Forward demo: 2D to 3D (real, through the UI)

| Item | Result |
|---|---|
| Input | `data/inputs/simple_parts/A001151E.PDF` (3 views, fully dimensioned), imported with the Home upload control, then **Save part**, then **Run Pipeline** (never Run All) |
| Run | run id `030d579b4384`, session `f7d21743b204`, started 07:25:08Z (02:25 EST) |
| Cache | extraction **reused** (cached 2026-11-15, "reused" in `ir_report.json`); the **planner call was fresh** |
| Terminal state | **Completed**, 5/5 stages, 100%, **2:09** runtime, Verification **Passed**, Fidelity **93.2 (Excellent)** |
| Cost (actual, from token usage) | planner 16,970 in / 0 cached / 1,393 out = **$0.2394** (ledger row 07:26:05Z, rates of 2026-11-27); estimate shown before the run $0.34–$0.95 (expected $0.70); time estimate 3.2–8.7 min |
| Native part | `FINAL_OUTPUTs/A001151E/115C_ir.SLDPRT` (116,177 B, written 02:27:14) — built by SolidWorks, `sw_ok: true`, volume 11.4268 in³ |
| STL | `115 C_ir.STL`, 1,806 triangles, all finite, bbox 82.55 x 38.10 x 69.85 mm (= 3.25 x 1.5 x 2.75 in, matches Model check), volume 11.4337 in³ (0.06% from SolidWorks' value, tessellation) |
| Downloads via the UI | `Export Selected` → SLDPRT 116,177 B (byte-identical to the file on disk); `Download all (.zip)` 375,650 B. The UI announced "Downloading 3 files" (SLDPRT x2 + STL); the browser sits in another process, so only the SLDPRT and ZIP responses were re-verified |
| Material | title block says "1018 steel"; the MTI catalog (139 materials, 11 classes) was loaded but the text is not an exact catalog name, so the part is shown **Not in catalog (1018 steel)** and no material was assigned (no substitution). Viewer banner: "Preview: material not verified" |
| Engineering markup | `engineering_markup.json` status `not_needed`, 0 findings. The results drawer still lists "3 medium" build-plan notes whose bodies render empty — **UI defect, not fixed** |
| Fidelity findings | the rubric also lists 4 high / 1 low items: hole depths differ from the drawing (H002 1.014 in vs 1.12 in, H003 2.312 vs 2.38 in) |
| Screenshots | `screenshots/01_2D_to_3D/030d579b4384/` (full-viewport before / during / after, every results section, STL iso/front/top/right, runtime & cost, export) |

## 3. Reverse demo: 3D to 2D (real, through the UI)

| Item | Result |
|---|---|
| Input part | `115C_ir.SLDPRT` = **the forward run's output** (round trip, not an independent part); imported with the 3D→2D file chooser. The source part was never written |
| Mode | **Match reference** (reference-assisted; not model-only). Auto-find matched `data/inputs/simple_parts/A001151E.PDF` by SHA-256 (`19466ae0…`) at **95% confidence**. The UI labels the matched file "A001171E.PDF" — wrong label, hash is right (**defect**) |
| Template / profile | Solid Flow ANSI B landscape (17x11 in) generated default, "us third angle inch"; sheet 22 x 17 in |
| Job | `r3d_65d0d89e23a29785` (UI id a29785), started 07:30:39Z, **5 min 34 s** (333.6 s), 10 stages: Preflight, STL export, Reference, Extraction (88.9 s), View planning, Native drawing, Dimension layout (73.7 s), Compare and correct (138.3 s), Verification (done with warnings), Publish |
| Cost | extraction 11,401 in / 2,677 out = **$0.2479** (reverse-reference extraction, fresh) |
| Terminal state | all stages done; **Review required** — never `verified` |
| Files | `drawing.slddrw` 95,387 B and `drawing.pdf` 47,229 B written 02:36 (fresh), plus model.stl, verification.json, qa.json, layout_report.json |
| Reopen / PDF checks | `reopen_check.json`: opened = true, 3 views (scale 1.0), 15 dimensions, 1 sheet, no errors; `pdf_check.json`: 1 page, vector, no clipped text, no overlaps; PDF = 22 x 17 in |
| UI downloads | SLDDRW 95,387 B and PDF 47,229 B equal the job files (sha prefixes match) |
| Comparison vs reference | `verification.json`: **15 of 20** characteristics matched (coverage 63.3%, diagnostic only); 23 open items, 12 hard failures. Value mismatch: reference prints **.50**, model is **0.4375** (shown, not overridden); two ±.005 tolerances kept as review items (never invented); hole callouts reproduced verbatim as editable notes, not associative; 3 low-confidence text items; anchor deviation up to 420.7 mm against a 1.0 mm limit; source dimensions .44 / .94 / .75 are not reproduced. Side-by-side, overlay and 300 dpi crops: `screenshots/04_Drawing_Comparisons/` |
| Watermark | the exported drawing shows "SOLIDWORKS Educational Product. For Instructional Use Only." (licence in use) |
| Not rebuilt | section/detail views; GD&T and diameter glyphs are not printed by the export font |

## 4. Weldments (last-7-days audit item)

Integrated and working. A fresh run `w-69705b71-001` was created with the SolidWorks worker from the hand-authored frame plan (27 x 21 in, 3x3x0.25 square tube, 5 members), opened and watched in the Weldments page: 8 stages, **Completed with warnings**, 1:12, score **95/100** (rubric weldment-rubric-v1, 91% of criteria evaluated, 4 joint weld checks `unknown`), API **$0.00**, final STL "verified", material not assigned (A500 steel not in catalog). All 10 Weldment Pipeline Results tabs captured. Limits: the input was a plan file (no drawing, so **no extraction was exercised**), welds are recorded but not modeled, output is a part file (no assembly). Observed label defect: the run selector still reads "Running · rev 1".

## 5. Costs for this demo (ledger `~/.mti-2d-3d/budget_ledger.jsonl`)

| Row | Cost |
|---|---|
| 2D→3D planner A001151E | $0.23935 |
| 3D→2D reference extraction 115C_ir | $0.24786 |
| Demo total | **$0.4872** |
| Whole-machine ledger after demo | $2.0199 of the $20 cap (includes earlier same-day test spend) |

## 6. UI changes audit

`evidence/UI_Changes_Last_7_Days.md` (window Nov 25 – Dec 2, EST). 19 items, status LIVE / SHIPPED / PARTIAL; unverified features are not claimed.

## 7. Deck

`decks/Solid_Flow_MTI_Presentation_Final_Georgia_V2.pptx` (15 slides, editable text, Georgia throughout, navy/gold theme and MTI + AI Leaders marks kept, speaker notes on 14 slides) and `.pdf`. Built with PowerPoint COM from a byte copy of V1 (`evidence/scripts/build_deck.py`). All 15 slides were rendered to PNG (`qa/v2_render/`) and inspected; see `qa/QA_Report.md`. V1 hash unchanged.

## 8. Remaining issues and blockers

1. Reverse pipeline never reaches `verified` (63.3% coverage, 23 open items, one genuine model-vs-drawing mismatch). Not claimed as exact replication.
2. Forward fidelity flags 4 hole-depth deviations (see section 2); this is a model accuracy item, not a UI one.
3. Forward extraction was cached (not a fresh paid extraction); only the planner call was fresh.
4. Weldments: no drawing-driven run (would be a paid extraction on a drawing we do not have locally); plan-file input only.
5. UI defects: empty engineering-flag bodies (A001151E), wrong "A001171E.PDF" label on the matched reference, stale "Running · rev 1" run-selector label, the header API cost chip read $1.28 while the run's own cost is $0.2394 (chip scope not verified; do not quote it as the run cost).
6. Mixed per-body material not settable (SolidWorks 2025 API); `AISI 1018` verified-material screenshots on the evidence map come from the materials test run earlier on Dec 2, not from the demo part (marked `FROM_D_RUN`).
7. Pre-run 3D→2D setup captures show an older failed Nov 27 job in the queue/header; the deck crops it out and says so.
8. Drag-and-drop was not used; imports used the file inputs the controls expose.

## 9. Reproduce

```powershell
cd FINAL_UI; $env:PORT='8251'; powershell -ExecutionPolicy Bypass -File .\run.ps1 -Repo ..\2D-3D-CAD-Test-Generation
node "Presentation Decks/evidence/scripts/keeper.js" http://127.0.0.1:8251/      # new headed window, CDP :9333
node "Presentation Decks/evidence/scripts/fwd1.js"; node ...\fwd2.js ...          # forward: import, save, run, results, exports
node ...\rev1.js; rev2.js; rev3.js; rev4.js; rev5.js; rev6.js                     # reverse
python "Presentation Decks/evidence/scripts/build_deck.py"                         # deck V2 (PowerPoint COM)
```

## 10. Content that is customer / proprietary

`screenshots/` and `evidence/demo_artifacts/` contain MTI drawings (A001151E reference PDF, the generated SLDDRW/PDF, comparison renders, A001921E results). The deck itself embeds those screenshots. Keep this folder local; it is not for public distribution.
