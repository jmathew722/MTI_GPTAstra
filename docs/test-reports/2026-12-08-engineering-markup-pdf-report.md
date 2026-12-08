# 2026-12-08: Engineering Markup PDF download, test report

Branch `ImprovementsV10`. Plan and decisions: [engineering-markup-pdf-plan](../product/engineering-markup-pdf-plan.md). No model call, no API cost (the budget ledger is unchanged).

## What was built

A "download as PDF" control for the automatic Engineering Markup, in three places (2D Drawing toolbar, Export card, Results > Drawing flags). The server sends the pipeline's
marked PDF (drawing pages with red boxes + label rail + findings report) as an attachment named `<part>_engineering_markup.pdf`, stamped with a provenance footer on a copy.
Nothing is offered when there is nothing real to download; the control says why.

## Why the user saw no option

The PDF route existed but nothing in the UI called it (`McA.api.engineeringMarkupPdfURL` was unused); the viewer showed PNG previews only, and the one "Download annotated PDF"
link is the human pre-run markup (a different artifact), shown only for parts that have one.

## Tests run (commands from the repo root)

| Suite | Command | Result |
|---|---|---|
| New API tests | `cd FINAL_UI && .venv/Scripts/python.exe -m pytest tests/server/test_app_markup_pdf.py -q` | 7 passed |
| New pipeline test | `cd 2D-3D-CAD-Test-Generation && PYTHONUTF8=1 python -m pytest tests/test_engineering_markup.py -q` | 17 passed |
| New unit tests | `cd FINAL_UI && node --test tests/unit/markupview.test.js` | 11 passed |
| New e2e spec (isolated seeded server) | `cd FINAL_UI/tests/e2e && SPECS="41-markup-pdf" ./run_all.sh 8291` | 7 passed (58 skipped without a real part) |
| Real part through the UI | server on the real data folder, `MARKUP_REAL_SESSION=0d95e5b600e3 MARKUP_REAL_PART=25207 npx playwright test tests/41-markup-pdf.spec.ts -g "58 a real part"` | 1 passed |
| Full Python suite | `cd 2D-3D-CAD-Test-Generation && PYTHONUTF8=1 python -m pytest tests -q` | 1827 passed, 68 skipped, 0 failed |
| Full UI server suite | `cd FINAL_UI && .venv/Scripts/python.exe -m pytest tests/server -q` | 197 passed |
| Full JS unit suite | `cd FINAL_UI && node --test tests/unit/*.test.js` | 325 passed |
| Full browser suite, 2 shards | `cd FINAL_UI/tests/e2e && ./run_all.sh 8281 1/2` and `./run_all.sh 8282 2/2` | shard 1/2 alone: 112 passed, 2 skipped, 0 failed; shard 2/2: 100 passed, 12 skipped, 0 failed |

## What the e2e tests prove (real browser, real download)

- The toolbar button is enabled for a flagged run; clicking it fires a real `download` event; the file is saved with `download.saveAs`, named `<part>_engineering_markup.pdf`,
  starts with `%PDF-`, has more pages than the marked sheets (the findings report is appended), and its extracted text contains `PRELIMINARY / FOR REVIEW`, the part,
  `Engineering markup report`, `Page 1 of N` and every flag id (EF-001 to EF-004); the PDF title metadata is set.
- The Export card button and the Results button download the same document; Enter on the focused button downloads.
- A clean run: all controls disabled, tooltip and visible line say "no engineering flags", the API answers 404 with that reason, no download happens.
- A failed generation: disabled with `MARKUP_GENERATION_FAILED`; the flags stay listed.
- A 500 and a 200-that-is-not-a-PDF show an error toast and download nothing; the button recovers.
- Switching to another part refreshes the control (no stale enabled state).
- Real part 25207 (6 flags, 2 pages + 1 report page) downloaded through the live UI: `docs/product/evidence/engineering-markup-pdf/25207_engineering_markup.pdf`.

## Defects found by the regression run and fixed

| Finding | Cause | Fix |
|---|---|---|
| axe `label-content-name-mismatch` on the new labelled button | `aria-label` did not contain the visible text | the accessible name now starts with the visible text (`markuppdf.js`) |
| spec 34 test 130 failed: control `rv-record` has no accessible name by the spec's heuristic | the 3D -> 2D "Record this run as a video" checkbox (added with the OBS recorder, commit `b001c9f`) is wrapped in a label but the check only looks at `label[for]`/`aria-label` | added `aria-label` (same text as the visible label); this failure was introduced by the OBS commit, which only re-ran the recording specs |
| spec 16 axe: `color-contrast` on a toast mid-fade (`.is-leaving`), intermittent | axe measured a toast at partial opacity after the demo run | the test waits until toasts are gone before running axe (the page state axe should judge) |

## Note on running the browser suite

Run the two shards one after the other on this machine. With both shards running at the same time, spec 22 (flag keyboard navigation and the 2x DPR alignment) timed out twice in the same
two tests; each passes when run alone, with specs 01 to 22 on one server, and when shard 1/2 runs by itself (112 passed). The cause is CPU contention against 8 s expect timeouts, not the new feature.

## Evidence files

`docs/product/evidence/engineering-markup-pdf/`: `25207_engineering_markup.pdf` (the downloaded real PDF), `real-25207-downloaded-pdf-page1.png`, `real-25207-toolbar-button-1440x900.png`,
`toolbar-button-enabled-1440x900.png`, `results-flags-panel-button-1440x900.png`, `toolbar-button-disabled-clean-1440x900.png`. The real part is 25207 because the
preferred A001151E has no engineering flags (its markup status is `not_needed`), so there is nothing to download for it; 25207 is already tracked in `FINAL_OUTPUTs/`.

## Limits

- The footer is added at download time; opening the raw file from the output folder shows the pipeline artifact without it.
- Unlocated flags are listed on the rail and in the report as UNLOCATED; no position is guessed.
