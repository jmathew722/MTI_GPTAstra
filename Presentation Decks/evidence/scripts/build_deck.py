"""Builds Solid_Flow_MTI_Presentation_Final_Georgia_V2.pptx from the V1 copy with PowerPoint COM (editable text, original design kept)."""
import os
import win32com.client
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
V1 = os.path.join(ROOT, "source", "Solid_Flow_MTI_Presentation_Final_Georgia (1).pptx")
V2 = os.path.join(ROOT, "decks", "Solid_Flow_MTI_Presentation_Final_Georgia_V2.pptx")
SS = os.path.join(ROOT, "screenshots")
RUN1 = "01_2D_to_3D/030d579b4384/"
RUN2 = "02_3D_to_2D/r3d_65d0d89e23a29785/"
UI = "03_UI_Changes/"
CMP = "04_Drawing_Comparisons/"


def P(rel):
    return os.path.join(SS, rel.replace("/", os.sep))


pp = win32com.client.Dispatch("PowerPoint.Application")
if os.path.exists(V2):
    os.remove(V2)
import shutil
os.makedirs(os.path.dirname(V2), exist_ok=True)
shutil.copyfile(V1, V2)
pres = pp.Presentations.Open(V2, False, False, False)


def clean(t):
    return t.replace("\r", " ").replace("\x0b", " ").strip()


def settext(s, starts, new):
    for sh in s.Shapes:
        if sh.HasTextFrame and sh.TextFrame.HasText and clean(sh.TextFrame.TextRange.Text).startswith(starts):
            sh.TextFrame.TextRange.Text = new
            return sh
    raise KeyError("slide %d: no text starting with %r" % (s.SlideIndex, starts))


def fit_picture(s, box, path, name):
    l, t, w, h = box
    iw, ih = Image.open(path).size
    sc = min(w / iw, h / ih)
    pw, ph = iw * sc, ih * sc
    pic = s.Shapes.AddPicture(path, False, True, l + (w - pw) / 2, t + (h - ph) / 2, pw, ph)
    pic.Name = name
    return pic


def pics(s):
    return sorted([sh for sh in s.Shapes if sh.Type == 13 and sh.Top > 100], key=lambda x: x.Left)


def replace_pic(s, old, path, name, box=None):
    box = box or (old.Left, old.Top, old.Width, old.Height)
    old.Delete()
    return fit_picture(s, box, path, name)


def notes(s, text):
    for ph in s.NotesPage.Shapes.Placeholders:
        if ph.PlaceholderFormat.Type == 2:
            ph.TextFrame.TextRange.Text = text
            return
    raise KeyError('no notes body on slide %d' % s.SlideIndex)


O = {k: pres.Slides(k).SlideID for k in range(1, 12)}


def S(i):
    return [x for x in pres.Slides if x.SlideID == i][0]


def dup_of(k):
    return pres.Slides(S(O[k]).SlideIndex).Duplicate()(1).SlideID


D_SETUP, D_REV, D_CMP, D_WELD = dup_of(6), dup_of(6), dup_of(6), dup_of(6)

# ---------------------------------------------------------------- 1 title
s = S(O[1])
settext(s, "MTI 2D", "MTI 2D ↔ 3D SOLIDWORKS PIPELINE")
settext(s, "PROJECT UI PRESENTATION", "PROJECT UI PRESENTATION · V2")
notes(s, "V2, Dec 2 2026. The title covers both directions because 3D to 2D runs end to end in the UI (it ends 'review required', see slide 12). Evidence: Presentation Decks/Demo_Run_Report.md")

# ---------------------------------------------------------------- 2 architecture
s = S(O[2])
settext(s, "From drawing to verified", "Drawing to verified geometry, and back")
settext(s, "A common Feature IR", "Forward: one Feature IR drives the CadQuery reference and the native SolidWorks build. Reverse: SLDPRT + matched reference PDF → SLDDRW + PDF, compared and gated for review.")
settext(s, "$20 default API spending", "Hard API budget cap (default $20) checked before every paid call")
settext(s, "Editable .SLDPRT", "SLDPRT + STL; 3D→2D adds SLDDRW + PDF + comparison report")
notes(s, "Model: gpt-6-astra (config/models.json, pinned; OpenAI only). Budget: API_BUDGET_USD default 20, ledger ~/.mti-2d-3d/budget_ledger.jsonl, checked before each paid call (pipeline/budget.py). Forward stages as shown by the live UI: Extraction, Resolution, Build Plan, Generation, Verification. Reverse: 10 stages (slide 10).")

