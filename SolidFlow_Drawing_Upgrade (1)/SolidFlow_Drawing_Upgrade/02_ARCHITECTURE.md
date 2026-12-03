# Architecture and integration contracts

## Pipeline stages
`resolve_inputs -> extract_reference -> analyze_model -> match_features -> plan_drawing -> build_native_views -> apply_annotations -> optimize_layout -> rebuild_and_export -> validate -> bounded_repair -> publish`

Reuse current orchestration, logging, COM adapter, run IDs, artifact storage and UI event bus. Implement logical modules in existing conventions; do not create parallel implementations unnecessarily.

| Logical module | Inputs | Outputs |
|---|---|---|
| ReferenceExtractor | PDF, page transforms | ReferenceSpec |
| CADFeatureAnalyzer | part, configuration | ModelFeatureIndex |
| FeatureMatcher | reference, model index | correspondence + unresolved items |
| DrawingPlanner | matched spec, template, mode | DrawingPlan |
| NativeDrawingAdapter | plan, live SolidWorks | editable drawing + entity handles |
| LayoutOptimizer | sheet/view bounds, actual annotation bounds | placement operations |
| DrawingValidator | spec, native objects, PDF | QAReport |
| CorrectionEngine | QA issues, plan | bounded targeted repair operations |

## Versioned data contracts (illustrative JSON)
```json
{
  "schema_version": 1,
  "run_id": "unique-run",
  "mode": "reference_exact",
  "source": {"path": "...", "sha256": "...", "page": 1, "units": "inch", "projection": null},
  "views": [{"id": "lower", "role": "projected", "parent": "primary", "scale": null, "hidden_policy": "required_internal_edges"}],
  "requirements": [{"id": "R-001", "kind": "machining_note", "raw_text": null, "normalized_value": null, "tolerance": null, "source_bbox": null, "confidence": null, "feature_ids": [], "view_id": null, "anchor": null, "status": "unresolved"}]
}
```
Maintain raw text separate from normalized semantic content. Store units, nominal values, upper/lower tolerance, precision, symbols, count, process, thread standard/designation, depth and provenance separately. Unknown values are null, never zero. Feature index records stable IDs, persistent references when available, configuration, type, axes, faces/edges, diameter/radius/depth, and verification method. Anchors record feature ID, view ID, projected point, entity reference and attachment status. DrawingPlan also carries sheet bounds, title-block exclusions, view transforms, intended annotation lanes and scale constraints.

QAReport contains requirement-level evidence, measured bounds, native annotation IDs, source and model comparisons, issue severity, repair history, export hashes and final state. Persist intermediate artifacts for debugging and reruns. Use schema validation and migrations; maintain backward-compatible readers.

## Coordinates and execution
PDF coordinates (including crop/rotation) -> normalized page -> sheet meters; model coordinates -> view transform -> sheet meters. Test known points and transforms. Preserve source units in displayed text. Confirm API coordinate conventions on installed version. Execute SolidWorks COM operations serially on the appropriate apartment/thread; marshal no live COM objects across worker threads. Perform extraction/layout computation outside COM where safe. Reacquire persistent refs after rebuild. Write outputs atomically and do not overwrite source models/templates. Cache extraction by PDF hash + extractor version; model index by file hash/configuration/version. Separate verified manufacturing truth from layout preferences.
