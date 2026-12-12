# Sidebar navigation (v14)

Goal: find and open any pipeline in one or two clicks, with related pages grouped under the pipeline they belong to.

```
Home
PIPELINES
  2D -> 3D Workspace  v   2D drawing -> 3D part
     Pipeline Results
  3D -> 2D Workspace      3D part -> 2D drawing
  Assembly  v
     Parts -> Assembly     parts folder + assembly drawing + BOM -> native assembly
     Assembly Design
     Weldments  v
        Weldment Pipeline Results
LIBRARY
  Projects  v
     Recent Files
  Scoring
-----------------------
Help
Settings
```

## Rules
- **A parent that is a page stays a link** (2D -> 3D Workspace, Weldments, Projects). The caret button beside it only opens or closes its children. **Assembly** is a pure group (no page of its own), so its whole row toggles.
- **The group that holds the current page opens itself** (never overwriting your saved choice). Open or closed is remembered per group (`mca.ui.sb.<group>`); Assembly is open the first time.
- **Nothing is hidden from the keyboard:** ArrowDown on a group opens it and enters the list, arrows move, Home/End jump, Escape closes it and returns focus to the toggle.
- **Collapsed icon rail (64 px):** labels become tooltips; children stay reachable as icons (split-group lists always show; the Assembly row still toggles). Phone width: off-canvas drawer.
- **Help and Settings are pinned** below a scrolling list, so they never overlap at 1366x768 even with every group open.
- Section labels (Pipelines, Library) are non-interactive; the longest label (Weldment Pipeline Results) wraps instead of clipping.

## Mapping from the old sidebar
| Old | New |
|---|---|
| Home, Workspace, 3D -> 2D | Home; **2D -> 3D Workspace** and **3D -> 2D Workspace** (renamed so the two directions read as a pair; 3D -> 2D Workspace follows the 2D -> 3D group) |
| Projects (3rd) | Library > Projects, above Scoring |
| Pipeline Results (top level) | 2D -> 3D Workspace > Pipeline Results |
| Assembly > Assembly Design, Weldments | Assembly > Assembly Design, Weldments |
| Parts -> Assembly (top level) | Assembly > Parts -> Assembly |
| Weldment Pipeline Results (top level) | Assembly > Weldments > Weldment Pipeline Results |
| Scoring, Recent Files (top level) | Library > Scoring; Library > Projects > Recent Files |
| Help, Settings | unchanged, pinned |

Routes, page ids, `data-page` / `data-mode` attributes and the `#sb-asm-btn` / `#sb-asm-list` ids are unchanged. Code: `web/index.html` (markup), `web/static/js/ui/sidebar.js` (groups), `web/static/css/shell.css` (layout). Icons are replaced by SVG at load, so carets are styled through `svg.icon-chevron-down`, not a class on the placeholder.

Tests: `tests/e2e/tests/44-sidebar-navigation.spec.ts` (order, parents, every link, persistence, keyboard, fit at 1440x900 and 1366x768, rail and phone).

## Brand line
The sidebar brand reads "Solid Flow / Universal SolidWorks Pipeline" (the old "2D->3D" no longer fits: the app now covers 2D->3D, 3D->2D, assemblies and weldments). The word lives in one place, `web/index.html` (`.sb-sub`); alternatives considered: Omni, Complete, End-to-End, Integrated.
