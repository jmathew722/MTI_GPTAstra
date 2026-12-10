# Operator runbook: drawing standards review (Subproject 01)

**Flag:** environment variable `SOLIDFLOW_ISO_REVIEW`. `1` = after each drawing the worker writes `drawing_ir.json` and `iso_review.json` next to `drawing.pdf` and adds a summary to the job JSON; anything else (default) = nothing changes.

**Enable:** set `SOLIDFLOW_ISO_REVIEW=1` in the environment that starts the UI server (`FINAL_UI/run.ps1`), restart the server, run a 3D -> 2D job. The 3D -> 2D Verification tab shows "Drawing standards review" for jobs that produced it.

**Rollback:** unset the variable and restart the server. No migration exists, nothing is deleted: previous jobs keep their `drawing_ir.json` / `iso_review.json` as ordinary artifacts, and jobs made without the flag are unaffected. The default-off behaviour is asserted by `test_engine_flag_is_off_by_default` (a source check of the flag guard); a live run without the flag was not separately repeated, and rollback was not exercised end to end.

**Review old drawings (no SolidWorks, no API cost):** `python -m reverse.iso_review <stage dir>` where the stage dir holds `drawing.pdf` and the worker JSON (`.../<part>/active`). It (re)writes the two files.

**Reading a result:** counts are rules passed of rules evaluable for the drawing's profile; `blocked` means the data was not recorded (never a pass); `not_applicable` means the rule does not apply to this profile (ISO-only rules on ANSI sheets). `unverified-standard-not-accessed` rules are house or readability checks. The review is advisory: it does not change the verification verdict and makes no ISO compliance or manufacturing-approval claim.

**Troubleshooting:** `ISO_REVIEW_FAILED` (low) in a job's issues means the review raised an error; the drawing is unaffected. A part whose run failed before a drawing existed shows every rule `blocked`.
