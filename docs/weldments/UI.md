# Weldments UI (frontend handoff)

Two new pages in the existing SolidFlow shell: **Weldments** (`#/weldments`) and **Weldment Pipeline Results** (`#/weldresults`).
They sit after *Pipeline Results* in the sidebar; every existing item, route and test is unchanged. Vanilla JS, no new dependency,
no new colors (all tokens). Backend contract: [API.md](API.md).

## Files (all under `FINAL_UI/web/` unless noted)

| File | Role |
|---|---|
| `static/js/core/weldapi.js` | `McA.weldapi`: one function per `/api/weldments/*` route, URL builders, SSE client with seq de-duplication. Node-loadable. |
| `static/js/logic/weldview.js` | `McA.weldview`: pure presentation rules (state labels, monotonic progress, cost "unavailable", weld text from stated fields only, cut-list grouping, check counts, provisional score, patch validation, revision diff, exports with reasons). Unit-tested. |
| `static/js/features/weldrun.js` | `McA.weld`: the selected weldment run (id + revision), snapshot, run list, capability, event log; SSE + polling fallback; stale-event and stale-fetch rejection. **Separate from `McA.store`.** |
| `static/js/features/wfviewer.js` | `McA.wfviewer`: multi-mesh three.js viewer (member previews, highlight, isolate, visibility, final STL). |
| `static/js/ui/weldtables.js` | Shared tables (joints, cut list, checks, logs) used by both pages. |
| `static/js/pages/weldments.js` | Workspace page. |
| `static/js/pages/weldresults.js` | Results page. |
| `static/css/weldments.css` | Layout for both pages (tokens only). |
| `index.html`, `static/js/core/router.js` | Nav items, two page sections, scripts, routes. |
| `tests/unit/weldview.test.js`, `tests/e2e/tests/36-weldments-ui.spec.ts`, `tests/e2e/tests/37-weldments-live.spec.ts`, `tests/e2e/helpers/weldmock.ts` | Tests (see below). |

## State separation

* Selection lives in `McA.weld.state.sel` and `localStorage["mca.weld.run"]` (`{id, rev}`). Layout in `mca.ui.weld.layout`, source in `mca.weld.source`, results tab in `mca.ui.weldresults.tab`. The part pipeline keys (`mca.activeRun`, `mca.selected`, `McA.store`) are never written by these pages (test 36c).
* The URL wins over the remembered selection: `#/weldments?run=<id>&rev=<n>`, `#/weldresults?run=<id>&rev=<n>`. A refresh restores the run; a vanished run (404) becomes an error state, never another run's data.
* A drawing is imported through the existing `POST /api/parts` (shared infrastructure); the page does **not** dispatch `parts/select`, so the 2D to 3D selection is untouched. The uploaded part does appear in the 2D to 3D part list (it is a stored drawing).

## Behaviour that matters

* **Layout:** drawing left, model right. *Swap viewers* is enabled only when a verified final STL exists (`artifact.kind == "stl" && final`), never changes sides on its own (a live completion shows a toast instead), and the preference is restored only when a finished run is opened fresh. *Full-width model* and per-panel fullscreen are separate controls.
* **Honest model badge:** `Preview: not final` for member previews, `Final STL (verified)` only for the hash-matched `model.stl`, `No model` otherwise. Revision or run change clears the old mesh first. The final STL is one mesh, so member highlight/isolate is disabled with an explanation; the Members list and drawing evidence still work.
* **Progress/cost:** percentage only from backend `progress`, monotonic, 99 until a done state; ETA `unknown` unless the server gives one; unknown cost is `unavailable` (never `$0`); estimates are labelled `(estimated)`; the rate date appears only next to a real actual cost.
* **Mock worker** runs carry a visible warning banner and a chip; they are never presented as real CAD.
* **Needs input:** the form lists each missing field with the backend question and evidence; nothing is defaulted; a reason is required; submit creates a new revision via `POST .../corrections`.
* **Corrections** (Results): structured patch (path, old, new, unit, rationale, evidence), batch, expected-effect preview (the server confirms `invalidated`/`full_rebuild` on submit), `409` shows the latest revision and a *Load latest* action, revisions are never overwritten, compare any two revisions.
* **Exports:** real downloads from the registered `artifact.url` only; a missing kind is a disabled control with the reason.
* Secrets patterns (`sk-...`, `api_key=...`, bearer tokens) are stripped from logs, error messages and previewed extraction text.

## Running the tests

```bash
cd FINAL_UI
node --test tests/unit/weldview.test.js          # 14 tests, no server
# UI contract tests: a mock stands in for /api/weldments (helpers/weldmock.ts)
MCAGENT_DATA=<data dir> ./run.ps1 ...             # any server on the new web code, e.g. PORT=8231
cd tests/e2e && BASE_URL=http://127.0.0.1:8231 npx playwright test tests/36-weldments-ui.spec.ts
# live: same UI vs the real backend + mock worker (skips itself when /api/weldments is absent)
BASE_URL=http://127.0.0.1:8231 npx playwright test tests/37-weldments-live.spec.ts
WELD_SHOTS=<dir> ...                              # also writes screenshots of the states the tests reach
```

## Known limits / integration gaps

* **Output location** is shown read-only (the API reports one `store_root`); there is no API to choose another location, so no selector is offered.
* The API has no log endpoint and no per-member evidence overlay on the drawing: logs are built from the event stream (finished runs replay it once); evidence opens the page image, not a drawn bounding box.
* Page count of an already-stored part (not uploaded in this browser session) is unknown before the run; the pre-run preview is page 1.
* Real SolidWorks output (native save/reopen, trims, weld features) is verified by the backend/worker, not by these tests.
