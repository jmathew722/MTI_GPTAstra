# Engineering Markup: download as PDF (architecture decision and plan)

Date: 2026-12-08. Status: implemented and tested (see [test report](../test-reports/2026-12-08-engineering-markup-pdf-report.md)).

## Problem

After a run the pipeline already writes `<part>_engineering_markup.pdf` (every drawing page with red flag boxes, number badges and a label rail,
plus appended findings-report pages) and serves it at `GET /api/parts/{session}/{part}/engineering-markup.pdf`. Discovery found:

| Finding | Detail |
|---|---|
| Backend | The route existed, but returned the file `inline` with no attachment name and a bare 404 text. |
| UI | `McA.api.engineeringMarkupPdfURL` existed and was used by **nothing**. The viewer showed the markup as PNG page previews only; the only PDF link was "Download annotated PDF", a different artifact (the human pre-run markup). There was no way to save the engineering markup as a PDF. |
| Provenance | The stored PDF carries no part / run / drawing hash / date / "preliminary" wording, so a copy saved out of the app could not be traced or told apart from a reviewed document. |
| Honesty states | No flags, stale (drawing revised), failed generation and unknown part all collapsed into a 404 with no reason. |

## Decisions

1. **Server-rendered, not client-side.** The PDF is already produced by PyMuPDF from the real drawing and the validated findings. Re-building it in the browser
   (print stylesheet or pdf-lib) would duplicate the layout logic, lose vector quality and could not guarantee that the file equals what the pipeline stored.
   Rejected: `window.print()` (browser-dependent, includes UI chrome), pdf-lib in the page (second renderer, large dependency), rasterising the PNG previews (low resolution, no text).
2. **Reuse the existing route; add `?download=true`.** Without it the response stays inline (viewer-friendly). With it: `Content-Disposition: attachment; filename="<part>_engineering_markup.pdf"`.
   No new route, no new storage, no change to the manifest or to existing artifacts.
3. **A provenance footer on a COPY.** `pipeline.engineering_markup.export_pdf_bytes` re-opens the stored PDF and writes every page again with a footer strip (taller by 20 pt, same width):
   `PRELIMINARY / FOR REVIEW`, part, run id, first 12 hex of the drawing SHA-256, flag count, generated time, exported time (UTC), `Page n of N`; plus PDF metadata (title, subject).
   The stored artifact is never modified, so its hash, ETag (`generation_key`) and the manifest stay valid. No filesystem path, key or secret is written.
4. **Never an empty or fake PDF.** If there is nothing to download the control is disabled and says why; the API returns 404 with a JSON `detail` reason
   (`not_needed` no flags / `stale` / `failed` with its code / none yet). A corrupt stored PDF is a clear 500, and the UI downloads nothing.
5. **One shared state, three entry points** (all driven by `McA.markupview.pdfAction`, which is pure and unit-tested):
   - the 2D Drawing toolbar (icon button, download arrow, next to Crop): enabled with a descriptive aria-label ("... as a PDF (4 flags, 3 pages)"), otherwise disabled with the reason as tooltip;
   - Export card: secondary button "Engineering markup (PDF)" with a visible reason line under it;
   - Pipeline Results > Drawing flags: secondary button next to the existing "Download annotated PDF" (kept; it is a different artifact).
   Champagne gold stays reserved for Run Pipeline; these are secondary/ghost styles like the other exports.
6. **Fetch, validate, then save.** The click fetches the PDF (`cache: no-store`), refuses anything that is not `%PDF-` or tiny, then saves a blob under the
   file name. Errors (404 reason, 500, bad body, network) show an error toast and download nothing. Success shows an `ok` toast with the file name and size, like the other exports.
   While preparing, the control is disabled and `aria-busy`; double clicks are ignored.
7. **Stale and part switching.** The state comes from the selected part's `engineering_markup` summary (`status`: ready/partial/stale/failed/not_needed). It refreshes on every outputs change and part switch,
   and the server re-checks the manifest and the drawing hash on every request, so a stale or replaced markup can never be downloaded.
8. **Large drawings.** The footer strip scales with the sheet (`k = max(1, longest side / 792)`); pages are copied by `show_pdf_page` (vector, no re-render). Report pages are included.
9. **Accessibility.** Native `<button>`s, `aria-label` that states availability or the reason, `aria-busy`, tooltip, keyboard Enter/Space, visible reason text in the Export card and Results panel, toast mirrored into the live regions.
10. **Privacy / analytics.** No analytics, no external call, no model call (no cost). The PDF contains the customer's own drawing and flags only.

## API contract

`GET /api/parts/{session}/{part}/engineering-markup.pdf[?download=true]`

| Case | Status | Headers / body |
|---|---|---|
| ready / partial, PDF present | 200 | `application/pdf`; `Content-Disposition: attachment; filename="<part>_engineering_markup.pdf"` (inline without `download=true`); `Cache-Control: no-store`; `ETag: "<generation_key>"`; `X-Content-Type-Options: nosniff`; body = stamped copy |
| no markup / not_needed / stale / failed | 404 | JSON `{"detail": "<reason>"}` |
| unknown part | 404 | `{"detail": "Unknown part"}` |
| stored PDF unreadable | 500 | `{"detail": "The engineering markup PDF could not be prepared (<ErrorType>)."}` |

File name: `pdf_filename(part)` keeps letters, digits, `-`, `_`, `.`; everything else becomes `_`; leading/trailing `.`/`_` are stripped; never empty.

## Files

- `2D-3D-CAD-Test-Generation/pipeline/engineering_markup.py`: `pdf_filename`, `export_pdf_bytes`, `HONESTY`.
- `FINAL_UI/server/app.py`: route, `markup_pdf_unavailable_reason`.
- `FINAL_UI/web/static/js/logic/markupview.js`: `pdfName`, `pdfAction` (pure).
- `FINAL_UI/web/static/js/features/markuppdf.js` (new), `engineering-flags.js`, `main.js`, `index.html`, `css/features.css`.

## Tests

| Level | Test |
|---|---|
| Unit (node) | `tests/unit/markupview.test.js`: `pdfName` safety, `pdfAction` enabled/disabled for every state and reason |
| Unit (pytest) | `tests/test_engineering_markup.py::test_export_pdf_bytes_*`: footer strip, text, metadata, source untouched |
| API (pytest) | `FINAL_UI/tests/server/test_app_markup_pdf.py`: attachment/inline headers, `%PDF`, page count, drawing + report + footer text, no paths/secrets, stored hash unchanged, 404 reasons, 500 on corrupt file, safe names |
| E2E (Playwright) | `FINAL_UI/tests/e2e/tests/41-markup-pdf.spec.ts`: click the real button, capture the download event, `saveAs`, assert file name, size, `%PDF-`, page count, text of every flag id, metadata; Export card and Results buttons; keyboard Enter; clean run disabled + reason + no download; failed state; 500 and non-PDF 200 show an error toast and download nothing; part switch updates the control; real part (`MARKUP_REAL_SESSION`/`MARKUP_REAL_PART`) end to end |

## Rollout and rollback

Additive: one query parameter, one new JS file, buttons, CSS. Existing inline behaviour, the page PNG routes, the manifest and stored artifacts are unchanged.
Rollback: revert the commit; nothing is migrated and no stored file is rewritten.

## Not done / limits

- The footer is stamped at download time, so a PDF opened from the output folder directly has no footer (it is the raw pipeline artifact).
- The PDF is only as good as the pipeline's flag placement: unlocated flags are listed on the rail and in the report as `UNLOCATED`, never guessed.
