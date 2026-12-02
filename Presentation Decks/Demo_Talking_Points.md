# Talking points — live demo and fallbacks (Dec 2, 2026 build)

## 6-minute live sequence
1. **Home** (20 s): "Drawing in, verified part out." Show the nav: Workspace, 3D → 2D, Weldments, Scoring.
2. **2D → 3D** (90 s): Import `A001151E.PDF` → Save part → **Run Pipeline**. Narrate the five stages. Last measured: **2:09**, planner call **$0.24**, extraction reused from cache. Point at the CadQuery "pre-validated" preview while SolidWorks builds.
3. **Result** (60 s): final STL from the saved SolidWorks part, Verification **Passed**, Fidelity **93.2**. Say plainly: material shows "Not in catalog (1018 steel)", we did not guess; the rubric flags hole depths (H002 1.014 vs 1.12 in).
4. **3D → 2D** (120 s): choose `115C_ir.SLDPRT` (the first demo's output), Match reference → auto-matched at 95% by file hash. Run: 10 stages, **5:34**, **$0.25**.
5. **Result** (60 s): SLDDRW + PDF generated and reopened; status **Review required**. Show side-by-side: 15 of 20 characteristics matched; the reference prints .50, the model is 0.4375 and we show it rather than override it.
6. **Weldments** (30 s, optional): open the saved run `w-69705b71-001`; real SolidWorks build, score 95/100, welds recorded not modeled.

## What to say about limits (do not skip)
- Reverse never reaches "verified" yet; it is a draft for engineering review (63.3% coverage, 23 open items).
- Section/detail views are not rebuilt; GD&T/diameter glyphs are not printed.
- One material per part (SolidWorks 2025 API has no per-body setter).
- Weldments: tube profiles only, welds not modeled, tested from a plan file, not a drawing.
- Numbers are from one simple part, not a benchmark; historical benchmark values on slide 4 are dated.
- The $20 budget is a hard cap checked before every paid call; this demo spent $0.49.

## If the environment fails
- No SolidWorks / no key: show `Presentation Decks/screenshots/` (real captures from this run) and slides 3, 6, 10–13 of the V2 deck; say they are recordings of the Dec 2 run (IDs on each caption).
- UI will not start: `FINAL_UI/run.ps1 -Repo ..\2D-3D-CAD-Test-Generation`, then `http://127.0.0.1:8200/`.
- Run takes long: forward ~2 min, reverse ~5.5 min; talk through slides 2 and 14 meanwhile.

## Likely questions
- *Is the drawing identical to MTI's?* No: close, 15 of 20 matched, differences listed, engineer must review.
- *What did it cost?* $0.2394 + $0.2479 for the two runs; the ledger total for the whole machine is $2.02 of $20.
- *Why not verified?* Dimension anchors deviate up to 420 mm vs a 1 mm limit, one source value differs from the model, tolerances are never invented.