# ---------------------------------------------------------------- 3 live 2D->3D
s = S(O[3])
settext(s, "IN PROGRESS", "LIVE RUN · DEC 2, 2026")
settext(s, "Live workspace", "Live workspace | A001151E")
settext(s, "Stages", "Real run through the UI: Generation stage, CadQuery pre-validated preview, native deliverables not yet produced.")
pc = pics(s)[0]
f20 = P(RUN1 + "_raw_progress_all/03_2d3d_running_20.png")
replace_pic(s, pc, f20 if os.path.exists(f20) else P(RUN1 + "03_2d3d_running_20.png"), "live_run_frame", (42, 118, 886, 350))
settext(s, "Status captured", "Run 030d579b4384 · 80 s into a 129 s run · F002 hole built (2 of 7 features) · CadQuery pre-validated · SLDPRT / STL not yet produced")
notes(s, "Evidence: screenshots/01_2D_to_3D/030d579b4384/ (frames every ~4 s). Extraction reused from the cached 2026-11-15 extraction; the planner call was fresh ($0.2394). Replaces the old 2N2664IE screenshot.")

# ---------------------------------------------------------------- 4 results
s = S(O[4])
settext(s, "WHAT CHANGED", "MEASURED DEMO + DATED HISTORY")
settext(s, "Progress and measured", "Measured demo results, and dated history")
settext(s, "Feature completeness,", "Dec 2 numbers come from one simple part run live. They are not a benchmark. Historical items keep their original dates.")
settext(s, "36 / 36", "2:09")
settext(s, "AUDIT PDF PARTS", "2D→3D RUNTIME")
settext(s, "Built and verified", "A001151E · Dec 2 · run 030d579b4384")
settext(s, "0.9980", "93.2")
settext(s, "2N2664 MODEL IoU", "FIDELITY SCORE")
settext(s, "After D8 edge rule", "Excellent · STL volume within 0.06%")
settext(s, "145 / 145", "$0.24 + $0.25")
settext(s, "DEFINED SKETCHES", "API COST, BOTH RUNS")
settext(s, "37 rebuilt audit parts", "2D→3D $0.2394 · 3D→2D $0.2479")
settext(s, "1,018", "15 / 20")
settext(s, "TESTS PASSING", "3D→2D DIMS MATCHED")
settext(s, "66 skipped", "Review required · coverage 63.3%")
settext(s, "BEFORE", "TEST SUITES · DEC 2")
settext(s, "Feature completion", "Python suite (pass / skip)")
settext(s, "10 / 26", "1,776 / 68")
settext(s, "22 / 26", "0 fail")
settext(s, "Unresolved features", "UI server tests")
settext(s, "36", "181 pass")
settext(s, "16", "0 fail")
settext(s, "Fractional plate IoU", "Weldment live run score")
settext(s, "0.9865", "95 / 100")
settext(s, "1.0000", "$0.00")
settext(s, "Audit reference agreement", "Weld frame, 5 members")
settext(s, "Not measured", "SolidWorks")
settext(s, "23 / 28", "STL verified")
settext(s, "FOUR IMPROVEMENTS", "HISTORICAL (DATED)")
settext(s, "One Feature IR", "36/36 audit parts built · Oct 28")
settext(s, "MTI conventions", "2N2664 IoU 0.9980 · Nov 2")
settext(s, "Drawing markups", "145/145 sketches defined · Nov 5")
settext(s, "Solid Flow UI", "1,018 tests passing · Nov 2")
settext(s, "Source: STATE.md", "Dec 2: live UI + Demo_Run_Report.md (one part, not a benchmark). Historical: STATE.md dated records through Nov 5, not re-run.")
notes(s, "NEW (Dec 2, measured): 2D->3D A001151E run 030d579b4384: 2 min 09 s, fidelity 93.2, planner cost $0.2394 (extraction reused from cache), STL volume 11.434 in3 vs SolidWorks 11.4268 in3 (0.06%), bbox 82.55 x 38.10 x 69.85 mm = 3.25 x 1.5 x 2.75 in. 3D->2D job r3d_65d0d89e23a29785: 5 min 34 s, API $0.2479, 15 of 20 characteristics matched (63.3% coverage diagnostic), 23 open review items, status review required. Weldment live run w-69705b71-001: 1 min 12 s, score 95/100 (91% of criteria evaluated, 4 joint weld checks unknown), API $0.00 (plan file). Tests: pipeline 1776 passed/68 skipped/0 failed; UI server 181 passed. HISTORICAL items are the V1 values with their original dates; they were not re-measured.")

