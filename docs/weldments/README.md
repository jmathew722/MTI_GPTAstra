# Weldments (v9)

Drawing (or a hand-authored plan) -> Weldment IR -> structural members -> native SolidWorks part -> reopened, verified -> final STL, cut list, score.

- Contract: [API.md](API.md) · Decisions: [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) · Port: [MIGRATION_MATRIX.md](MIGRATION_MATRIX.md) · Results: [TEST_REPORT.md](TEST_REPORT.md)
- Code: `2D-3D-CAD-Test-Generation/pipeline/weldments/`, `weldment_run.py`, `FINAL_UI/server/weldments_api.py`.

## Run it

```bash
cd 2D-3D-CAD-Test-Generation
PYTHONUTF8=1 python weldment_run.py --fixture frame --worker mock --out output/weld_runs          # no SolidWorks, no API cost
PYTHONUTF8=1 python weldment_run.py --fixture frame --worker solidworks --out ../FINAL_OUTPUTs     # real build (Windows, SolidWorks open)
PYTHONUTF8=1 python weldment_run.py --from-ir my_plan.json --worker solidworks --out ../FINAL_OUTPUTs
PYTHONUTF8=1 python weldment_run.py --drawing data/inputs/drawing_pdfs/<file>.pdf --worker solidworks --out ../FINAL_OUTPUTs   # PAID extraction (budget guard)
PYTHONUTF8=1 python weldment_run.py --correct <run-id>:1 --patch patches.json --worker solidworks --out ../FINAL_OUTPUTs
cd ../FINAL_UI && ./run.ps1 -Repo ../2D-3D-CAD-Test-Generation        # UI + /api/weldments/*
```

Exit codes: 0 completed, 1 completed with warnings, 2 failed, 3 needs input, 4 cancelled, 9 budget cap.
Tests: `python -m pytest tests -q` (repo) and `FINAL_UI/.venv/Scripts/python.exe -m pytest tests/server -q` (API).

## Limits (read before relying on it)

- Native output is a multibody SLDPRT; SLDASM mode is not generated. Welds are recorded (IR, cut list, exports), not modeled.
- Buildable profiles: ANSI inch square tube 2/3/4 in and rectangular tube 3x2/4x2/4x3, 0.25 wall. Other shapes pause for input.
- Extraction through the vision planner has not been run on a real weldment drawing in this work (paid; none of MTI's weldment drawings are in the repo).
  The native pipeline was exercised from hand-authored plans.
- Large-weldment staged planning and weld-symbol reading are not wired in (see MIGRATION_MATRIX.md).
