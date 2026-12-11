# SolidFlow — solid-part assembly and OBS demonstration

## Mission
Build a native SolidWorks SLDASM from the eight standalone STEP solids in Input_Parts. Do not import Reference/Reference_Assembly.step as the solution. This is a local Windows SolidWorks/OBS execution task. Never claim success without reopening the saved assembly and checking the video.

## Phase 0 — environment and source audit
- Locate installed SolidWorks, COM API, default part/assembly templates, OBS Studio and OBS WebSocket 5 (normally port 4455). Use an existing local password via environment variable OBS_PASSWORD; never print it. Do not install software or change user settings without approval. Use a separate OBS scene/profile where available. Abort recording phase if no supported capture path; preserve CAD results.
- Keep Input_Parts immutable; hash inputs. Record CAD version, units, paths, API capabilities and source/license in Output/Run_Log.json. Original benchmark is CC0; external replacements require separately verified licenses and individual B-rep solids (no STL or mesh-only assets).
- Create Output/Parts, Output/Assembly, Output/Recording, Output/Screenshots, Output/QA. Use a unique run folder if Output already contains results.

## Phase 1 — import and geometry inspection
- Import each STEP independently as a native SLDPRT using the installed SolidWorks API or macro; disable external 3D Interconnect links only through supported options when needed; preserve original inputs. Save and reopen each native part, confirm exactly one valid solid body and compare its volume with the manifest (mm^3 converted to m^3: 1e-9). Capture errors/warnings. Do not replace solids with approximations.
- Enumerate faces through IBody2/IFace2/ISurface, record cylinder axis/radius, planar face normal/position, face area, bounding boxes and persistent references. Identify bore cylinders and annular seating faces by geometry, not unstable face index or filename alone. Export Geometry_Inventory.json. Generate a proposed mate graph and assembly sequence before inserting anything. Reference verification.json is a test oracle, not an input to geometric inference; compare after the plan is made.

## Phase 2 — OBS setup BEFORE assembly
- Start OBS and connect using obsws-python or equivalent WebSocket v5 client. Create or select a dedicated scene with SolidWorks Window Capture, confirm actual live preview; no desktop capture, credentials, or unrelated windows. Set 1920x1080 and 30 fps if available in a dedicated profile; record MKV to Output/Recording (avoid overwriting). If window capture is black, diagnose capture method/GPU before proceeding. Keep SolidWorks visible and maximized throughout. StartRecord; verify GetRecordStatus outputActive. Log recording start and each assembly event. Do not begin inserting parts until recording confirmed; if unavailable, flag recording failure explicitly and do CAD only.

## Phase 3 — native assembly
Use supported SolidWorks COM interfaces (Python pywin32, C# or VBA). Inspect installed type library/API help for signatures; do not invent API calls. Use NewDocument with assembly template, AddComponent5 or supported equivalent, component transforms and assembly-context entity selection, AddMate5 or installed equivalent. Use SI metres for API positions. Check returned status codes and rebuild after each operation. Use component-context corresponding entities and persistent references; clear selections between mates. Fixed base only, all other components floating with actual mates; do not fix all parts or fake mates with transforms. Concentric mating must allow unequal radii for clearance fits. Use signed face offsets or flip alignment as needed, and inspect actual solved transforms. Use a concentric mate plus coincident planar seat mate for each non-base part; optionally lock rotation only where physically justified; free rotation of shaft is intended. A concentric mate may leave rotational freedom; report it rather than declaring fully constrained.

Insertion order and nominal mate intent:
1. Housing fixed at origin. Bore axis Z, body spans z=0..40 mm.
2. Lower bushing: OD 29.9 mm to housing bore 30 mm; flange upper face seats on housing bottom face z=0.
3. Upper bushing: same bore alignment; flange underside seats on housing top face z=40.
4. Shaft: diameter 20 mm to bushing bore 20.1 mm; axial location using distance mate between shaft end and housing bottom (15 mm below); keep rotation free.
5. Lower washer: bore to shaft; upper face seats on lower bushing flange z=-3.
6. Upper washer: bore to shaft; lower face seats on upper bushing flange z=43.
7. Lower collar: bore to shaft; upper annular face seats on lower washer z=-5.
8. Upper collar: bore to shaft; lower annular face seats on upper washer z=45.

For each step: insert component in a visibly separated pose, zoom to fit, hold 1–2 seconds, apply mates, rebuild, capture result and show isometric. If appropriate use a simple preview animation of approach before committing mates; no misleading edit cuts. Do not drag mated components into impossible positions. Save incrementally. Record mate names, types, geometry references, solver status, transform, screenshots and timing. If inference ambiguous, record ranked candidates and use specified seat/axis intent only as explicit fallback. Do not silently suppress failed mates.

## Phase 4 — QA and output
- Save Output/Assembly/Flanged_Shaft_Support.SLDASM referencing Output/Parts; reopen and rebuild with all eight resolved components. Verify eight component instances, one fixed housing, expected mate graph, no dangling/suppressed/error mates, axis alignment, axial dimensions and all pairwise interferences. Use supported SolidWorks interference detection or exact B-rep intersection; report contact separately. Compare solved positions against Reference/verification.json after inference. Tolerances: 0.02 mm axial error, 0.02 mm coaxial offset, 0.05 degrees axis angular deviation, 0.001 mm^3 positive intersection threshold. Report any intentional clearance and remaining DOF; shaft rotation should remain possible. The collars are simplified demonstration rings, not functional locking hardware or a certified design.
- Export assembled STEP; save final isometric and exploded-view screenshots (exploded state optional, return to assembled state), mate tree screenshot and QA report. Keep full model in view. Hold final isometric for 5 seconds. StopRecord in finally if started by this run; use returned outputPath and verify file exists, nonzero duration, video stream and first/last frames using ffprobe/ffmpeg if installed. Remux to MP4 if available, retain original MKV. Never fabricate video or screenshots. Restore prior OBS scene if changed; do not stop unrelated recording.
- Output README with paths, PASS/FAIL for each acceptance criterion, runtime, errors and unresolved work. If CAD or OBS missing, report exact blocker. No claims of successful execution without evidence.
