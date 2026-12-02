"""Staged extraction and planning for large multi-body parts.

Spec: docs/superpowers/specs/2026-11-09-large-weldment-planning-design.md

triage (route a drawing, $0) -> tiles (one image per view, $0) -> per-tile extraction + merge
-> skeleton plan (members only) -> zone plans (machining per view) -> cohesion validator
(one coherent part, $0) -> the usual CadQuery reference and SolidWorks build.
"""