# ---------------------------------------------------------------- 5 home + projects
s = S(O[5])
settext(s, "Solid Flow | Home", "Solid Flow | Home and Projects")
settext(s, "A clear starting point", "Current build: Home with the v8 branding and full navigation (now incl. Weldments); Projects with grades, previews and newest-first order.")
pl = pics(s)
replace_pic(s, pl[0], P("00_home/01_home_full.png"), "home_current", (32, 165, 426, 252))
replace_pic(s, pl[1], P(UI + "10_ui_projects.png"), "projects_current", (500, 165, 426, 252))
settext(s, "Upload PDF / PNG", "Upload PDF / PNG / DWG / DXF · create model · batch upload")
settext(s, "Part list", "Part list · grade, material, files · open results")
notes(s, "Evidence: 00_home/01_home_full.png, 03_UI_Changes/10_ui_projects.png (Dec 2, ImprovementsV9 build). Run demo exists on Home only.")

# ---------------------------------------------------------------- 6 completed 2D->3D
s = S(O[6])
settext(s, "LIVE MODEL", "LIVE MODEL + EXPORT")
settext(s, "Workspace |", "Workspace | Completed, verification passed")
settext(s, "A040691E", "A001151E: input drawing, native-built STL, stage tracker (100%, 2:09), fidelity score and API cost in one workspace.")
replace_pic(s, pics(s)[0], P(RUN1 + "04_2d3d_complete_hero.png"), "complete_hero", (40, 118, 880, 356))
settext(s, "Completed with Engineering", "Run 030d579b4384 · SLDPRT + STL built by SolidWorks 2025 · material not verified: title block says 1018 steel, not matched to the MTI catalog (no substitution)")
notes(s, "Native part FINAL_OUTPUTs/A001151E/115C_ir.SLDPRT (116,177 bytes; the UI download is byte-identical). STL 82.55 x 38.10 x 69.85 mm, 1,806 triangles, finite, volume 11.434 in3 vs SolidWorks 11.4268 in3. Evidence: evidence/demo_artifacts/fwd_A001151E.")

# ---------------------------------------------------------------- 7 scoring
s = S(O[7])
settext(s, "SCORING + ENGINEERING", "SCORING + MODEL CHECK")
settext(s, "Pipeline Results | Scoring", "Pipeline Results | Model check and fidelity")
settext(s, "Each run exposes", "Model check reads the real SolidWorks part: units, volume, bounding box, features built.")
pl = pics(s)
replace_pic(s, pl[0], P(RUN1 + "05_2d3d_results_model_check.png"), "model_check", (35, 123, 548, 325))
replace_pic(s, pl[1], os.path.join(ROOT, "evidence", "deck_assets", "s7_scoring_rubric_crop.png"), "scoring_rubric", (625, 122, 309, 325))
settext(s, "Geometry will be scored", "Fidelity 93.2 (Excellent) · 4 high items flagged: hole depths vs drawing (H002 1.014 in vs 1.12 in) · no signed answer key, so no benchmark score is claimed")
notes(s, "Evidence: 05_2d3d_results_model_check.png (Part 115 C, inch, volume 11.426806, bbox 3.25 x 2.75 x 1.5, F001-F007 built) and 05_2d3d_results_scoring_rubric.png. The rubric flags 4 high / 1 low items for this part (H002 depth 1.014 vs 1.12 in, H003 2.312 vs 2.38 in): the model differs from the drawing in hole depths even though the score is 93.2. MTI practices stay advisory. Fidelity score = Extraction-to-Model Fidelity rubric (docs/scoring/scoring-rubric-emf.md), not the MTI benchmark.")

# ---------------------------------------------------------------- 8 engineering markup
s = S(O[8])
settext(s, "Warnings are mapped", "Warnings link back to their source callouts; unlocated flags stay visible. The Dec 2 demo part raised none that could be located.")
replace_pic(s, pics(s)[0], P(UI + "10_ui_engineering_markup_A001921E.png"), "flags_A001921E", (45, 114, 870, 366))
settext(s, "Example A001921E", "Example A001921E (Nov 25 run, opened live Dec 2): Hole Wizard warnings with Expected / Actual / Consequence; two info items unlocated. Not the demo part.")
notes(s, "Brief: if the demo part has no flags, use a clearly dated real example. A001151E: engineering_markup.json status not_needed, 0 findings. The drawer still shows '3 medium' build-plan notes with empty bodies for A001151E: an observed UI defect listed on the limits slide.")

