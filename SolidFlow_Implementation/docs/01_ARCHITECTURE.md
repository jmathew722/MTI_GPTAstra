# 01 — Architecture and workflow contracts

## Discovery and integration
Map repository modules and current data flow; names below describe responsibilities, not mandatory paths. Reuse existing schemas and migrate compatibly. Identify any recent branch or weldment integration; do not merge unrelated branches. Centralize shared logic without breaking current entry points.

- Reference resolver: explicit selected PDF first; otherwise exact part number/revision/configuration match from prior 2D→3D run manifest; then indexed input folder. Never match merely by fuzzy filename. Multiple candidates require selection; store source hash, page, revision and provenance. No reference: clearly label generated-from-model mode, not exact reproduction.
- Extraction service: deterministic PDF text/vector extraction first, OCR/vision only for scanned or ambiguous content; preserve page geometry, units, scale, note text and coordinates. Record per-field confidence and raw evidence. Cache by source hash and extractor version.
- Drawing IR: sheet size/orientation, title block, borders, projection, view identity/scale/position, notes with line breaks and symbols, dimensions with type/value/tolerance/units/attachment references, GD&T, surface finish, hole/thread callouts, balloons, tables, weld symbols and revision data. Include source bounds, source IDs and reconciliation status.
- Material service: immutable catalog + resolver + SolidWorks adapter + rendering metadata; shared by both directions, single/batch/demo and any assembly/weldment path. Persist material provenance in run manifest.
- Drawing renderer: native SolidWorks views, annotations, dimensions and sheet format; independent verifier compares saved PDF and native state to reference. Layout optimizer only moves items within allowable bounds; preserve reference placements whenever valid.
- API accounting: central provider/model/token/price ledger; no material pricing dependency.

## UI
On 3D→2D setup, show reference selection (auto match/manual PDF), match status and revision, material selector/readback, and export controls for SLDDRW/PDF. Drawing preview supports original/generated side-by-side, overlay and zoom. Show counts for required/matched/missing/extra dimensions and notes, clipping/overlap findings, unresolved geometry and export status. Keep text compact and use collapsible details. Maintain existing SolidFlow sidebar, progress/time/API cost and pipeline results design. In 2D→3D use same material selection with extracted candidate, confirmed assignment and STL appearance. Batch results show per-part failures and allow rerun. Never mark partial output as verified.

## Data and operational safety
Store source inputs read-only. Run-scoped output directories with manifest, source hash, versions, geometry, material, cost and validation reports. Use atomic writes, job cancellation, error recovery and COM serialization on STA worker; avoid closing unrelated user documents. Save copies if source is open. Use existing secrets mechanism/environment and redact logs. Keep old manifests readable; add schema versions and migrations. No hardcoded customer-specific absolute paths.
