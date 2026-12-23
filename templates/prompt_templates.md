# Prompt templates (asset-level, structure-locked)

Use these templates only when a case asks for a *newly illustrated asset* and the runtime
declares an image tool in `environment/resources.yaml`. The figure itself is still composed
by the vector renderer; the model is asked for one asset symbol, never for the whole panel.
That keeps the structural invariants out of the model's control.

## 0. Hard constraints (prepend to every prompt, never edit)

```
[HARD CONSTRAINTS]
Style: schematic / diagram illustration. Line art plus flat colour fills.
Forbidden: photorealism, 3D render look, photographic texture, gradients, shadows,
           drop shadows, bokeh, text, letters, numbers, logos, watermarks, human faces.
Palette: use only these HEX values: {{palette_primary}}, {{palette_accent}},
         {{palette_node_fill}}, {{palette_ink}}. No other hue.
Line: stroke width {{stroke_width_node}} px at 24x24 symbol scale, round joins,
      {{corner_radius_px}} px corner radius.
Background: transparent or pure {{palette_background}}; no scenery.
Output: single object, centred, 1:1, 1024x1024, no border, no label band.
[END HARD CONSTRAINTS]
```

## 1. cell

```
Subject: one {{cell_type}} cell, viewed in section.
Shape: round body with a single off-centre nucleus, both outlined at {{stroke_width_node}} px.
Scientific cues to keep: {{morphology_cues}}.
Must not add: organelles that are not listed, mitotic figures, stain gradients.
Anatomy guard: the silhouette must stay a single closed contour so it reads at 18 px.
```

## 2. cell_cluster

```
Subject: a cluster of {{cell_count}} {{cell_type}} cells packed into one block.
Shape: overlapping round contours with visible separation lines, no perspective.
Must not: draw individual nuclei larger than 30% of the cluster height.
```

## 3. molecule

```
Subject: schematic of {{molecule_name}} as a {{ring_or_chain}} glyph.
Shape: {{ring_count}} fused hexagons with a single bond line, no atom labels.
Must not: write the molecular formula, add electron clouds, shade the rings.
```

## 4. tissue

```
Subject: a tissue block cross-section with {{layer_count}} layers.
Shape: rounded rectangle with {{layer_count}} horizontal layer separators.
Must not: add texture noise, vessels or cells inside the layers.
```

## 5. device

```
Subject: front view of a {{device_name}} instrument.
Shape: rounded rectangle body with one inset screen rectangle, no buttons, no cables.
Must not: draw perspective, reflections, brand marks.
```

## 6. process

```
Subject: a process step token: rounded block with a single arrow tip on the right edge.
Shape: block plus one triangular tip, nothing inside the block.
```

## 6.1 Runtime delivery contract (Agent-native image tool)

When the executing Agent holds a native image tool declared in `resources.yaml`
(`mode=agent_tool`), call that tool directly with the asset-level prompt above:

1. Generate one PNG per newly illustrated or unified asset (one generation plus at
   most one correction). Save it as
   `/app/work/model_assets/<figure_id>/<asset_id>.png`, or declare it in
   `/app/work/model_assets/manifest.json` with `figure_id`, `asset_id`, `png`,
   optional `sha256`, `tool` and `call_index`.
2. Record `tool`, `call_index`, `saved_path` and `sha256` in `model_calls.json`
   (the runner also registers and validates discovered assets).
3. Run `python run_case.py --case /input/case.json --out /app/output --mode model
   --model-assets /app/work/model_assets`. The runner embeds each accepted PNG as
   one `<image href="assets/model/...">` asset slot while node rectangles, arrow
   paths and text stay independent editable vector elements. Missing, invalid or
   hash-mismatched assets fall back to the deterministic vector renderer with
   `limits`; never ship a rejected asset as delivered.

## 7. Retry and fallback policy

1. First attempt: template + hard constraints + the case's own `role` text from `asset_map.json`.
2. Verify: object count 1, palette colours only, no text detected, silhouette closed.
3. One correction attempt allowed, quoting the failed check verbatim
   (e.g. "remove the letters 'ATP' from the lower right").
4. Still failing: discard the model asset, keep the vector symbol from `assets/symbols.json`,
   and write `limits: ["asset_from_model_rejected:<asset_id>"]`. Never ship an asset that
   breaks the palette or the schematic style, and never describe a rejected asset as delivered.
## 8. result.json shape

```json
{
  "case_id": "<case.json case_id>",
  "skill": "figure-series-style",
  "backend": "vector",
  "figures": [{"figure_id": "fig_1", "svg": "...svg", "png": "...png", "svg_sha256": "...", "png_sha256": "..."}],
  "dimensions": {"objects_and_assets": {}, "style_consistency": {}, "structure_preserved": {}, "delivery_compliance": {}},
  "limits": [],
  "failures": []
}
```