# ---------------------------------------------------------------- 9 controls / cost / export
s = S(O[9])
settext(s, "OPERATOR WORKFLOW", "NEW THIS WEEK · CONTROLS, COST, EXPORT")
settext(s, "Pipeline controls", "Runtime & cost, materials and exports")
settext(s, "Controls reflect", "Actual API cost comes from token usage; material prices are gone; exports download the real files.")
pl = pics(s)
replace_pic(s, pl[0], os.path.join(ROOT, "evidence", "deck_assets", "s9_runtime_cost_crop.png"), "runtime_cost", (48, 192, 235, 235))
replace_pic(s, pl[1], P(UI + "10_ui_export_panel_crop.png"), "export_panel", (345, 190, 240, 250))
settext(s, "RUN PIPELINE", "RUNTIME + COST")
settext(s, "Fresh extraction", "Actual $0.2394 from 16,970 in / 1,393 out tokens.")
settext(s, "SLDPRT / STL / VBA", "Downloaded SLDPRT matches the file on disk byte for byte.")
settext(s, "ENGINEERING ASSURANCE", "ALSO NEW THIS WEEK")
settext(s, "Stage tracker reflects", "Weldments + Weldment Results tabs")
settext(s, "CadQuery previews", "MTI material library (139 materials) in the selector")
settext(s, "Verify before export", "Material price estimates removed; API cost kept")
settext(s, "Review flagged", "3D→2D reference match and export gating")
settext(s, "Corrections are", "Fidelity score chip, 0–100 grading colours")
notes(s, "Evidence: 10_ui_runtime_cost_after.png, 10_ui_export_panel.png, 10_ui_export_after_download.png (hashes in the manifest). Ledger row 2026-12-02T07:26:05Z planner A001151E 16,970 in / 1,393 out / $0.23935. Full 7-day list: evidence/UI_Changes_Last_7_Days.md. The export panel crop omits the folder paths.")

# ---------------------------------------------------------------- new: 3D->2D setup
s = S(D_SETUP)
settext(s, "LIVE MODEL", "NEW · 3D → 2D SETUP")
settext(s, "Workspace |", "3D → 2D | Setup and reference match")
settext(s, "A040691E", "Import a native SLDPRT, pick a template, and let the app find the matching reference drawing (confidence and reason shown).")
replace_pic(s, pics(s)[0], os.path.join(ROOT, "evidence", "deck_assets", "s10_setup_composite.png"), "setup_composite", (40, 118, 880, 356))
settext(s, "Completed with Engineering", "Left: ANSI B template (validated in SolidWorks) · Middle: Match reference, auto-matched at 95% (SHA-256 equals the forward-run input) · Right: Run, estimate, export gated as draft")
notes(s, "Composite of three real crops of the setup rail (template card and reference match captured before the run, export gating after it) from job r3d_65d0d89e23a29785. The pre-run captures show an older failed Nov 27 job above the rail; that area is cropped out; files in evidence/deck_assets and screenshots/02_3D_to_2D. Native part: FINAL_OUTPUTs/A001151E/115C_ir.SLDPRT, the output of demo 1 (a round trip, not an independent part). Reference: data/inputs/simple_parts/A001151E.PDF, matched by file hash, mode Match reference (reference-assisted, not model-only). The UI labels the matched file 'A001171E.PDF' while its SHA-256 equals A001151E.PDF: a labelling defect.")

# ---------------------------------------------------------------- new: 3D->2D result
s = S(D_REV)
settext(s, "LIVE MODEL", "NEW · 3D → 2D RESULT")
settext(s, "Workspace |", "Workspace | Drawing generated, review required")
settext(s, "A040691E", "115C_ir.sldprt: 10 stages in 5 min 34 s; SLDDRW + PDF generated and gated as a draft for engineering review.")
replace_pic(s, pics(s)[0], P(RUN2 + "08_3d2d_complete_full.png"), "rev_complete", (40, 118, 880, 356))
settext(s, "Completed with Engineering", "Job r3d_65d0d89e23a29785 · API $0.2479 · coverage 63.3% · 23 open review items · status: review required (not verified)")
notes(s, "SLDDRW reopened by the pipeline (reopen_check.json: opened, 3 views, 15 dimensions, scale 1:1, 1 sheet, no errors); PDF 22 x 17 in, 1 page, vector. UI downloads of SLDDRW (95,387 B) and PDF (47,229 B) match the job output. The drawing shows the SolidWorks Educational Product mark of the licence in use.")

