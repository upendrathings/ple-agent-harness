# v40 Kaggle Writeup Body Changes

Apply these exact replacements to the live Kaggle writeup body so it matches the local `writeup/kaggle_writeup_body.txt` (and `writeup_final.md`).

Word count (`wc -w`): `kaggle_writeup_body.txt` 1,979 -> 1,996; `writeup_final.md` 1,981 -> 1,998 (limit 2,000).

Changes 1-3 shorten existing wording only to stay under the 2,000-word limit; Change 4 adds the new cross-model paragraph.

## Change 1 - Shortened wording

**OLD:**
```markdown
5. **Stage 2 Scaling Traps (Audit):** Auditing `v3.4` vs `pi-opus`/`agy-gemini` uncovered a `600K`-char compaction threshold that busted Gemini 4 prompt caches at 14% of its 1M window, plus a `75`-step work cap that would halt frontier models hours early.
```

**NEW:**
```markdown
5. **Stage 2 Scaling Traps (Audit):** Auditing `v3.4` uncovered a `600K`-char compaction threshold that busted Gemini 4 prompt caches at 14% of its 1M window, plus a `75`-step work cap that would halt frontier models hours early.
```

## Change 2 - Shortened wording

**OLD:**
```markdown
   - **Selective IFC EXPRESS & Representation Gate (`v3.4 + v3.6`):** Blindly failing on all `ifcopenshell.validate(..., express_rules=True)` rules triggers false positives even on valid references (`dcsm` `canary/model.ifc` has 2 minor WHERE warnings). Instead, `v3.6` enforces zero-false-positive high-signal checks: non-empty `IfcProject.Name`, basic `ifcopenshell.validate`, unit-scale and building-overlap checks, **`IFC REPRESENTATION ERROR`** (matching every `IfcShapeRepresentation`'s `RepresentationType` to its `Items`—`CSG`/`Clipping` for `IfcBooleanResult`/`IfcCsgSolid`/`IfcBlock`, `SweptSolid` for `IfcSweptAreaSolid`, `Brep` for `IfcFacetedBrep`, `Tessellation` for `IfcTriangulatedFaceSet`/`IfcPolygonalFaceSet`, plus non-entity items), and **`IFC EMPTY GEOMETRY ERROR`** (rejecting 0-geometry stubs).
```

**NEW:**
```markdown
   - **Selective IFC EXPRESS & Representation Gate (`v3.4 + v3.6`):** Full `ifcopenshell.validate(..., express_rules=True)` flags even valid references, so `v3.6` enforces zero-false-positive high-signal checks: non-empty `IfcProject.Name`, basic `ifcopenshell.validate`, unit-scale and building-overlap checks, **`IFC REPRESENTATION ERROR`** (matching every `IfcShapeRepresentation`'s `RepresentationType` to its `Items`—`CSG`/`Clipping` for `IfcBooleanResult`/`IfcCsgSolid`/`IfcBlock`, `SweptSolid` for `IfcSweptAreaSolid`, `Brep` for `IfcFacetedBrep`, `Tessellation` for `IfcTriangulatedFaceSet`/`IfcPolygonalFaceSet`, plus non-entity items), and **`IFC EMPTY GEOMETRY ERROR`** (rejecting 0-geometry stubs).
```

## Change 3 - Shortened wording

**OLD:**
```markdown
`gemini-4-neon` Pareto-dominates `claude-opus-5-5` and `gemini-4-carbon` (25% cheaper and higher published test score, with `xhigh` reasoning and 1M context).
```

**NEW:**
```markdown
`gemini-4-neon` Pareto-dominates `claude-opus-5-5` and `gemini-4-carbon` (25% cheaper, higher published test score).
```

## Change 4 - New paragraph (insertion after the existing **Cross-Model Evidence:** paragraph)

**OLD:**
```markdown
(nothing; insert after the paragraph above)
```

**NEW:**
```markdown
**Cross-Model Evidence (non-Google, MCP):** Live `v3.9` ran MCP task `emergency-spillway-check` on `recursive/flint-v1.1:free` (OpenRouter, zero-retention): 31 calls, **77.5%** cached, memo `.docx` produced. Replay-grading it with judge `z-ai/glm-5.3:free` scored **0.2162** (8.0/37 weighted points, 8/15 criteria). Local dev score; the official judge differs.

```

