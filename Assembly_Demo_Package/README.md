# Flanged shaft support assembly benchmark
Eight independent solid STEP files, an assembled reference STEP and a geometry verification manifest. Created from original parametric CAD, not downloaded. All dimensions in mm. Run `python generate_parts.py` with CadQuery installed to regenerate. All eight exported parts were reimported and checked for one valid solid each; all 28 component pairs were checked for positive-volume overlap. The reference is a geometrically assembled STEP, not a native mated SolidWorks assembly. It is a simplified industrial-style demonstrator, not a certified mechanical design.

## Run on Windows
Copy this entire folder to the machine with SolidWorks and OBS. Open Claude Code in this folder and submit EXECUTE_PROMPT.md. Native SolidWorks files and recordings are produced locally by that run, not included in this package. No external source was verified because web research was unavailable.

## External candidates (unverified)
- https://github.com/VoronDesign/Voron-2.4 — investigate CAD directory and motion subassemblies.
- https://github.com/prusa3d/Original-Prusa-i3 — investigate extruder CAD and original solid formats.
Before using either, verify current license coverage, pinned revision, separate solid parts, and compatible geometry; reject mesh-only assets. If only an assembly STEP is available, disclose that extracting solids is a derived dataset, not original individual part files.

## License
Original generated CAD geometry and generator are dedicated to the public domain under CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/). No third-party CAD geometry is included. No warranty.