# ---------------------------------------------------------------- new: fidelity comparison
s = S(D_CMP)
settext(s, "LIVE MODEL", "NEW · DRAWING FIDELITY")
settext(s, "Workspace |", "Reference vs generated drawing")
settext(s, "A040691E", "Left: original A001151E reference. Right: generated SLDDRW exported to PDF. Same sheet, scale 1:1.")
replace_pic(s, pics(s)[0], os.path.join(ROOT, "evidence", "deck_assets", "s12_compare.png"), "compare_img", (40, 118, 880, 356))
settext(s, "Completed with Engineering", "15 of 20 matched · .50 printed vs 0.4375 modelled (shown, not overridden) · ±.005 tolerances kept as review items · some source dimensions not reproduced")
notes(s, "Findings (verification.json): 15/20 matched; value_differs L009 .50 vs 0.4375 in (the model, built from the extraction, differs from the printed drawing; nothing overridden); two tolerance_not_applied (+-.005) by design; hole callouts reproduced verbatim as editable notes, not associative; 3 text items low confidence; anchor deviation up to 420.7 mm vs 1.0 mm limit; source dimensions .44 / .94 / .75 are not reproduced as such. Honest reading: close, not equal; needs engineering review. Overlay and difference images: screenshots/04_Drawing_Comparisons.")

# ---------------------------------------------------------------- new: weldments
s = S(D_WELD)
settext(s, "LIVE MODEL", "NEW · WELDMENTS (INTEGRATED)")
settext(s, "Workspace |", "Weldments | Real SolidWorks run, final STL verified")
settext(s, "A040691E", "Weld frame plan (27 x 21 in, 3x3x0.25 tube, 5 members) built with the Weldments toolset, saved, reopened, exported.")
replace_pic(s, pics(s)[0], P(UI + "10_ui_weldments_complete_full.png"), "weld_complete", (40, 118, 880, 356))
settext(s, "Completed with Engineering", "Run w-69705b71-001 · 1 m 12 s · score 95/100 · API $0.00 (plan file) · welds recorded, not modeled · weld-size checks unknown")
notes(s, "Integrated and working in the running app (Weldments + Weldment Pipeline Results, ten results tabs, revisioned corrections). Limits: the input was a hand-authored plan, not a drawing; extraction of a real weldment drawing was not run; tube shapes limited to square/rectangular ANSI inch; welds not modelled in CAD/STL; native output is one part file, no assembly. Material not assigned (A500 steel not in MTI catalog).")

# ---------------------------------------------------------------- limits (orig 10)
s = S(O[10])
settext(s, "Consolidated engineering", "Observed Dec 2, 2026 on one simple part; engineering review still required.")
settext(s, "Drawing is ground truth", "Drawing is ground truth; conflicts are shown, never overridden")
settext(s, "A feature must change", "Native files saved, reopened and read back; STL from the saved part")
settext(s, "Origin, Top plane", "Reverse export is gated: Draft, review required")
settext(s, "Noisy scan SB11488", "3D→2D never reached 'verified': 63.3% coverage, 23 open items")
settext(s, "Some features need", "Section/detail views not rebuilt; welds not modeled; one material per part")
settext(s, "Prohibited loft", "Prohibited loft / sweep / shell / draft / modeled threads stay excluded")
settext(s, "Run ledger records", "Demo spend $0.2394 + $0.2479; ledger total $2.02 of the $20 cap")
settext(s, "Latest logged a cap", "Hard cap checked before each paid call; rates dated 2026-11-27")
settext(s, "36 logged engineering", "Weldment live run $0.00; real weldment drawing extraction not yet run")
settext(s, "STATE.md record through", "Dec 2 values measured live on one part (not a benchmark). Observed UI defects are listed in the run report.")
notes(s, "Reconciled old language: V1 said the $20 cap and 'no cap on price'. Current config: API_BUDGET_USD default 20 is a hard cap across all runs on the machine, checked BEFORE each paid call; unpriced models are charged at the highest listed rate. Remaining limits: SW 2025 API has no body-material setter; GD&T/diameter glyphs not printed by the export font; fillets/chamfers left for review in reverse; weldment tube shapes limited; UI defects: empty engineering-flag bodies for A001151E, wrong filename label on the matched reference, stale run-selector label in Weldments.")

# ---------------------------------------------------------------- order + page numbers
order = [O[1], O[2], O[3], O[4], O[5], O[6], O[7], O[8], O[9], D_SETUP, D_REV, D_CMP, D_WELD, O[10], O[11]]
for pos, sid in enumerate(order, 1):
    S(sid).MoveTo(pos)
for s in pres.Slides:
    for sh in s.Shapes:
        if sh.HasTextFrame and abs(sh.Left - 901) < 3 and abs(sh.Top - 514) < 3:
            sh.TextFrame.TextRange.Text = str(s.SlideIndex)
pres.Save()
print("slides", pres.Slides.Count)
pres.Close()
