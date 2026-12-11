# Native explode capabilities - installed release
SOLIDWORKS Student Edition 2025 SP5, API revision <bound method ISldWorks.RevisionNumber of <win32com.gen_py.SldWorks 2026 Type Library.ISldWorks instance at 0x1287058826800>>. Online help (https://help.solidworks.com/) was not fetched during the run; everything below was verified against the installed type library (win32com gen_py) and by read-back on this machine.

## API (verified in the installed type library)
- `IAssemblyDoc.CreateExplodedView()` -> bool. **Side effect measured:** it also adds a default automatic step `Chain1` that moves all 25 items including the base; the run deletes it with `IConfiguration.DeleteExplodeStep("Chain1")` and asserts that components return to their collapsed positions (0.01 mm).
- `IConfiguration.AddExplodeStep2(ExplDist, ExplDirIndex, ReverseDir, ExplAng, RotAxisIndex, ReverseAng, RotateAboutOrigin, AutoSpaceComponentsOnDrag, out Error)`; Error enum swCreateExplodeStepError_e (0 ok, 2 no explode view, 3 no components, ...). Components are taken from the CURRENT SELECTION and must be selected with `IComponent2.Select4(append, SelectData with Mark = 1, False)`; mark 0 gives error 3 (measured). ExplDirIndex 0/1/2 = assembly X/Y/Z (measured), distance in metres.
- `IConfiguration.GetNumberOfExplodeSteps/GetExplodeStep/DeleteExplodeStep`, `IExplodeStep.GetNumOfComponents/GetComponents/Name`; `IAssemblyDoc.GetExplodedViewNames2/GetExplodedViewCount2/ShowExploded2(ShowIt, Name)/ViewExplodeAssembly/ViewCollapseAssembly/AutoExplode/EditExplodeParameters`.
- `ISketchManager.InsertExplodeLineSketch()` opens the native 3D explode sketch (`3DExplode1`); lines are added with `CreateLine`, then `InsertSketch(True)`.
- **No API renames an exploded view** (no IFeature for it; selection by name fails) -> done with the native ConfigurationManager command *Rename tree item*, confirmed by `GetExplodedViewNames2`.
- **No API for Animate collapse / Animate explode** -> ConfigurationManager context menu (UI), confirmed by the native Animation Controller on screen.
- `Smart Explode Lines...` exists in the view's context menu (seen); not driven. `AutoExplode` (one-click) was not used: it is not semantic disassembly.

## UI controls used
ConfigurationManager tab, view context menu: Explode / Animate explode (or Collapse / Animate collapse), Edit Feature (Explode PropertyManager with editable steps), Smart Explode Lines..., Rename tree item.

## Measured facts to remember
- `IMathTransform.ArrayData[0:9]` is the rotation BY COLUMNS.
- `IComponent2.Transform2` while the view is exploded returns the exploded transform; `GetSpecificTransform(True)` ignores the explode.
