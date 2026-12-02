# Presentation Decks — instructions (supplied by the user, condensed)

Source: the "SolidFlow live demonstration and MTI presentation V2" brief pasted on 2026-12-02. Full intent preserved; wording condensed.

- Run the current SolidFlow UI in a NEW visible browser window; start/verify backend and the SolidWorks worker; never use mocks or old artifacts as fresh results.
- Forward 2D→3D demo from `Simple parts` through the real UI (Run Pipeline, never Run All); capture before/during/after, results tabs, close-ups; verify native SLDPRT + STL from the saved model.
- Reverse 3D→2D demo from a native simple part (prefer the forward output); capture setup, run, completed workspace, drawing details, reference comparison; verify SLDDRW/PDF; report discrepancies honestly.
- Audit the last 7 days of commits/diffs/docs; capture each implemented UI change; weldments only if integrated and operational.
- Save screenshots, evidence, logs and deck in `Presentation Decks/` with the layout: source/, screenshots/{00_home,01_2D_to_3D/<run>,02_3D_to_2D/<run>,03_UI_Changes,04_Drawing_Comparisons,05_Contact_Sheets}, evidence/{Screenshot_Manifest.csv/json, UI_Changes_Last_7_Days.md, Slide_Evidence_Map.csv, run_logs, demo_artifacts}, decks/, qa/, Demo_Run_Report.md, Demo_Talking_Points.md.
- Update the existing deck to `Solid_Flow_MTI_Presentation_Final_Georgia_V2.pptx` (Georgia, branding, names, editable); never overwrite V1; render and inspect every slide; export PDF; no secrets, no fabricated results, historical benchmarks only with dated sources.
- Respect spend limits; document blockers; leave the browser on the latest completed workspace.
