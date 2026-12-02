# QA report — V2 deck

Method: PowerPoint COM export of all 15 slides to PNG (1600x900) in `qa/v2_render/`, each viewed at presentation resolution; contact sheets `qa/contact_v2_1.png`, `qa/contact_v2_2.png`; PDF exported by PowerPoint (`decks/...V2.pdf`).

| Check | Result |
|---|---|
| Opens in PowerPoint, slide count | PASS, 15 |
| Fonts | PASS, every text shape Georgia (188 shapes); no substitution seen in renders |
| Branding, names, theme | PASS: navy/gold theme, MTI + AI Leaders marks, Ginger Gould / Shane McAnuff / Joseph Mathew on slides 1 and 15 |
| Editable text (not flattened) | PASS: all text is native text boxes; screenshots are separate pictures |
| Overlaps / clipping | Fixed in review: slide 2 title touching the logo (shortened); slide 7 and 9 pictures outside their frames; slide 10 unreadable thumbnails (replaced by real crops). Remaining nit: slide 7 right crop cuts a line at its right edge (it is a crop of the live panel) |
| Stretched images | PASS: all pictures inserted with aspect preserved |
| Stale / mislabelled data | PASS after review: V1 numbers kept only as "HISTORICAL (DATED)"; old $20 / "no cap" wording reconciled on slides 2 and 14 |
| V1 untouched | PASS: SHA-256 `762eed4e…a8` identical before and after (root copy and source/ copy) |
| Speaker notes | 14 of 15 slides (slide 15 unchanged, no notes) |
| Secrets / paths | No API key; export-panel crop omits folder paths. Screenshots of the full app contain `C:\Users\joeka\…` paths in some Export panels (slide images only use the crop) |
| Rendering | PowerPoint (Office 16) on Windows; not checked in another renderer |
