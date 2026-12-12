# Improvement plan v16.3 (branch Improvementsv14)

Derived from what actually failed or went unverified in the v16 / v16.2 sessions. Each item has an exit gate.

| # | Finding | Change | Exit gate |
|---|---|---|---|
| 1 | The full browser suite was run on an **unseeded** server, so seeded specs failed and 96 specs were skipped. The project already has `tests/e2e/run_all.sh` (isolated, seeded, hermetic). | Use `run_all.sh` as the one full-suite command; document it. Spec 44 is picked up automatically. | Full seeded run reports its real pass / fail / skipped counts; every failure triaged. |
| 2 | A Parts -> Assembly job hung at "importing STEP solids" for 25+ minutes (SolidWorks wedged / waiting) and the UI showed a normal RUNNING state. | **Stall detection**: the API reports `stalled_s` (seconds since the last event); the page shows an amber note after 3 minutes ("no progress for N min: SolidWorks may be waiting on a dialog; check it, or Cancel") and clears it when events resume. | Unit + API test: a job with an old last event reports `stalled_s`; browser test of the note with a mocked job. |
| 3 | The live UI check was done by hand (submit, poll, download, screenshot). | `tools/parts_assembly_ui_smoke.py`: against a running UI, submit a packaged benchmark, poll to a terminal state, assert gates, download and hash every registered artifact, and report. Reusable, no hidden state. | Script exits 0 on a VERIFIED job and non-zero otherwise; a mock-worker dry run is covered by a test. |
| 4 | A running Parts -> Assembly job is invisible when the Assembly group is collapsed (the dot sits on a hidden child). | The group row shows the running dot while any child runs. | Browser test: collapsed group shows the dot while the mock job runs. |
| 5 | SolidWorks launch failed once with a Student-licence dialog after a force-kill. | Document the cause and the safe recovery (close SolidWorks normally; never force-kill an instance with a live licence) in the Parts -> Assembly README. | Docs only. |

Non-goals: no claim about the native Animate Explode motion (still a recorded limitation), no real-assembly generality claim.
