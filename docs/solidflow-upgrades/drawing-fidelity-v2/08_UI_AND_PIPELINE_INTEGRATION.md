# SolidFlow UI and orchestration integration

Preserve current dark industrial SolidFlow design, Champagne Gold accent if already configured, existing workspace layout, sidebar behavior and pipeline results. No unrelated redesign. Use existing component library and event contracts.

## Setup (3D-to-2D)
Add compact Drawing Quality collapsible section: layout mode (Reference Exact default when reference available, Manufacturing Optimized default without reference); reference PDF source and auto-resolved prior-run status; hidden geometry policy (Auto recommended, source-required, explicit review override); horizontal dimension text default on; scale policy; supplemental dimension policy; bounded correction settings under advanced options. Do not expose switches that quietly disable critical manufacturing requirements. Show explicit review warnings for deviations. Batch input uses per-part source match, not one reference applied to all.

## Runtime
Reuse top progress/time/cost/status bar. Map stages: Source extraction, CAD analysis, Feature mapping, Native views, Annotation generation, Layout, QA/correction, Export. Emit real completion, elapsed time, per-stage errors, actual OCR usage and configured cost; avoid fictional estimates. Keep existing cancellation and retry behavior. Serialize SolidWorks operations, isolate per-run artifacts and release COM handles safely. Existing 2D-to-3D run metadata should link to source and part hashes/configuration for lookup. Do not rename storage without migration.

## Results
Keep Pipeline Results collapsed by default if existing behavior. Add drawing fidelity summary (score + verification state), category breakdown, missing/reference-conflict notes, source vs generated viewer and optional overlay. Corrections tab shows issue IDs, before/after evidence, repair attempts and remaining blockers. Feature/view selection can highlight corresponding anchor if supported. Clearly distinguish model-derived supplemental dimensions and unverified source requirements. Show native drawing and PDF previews only when available; never display stale output as current.

## Export
Preserve bottom setup export area and existing SLDDRW/PDF actions. Add QA report JSON/MD and optional comparison PNG export. Verified exports enabled only for correct run, configuration and hashes; draft export explicitly labeled if allowed. Existing frontend routes/API contracts must remain functional. Add compatible fields rather than breaking existing clients. Test responsive UI and existing 2D-to-3D, scoring and batch workflows.
