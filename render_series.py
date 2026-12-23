#!/usr/bin/env python3
"""Freeze a case into invariants / asset_map / style, then render every figure.

Usage:
    python render_series.py --case case.json --out out/ [--mode auto|vector|model]
                           [--palette-variant color|gray|cvd] [--seed 7]
                           [--resources environment/resources.yaml]
                           [--freeze out/frozen] [--frozen old/frozen]

Exit codes:
    0  every figure written (PNG preview may be listed as a limit)
    2  case file rejected by the spec validator
    4  model backend requested, unavailable, and fallback disabled
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import struct
import sys

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

from lib import capabilities, layout_engine, model_adapter, png_writer, spec, svg_writer  # noqa: E402


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


STRUCTURE_SIGNATURE_SCHEMA = "3.0"


def _norm_number(value):
    """Integral floats become ints so signatures stay readable and stable."""
    if isinstance(value, float) and value == int(value):
        return int(value)
    return value


def _panel_label_map(probe):
    """Panel letter written by the renderer (`<text class="panel-label">a)</text>`)."""
    labels = {}
    for item in probe.get("texts") or []:
        if "panel-label" in (item.get("cls") or []) and item.get("panel_id"):
            content = (item.get("content") or "").strip()
            if content.endswith(")"):
                content = content[:-1]
            labels[item["panel_id"]] = content
    return labels


def _node_slot_center(node):
    """Slot centre of a node box, read back from the written SVG.

    The renderer writes `data-cx`/`data-cy` on the node rect; they are the
    text-independent slot coordinates.  A generator that does not emit them is
    measured from the drawn box instead (the centre of a box moves only when the
    box is re-placed, not when its label re-wraps).
    """
    if node.get("slot_cx") is not None and node.get("slot_cy") is not None:
        return [_norm_number(round(float(node["slot_cx"]), 2)), _norm_number(round(float(node["slot_cy"]), 2))]
    cx = round(float(node.get("x") or 0.0) + float(node.get("w") or 0.0) / 2.0, 2)
    cy = round(float(node.get("y") or 0.0) + float(node.get("h") or 0.0) / 2.0, 2)
    return [_norm_number(cx), _norm_number(cy)]


def _structure_geometry_from_probe(probe, orientation_hint=None):
    """Structural geometry that `_layout_signature()` hashes (schema 3.0).

    Read back from the written SVG so the vector path and the model path are
    measured by the same probe.  Text-independent by construction:

    * canvas: width, height, orientation;
    * panels: ordered panel boxes (position, size, order, panel letter);
    * nodes: node id -> panel id + slot centre (never the box size, which
      follows the wrapped label);
    * arrows: data from/to/relation, the two slot centres they connect, stroke
      width and vertex count (the drawn endpoints sit on box borders that move
      with the label, so they are deliberately excluded).

    Object binding (node id -> object_id) is recorded separately and never
    decides pass/fail.  Text-layer metrics go to `text_metrics_signature`.
    """
    root = probe.get("root") or {}
    panel_labels = _panel_label_map(probe)
    panels = []
    for panel in probe.get("panels") or []:
        panel_id = panel.get("panel_id")
        panels.append(
            {
                "panel_id": panel_id,
                "order": panel.get("order"),
                "panel_label": panel_labels.get(panel_id),
                "x": _norm_number(panel.get("x")),
                "y": _norm_number(panel.get("y")),
                "w": _norm_number(panel.get("w")),
                "h": _norm_number(panel.get("h")),
            }
        )
    panels.sort(key=lambda item: (item["order"] is None, item["order"], item["panel_id"] or ""))
    nodes = {}
    centers = {}
    for node in probe.get("nodes") or []:
        node_id = node.get("node_id")
        center = _node_slot_center(node)
        centers[node_id] = center
        nodes[node_id] = {"panel_id": node.get("panel_id"), "center": center}
    arrows = []
    for arrow in probe.get("arrows") or []:
        arrows.append(
            {
                "data": {
                    "from": arrow.get("from"),
                    "to": arrow.get("to"),
                    "relation": arrow.get("relation"),
                },
                "points": [centers.get(arrow.get("from")), centers.get(arrow.get("to"))],
                "stroke_width": _norm_number(arrow.get("stroke_width")),
                "vertices": arrow.get("vertices"),
            }
        )
    return {
        "schema": STRUCTURE_SIGNATURE_SCHEMA,
        "canvas": {
            "width_px": _norm_number(root.get("width")),
            "height_px": _norm_number(root.get("height")),
            "orientation": root.get("orientation") or orientation_hint,
        },
        "panels": panels,
        "nodes": {key: nodes[key] for key in sorted(nodes)},
        "arrows": arrows,
    }


def _signature_of(geometry):
    return sha256_text(json.dumps(geometry, ensure_ascii=False, sort_keys=True))


def _layout_signature_from_probe(probe, orientation_hint=None):
    return _signature_of(_structure_geometry_from_probe(probe, orientation_hint))


def _object_binding_from_probe(probe):
    """node id -> panel_id / object_id, the semantic binding of each slot."""
    rows = sorted((probe.get("nodes") or []), key=lambda item: str(item.get("node_id")))
    return {
        node.get("node_id"): {
            "panel_id": node.get("panel_id"),
            "object_id": node.get("object_id"),
        }
        for node in rows
    }


def _text_metrics_from_probe(probe):
    """Informational text-layer facts read back from the written SVG.

    Box size, resolved font size and line count change whenever a label is
    re-worded; the digest never decides pass/fail.
    """
    lines_by_node = {}
    for item in probe.get("texts") or []:
        if "label" in (item.get("cls") or []) and item.get("node_id"):
            lines_by_node.setdefault(item["node_id"], []).append(item.get("content") or "")
    fonts_by_node = probe.get("label_fonts") or {}
    nodes = {}
    for node in sorted((probe.get("nodes") or []), key=lambda item: str(item.get("node_id"))):
        node_id = node.get("node_id")
        sizes = [entry.get("size") for entry in fonts_by_node.get(node_id) or [] if entry.get("size")]
        lines = lines_by_node.get(node_id) or []
        nodes[node_id] = {
            "box": {
                "x": _norm_number(node.get("x")),
                "y": _norm_number(node.get("y")),
                "w": _norm_number(node.get("w")),
                "h": _norm_number(node.get("h")),
            },
            "font_size_px": _norm_number(min(sizes)) if sizes else None,
            "lines": lines,
            "line_count": len(lines),
        }
    drawn_arrows = [
        {
            "data": {"from": arrow.get("from"), "to": arrow.get("to"), "relation": arrow.get("relation")},
            "points": arrow.get("points"),
            "stroke_width": _norm_number(arrow.get("stroke_width")),
        }
        for arrow in probe.get("arrows") or []
    ]
    return {"nodes": nodes, "drawn_arrows": drawn_arrows}


def _text_metrics_signature_from_probe(probe):
    return _signature_of(_text_metrics_from_probe(probe))


def _style_facts_from_probe(probe):
    """Observable style facts of one written figure: colours, fonts, widths, objects."""
    object_counts = {}
    for node in probe.get("nodes") or []:
        object_id = node.get("object_id")
        object_counts[object_id] = object_counts.get(object_id, 0) + 1
    return {
        "fills": sorted(probe.get("fills") or []),
        "strokes": sorted(probe.get("strokes") or []),
        "stroke_widths": sorted(probe.get("stroke_widths") or []),
        "font_families": sorted(probe.get("font_families") or []),
        "font_sizes": sorted(probe.get("font_sizes") or []),
        "object_counts": object_counts,
        "relation_set": sorted(
            [[arrow.get("from"), arrow.get("to"), arrow.get("relation")] for arrow in probe.get("arrows") or []]
        ),
        "node_count": len(probe.get("nodes") or []),
        "arrow_count": len(probe.get("arrows") or []),
    }


def _expected_object_counts(asset_map):
    """Per-figure object counts declared by the asset map occurrences."""
    expected = {}
    for entry in asset_map.get("entries") or []:
        for occurrence in entry.get("occurrences") or []:
            bucket = expected.setdefault(occurrence.get("figure_id"), {})
            object_id = entry.get("object_id")
            bucket[object_id] = bucket.get(object_id, 0) + 1
    return expected


def _figure_geometry_report(case, figure, probe):
    """Signature, binding, text metrics, style facts and asset alignment of one figure."""
    orientation = ((case.get("canvas") or {}).get("orientation")) or None
    binding = _object_binding_from_probe(probe)
    facts = _style_facts_from_probe(probe)
    return {
        "node_count": facts["node_count"],
        "arrow_count": facts["arrow_count"],
        "layout_signature": _layout_signature_from_probe(probe, orientation_hint=orientation),
        "object_binding": binding,
        "object_binding_signature": _signature_of(binding),
        "text_metrics_signature": _text_metrics_signature_from_probe(probe),
        "style_facts": facts,
    }


def _probe_facts(probe):
    panel_counts = {}
    for node in probe["nodes"]:
        panel_counts[node["panel_id"]] = panel_counts.get(node["panel_id"], 0) + 1
    objects = {}
    for node in probe["nodes"]:
        objects[node["object_id"]] = objects.get(node["object_id"], 0) + 1
    relations = sorted(
        [[arrow["from"], arrow["to"], arrow["relation"]] for arrow in probe["arrows"]]
    )
    return {
        "panel_order": [panel["panel_id"] for panel in probe["panels"]],
        "node_count": len(probe["nodes"]),
        "arrow_count": len(probe["arrows"]),
        "panel_node_counts": panel_counts,
        "relation_set": relations,
        "object_counts": objects,
    }


def _model_mismatches(case, figures_dir):
    """Generate-time probe: figures whose object/relation counts differ from invariants."""
    from lib import svg_probe

    invariants = spec.build_invariants(case)
    expected_by_id = {item["figure_id"]: item for item in invariants["figures"]}
    mismatches = {}
    for figure in case["figures"]:
        figure_id = figure["figure_id"]
        svg_path = pathlib.Path(figures_dir) / ("%s.svg" % figure_id)
        expected = expected_by_id[figure_id]
        if not svg_path.exists():
            mismatches[figure_id] = ["missing_output"]
            continue
        try:
            probe = svg_probe.probe(svg_path)
        except Exception as exc:  # malformed XML must degrade, never crash
            mismatches[figure_id] = ["malformed_svg:%s" % str(exc)[:160]]
            continue
        actual = _probe_facts(probe)
        diffs = []
        for key in (
            "panel_order",
            "node_count",
            "arrow_count",
            "panel_node_counts",
            "relation_set",
            "object_counts",
        ):
            if actual[key] != expected[key]:
                diffs.append("%s expected=%r actual=%r" % (key, expected[key], actual[key]))
        if diffs:
            mismatches[figure_id] = diffs
    return mismatches


def _update_invariants_layout(out_dir, invariants, figure_reports):
    signatures = {
        report["figure_id"]: report.get("layout_signature")
        for report in figure_reports
        if report.get("layout_signature")
    }
    text_signatures = {
        report["figure_id"]: report.get("text_metrics_signature")
        for report in figure_reports
        if report.get("text_metrics_signature")
    }
    bindings = {
        report["figure_id"]: report.get("object_binding")
        for report in figure_reports
        if report.get("object_binding")
    }
    binding_signatures = {
        report["figure_id"]: report.get("object_binding_signature")
        for report in figure_reports
        if report.get("object_binding_signature")
    }
    if not signatures:
        return invariants
    for entry in invariants.get("figures") or []:
        figure_id = entry.get("figure_id")
        signature = signatures.get(figure_id)
        if signature:
            entry["layout_signature"] = signature
        if bindings.get(figure_id):
            entry["object_binding"] = bindings[figure_id]
        if binding_signatures.get(figure_id):
            entry["object_binding_signature"] = binding_signatures[figure_id]
        if text_signatures.get(figure_id):
            # Informational only: the frozen contract never compares this value.
            entry["text_metrics_signature"] = text_signatures[figure_id]
    spec.write_json(pathlib.Path(out_dir) / "invariants.json", invariants)
    spec.write_json(pathlib.Path(out_dir) / "invariant.json", invariants)
    return invariants


def _png_sha256(path):
    path = pathlib.Path(path)
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_reports(case, figures_dir, limits):
    """Reports for figures actually written by the generator, read back from disk.

    The layout signature is read from the generator's SVG with the same probe
    as the vector path, so a model figure is checked against a frozen snapshot
    on the same structural geometry (canvas, panels, slots, arrows).  If the
    tool wrote no PNG preview the accepted SVG is rasterised onto the same
    canvas; an unreadable/malformed SVG is reported as incomplete so the caller
    degrades to the vector renderer instead of crashing.
    """
    from lib import svg_probe

    canvas = spec.canvas_of(case)
    expected_objects = _expected_object_counts(spec.build_asset_map(case, spec.load_symbols()))
    reports = []
    for figure in case["figures"]:
        figure_id = figure["figure_id"]
        svg_path = figures_dir / ("%s.svg" % figure_id)
        if not svg_path.exists():
            continue
        try:
            probe = svg_probe.probe(svg_path)
            text = svg_path.read_text(encoding="utf-8", errors="replace")
        except Exception:  # unparseable XML: skip -> caller degrades to vector
            continue
        png_path = figures_dir / ("%s.png" % figure_id)
        png_source = None
        if png_path.exists():
            png_source = "generator"
        else:
            used = png_writer.rasterize_svg(svg_path, png_path, canvas["width_px"], canvas["height_px"])
            if used and png_path.exists():
                png_source = "rendered_from_svg"
                note = "png_preview_rendered_from_svg:%s" % used
                if note not in limits:
                    limits.append(note)
            else:
                note = "png_preview_unavailable:model_backend"
                if note not in limits:
                    limits.append(note)
                png_path = None
        facts_report = _figure_geometry_report(case, figure, probe)
        reports.append(
            {
                "figure_id": figure_id,
                "svg": str(svg_path),
                "svg_sha256": sha256_text(text),
                "png": str(png_path) if png_path else None,
                "png_source": png_source,
                "node_count": facts_report["node_count"],
                "arrow_count": facts_report["arrow_count"],
                "panel_order": [panel["panel_id"] for panel in figure["panels"]],
                "wrapped_nodes": [],
                "producer": "model",
                "layout_signature": facts_report["layout_signature"],
                "object_binding": facts_report["object_binding"],
                "object_binding_signature": facts_report["object_binding_signature"],
                "text_metrics_signature": facts_report["text_metrics_signature"],
                "style_facts": facts_report["style_facts"],
                "asset_alignment": {
                    "expected": expected_objects.get(figure_id) or {},
                    "actual": facts_report["style_facts"]["object_counts"],
                    "match": (expected_objects.get(figure_id) or {}) == facts_report["style_facts"]["object_counts"],
                },
            }
        )
    return reports


def _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits):
    from lib import svg_probe

    expected_objects = _expected_object_counts(spec.build_asset_map(case, spec.load_symbols()))
    reports = []
    for figure in case["figures"]:
        figure_id = figure["figure_id"]
        plan = layout_engine.build_figure(figure, case, style, symbol_by_object)
        svg_text = svg_writer.render_svg(plan, style)
        svg_path = figures_dir / ("%s.svg" % figure_id)
        svg_path.write_text(svg_text, encoding="utf-8")

        png_path = None
        png_source = None
        if want_png:
            target = figures_dir / ("%s.png" % figure_id)
            try:
                png_writer.write_png(plan, style, target)
                png_path = str(target)
                png_source = "vector_png_writer"
            except png_writer.PreviewUnavailable as exc:
                note = "png_preview_unavailable:%s" % exc
                if note not in limits:
                    limits.append(note)

        probe = svg_probe.probe(svg_path)
        facts_report = _figure_geometry_report(case, figure, probe)
        reports.append(
            {
                "figure_id": figure_id,
                "svg": str(svg_path),
                "svg_sha256": sha256_text(svg_text),
                "png": png_path,
                "png_source": png_source,
                "node_count": plan["metrics"]["node_count"],
                "arrow_count": plan["metrics"]["arrow_count"],
                "panel_order": [panel["panel_id"] for panel in figure["panels"]],
                "wrapped_nodes": sorted(
                    node_id for node_id, lines in plan["metrics"]["wrap"].items() if len(lines) > 1
                ),
                "producer": "vector",
                "layout_signature": facts_report["layout_signature"],
                "object_binding": facts_report["object_binding"],
                "object_binding_signature": facts_report["object_binding_signature"],
                "text_metrics_signature": facts_report["text_metrics_signature"],
                "style_facts": facts_report["style_facts"],
                "asset_alignment": {
                    "expected": expected_objects.get(figure_id) or {},
                    "actual": facts_report["style_facts"]["object_counts"],
                    "match": (expected_objects.get(figure_id) or {}) == facts_report["style_facts"]["object_counts"],
                },
            }
        )
    return reports



DEFAULT_MODEL_ASSET_DIRS = (
    "/app/work/model_assets",
    "/input/model_assets",
)
MODEL_ASSET_MANIFEST_NAMES = ("manifest.json", "model_assets.json", "model_manifest.json")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _safe_asset_filename(value):
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "asset")).strip("._")
    return (text or "asset") + ".png"


def _model_asset_dir(explicit=None):
    checked = []
    if explicit:
        path = pathlib.Path(str(explicit)).expanduser()
        checked.append(str(path))
        if path.is_dir():
            return path, checked
        return None, checked
    env_path = os.environ.get("FIGURE_MODEL_ASSETS")
    candidates = []
    if env_path:
        candidates.append(pathlib.Path(env_path).expanduser())
    candidates.extend(pathlib.Path(name) for name in DEFAULT_MODEL_ASSET_DIRS)
    for candidate in candidates:
        checked.append(str(candidate))
        if candidate.is_dir():
            return candidate, checked
    return None, checked


def _manifest_entries(path):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - malformed manifest becomes a recorded error
        return None, "model_asset_manifest_invalid:%s" % exc
    if isinstance(raw, list):
        return raw, None
    if isinstance(raw, dict):
        for key in ("assets", "entries", "items", "model_assets", "files"):
            value = raw.get(key)
            if isinstance(value, list):
                return value, None
        if not raw:
            return [], None
    return None, "model_asset_manifest_invalid:expected_list_or_assets"


def _find_asset_entry(asset_map, identifier=None, object_id=None, node_id=None, figure=None):
    entries = asset_map.get("entries") or []
    if identifier is not None:
        for entry in entries:
            if entry.get("asset_id") == identifier or entry.get("object_id") == identifier:
                return entry
    if object_id is not None:
        for entry in entries:
            if entry.get("object_id") == object_id or entry.get("asset_id") == object_id:
                return entry
    if node_id is not None and figure is not None:
        found_object = None
        for panel in figure.get("panels") or []:
            for node in panel.get("nodes") or []:
                if node.get("node_id") == node_id:
                    found_object = node.get("object_id")
                    break
            if found_object:
                break
        if found_object is not None:
            for entry in entries:
                if entry.get("object_id") == found_object:
                    return entry
    return None


def _prepare_model_assets(case, asset_map, out_dir, explicit_dir, capability):
    """Validate and register runtime-generated asset PNGs.

    Accepted assets are copied under ``OUT/figures/assets/model/<figure_id>/``
    and mapped to the node slot of their declared asset/object id.  Every
    failure is collected as a limit and makes the caller use the pure vector
    renderer instead of silently dropping an asset or crashing.
    """
    state = {
        "requested": bool(explicit_dir),
        "found_any": False,
        "dir": None,
        "checked_dirs": [],
        "manifest": None,
        "accepted": False,
        "rejection_reason": None,
        "entries": [],
        "errors": [],
        "calls": [],
        "by_figure": {},
    }
    asset_dir, checked = _model_asset_dir(explicit_dir)
    state["checked_dirs"] = checked
    if asset_dir is None:
        if explicit_dir:
            state["dir"] = str(pathlib.Path(str(explicit_dir)).expanduser())
            state["errors"].append("model_asset_missing_dir:%s" % state["dir"])
        return state

    state["dir"] = str(asset_dir)
    state["found_any"] = True
    manifest_path = None
    for name in MODEL_ASSET_MANIFEST_NAMES:
        candidate = asset_dir / name
        if candidate.is_file():
            manifest_path = candidate
            break
    raw_entries = []
    if manifest_path is not None:
        state["manifest"] = str(manifest_path)
        raw_entries, error = _manifest_entries(manifest_path)
        if error:
            state["errors"].append(error)
            raw_entries = []
        elif not raw_entries:
            state["errors"].append("model_asset_missing:manifest_empty")
    else:
        for figure in case["figures"]:
            figure_id = figure["figure_id"]
            figure_dir = asset_dir / figure_id
            if not figure_dir.is_dir():
                continue
            for png in sorted(figure_dir.glob("*.png")):
                raw_entries.append(
                    {
                        "figure_id": figure_id,
                        "asset_id": png.stem,
                        "png": "%s/%s" % (figure_id, png.name),
                        "_auto_discovered": True,
                    }
                )
        if not raw_entries:
            state["errors"].append("model_asset_missing:no_assets_found")

    figures_by_id = {figure["figure_id"]: figure for figure in case["figures"]}
    seen_slots = {}
    for index, raw in enumerate(raw_entries, start=1):
        row = {
            "call_index": index,
            "attempt": 1,
            "status": "rejected",
            "figure_id": None,
            "asset_id": None,
            "object_id": None,
            "node_ids": [],
            "source_path": None,
            "output_path": None,
            "saved_path": None,
            "href": None,
            "sha256": None,
            "declared_sha256": None,
            "hash_match": None,
            "bytes": None,
        }
        if not isinstance(raw, dict):
            state["errors"].append("model_asset_manifest_entry_invalid:%d" % index)
            row["reason"] = "model_asset_manifest_entry_invalid"
            state["calls"].append(row)
            continue
        figure_id = raw.get("figure_id") or raw.get("figure")
        raw_path_value = raw.get("png") or raw.get("path") or raw.get("file") or raw.get("source_path") or raw.get("source")
        if not figure_id and raw_path_value:
            parts = pathlib.Path(str(raw_path_value)).parts
            if len(parts) >= 2:
                figure_id = parts[-2]
        figure_id = str(figure_id) if figure_id is not None else None
        row["figure_id"] = figure_id
        figure = figures_by_id.get(figure_id)
        if figure is None:
            state["errors"].append("model_asset_unknown_figure:%s" % figure_id)
            row["reason"] = "model_asset_unknown_figure"
            state["calls"].append(row)
            continue

        identifier = raw.get("asset_id") or raw.get("asset") or raw.get("id")
        object_id = raw.get("object_id") or raw.get("object")
        node_id = raw.get("node_id") or raw.get("node")
        if identifier is None and object_id is None and node_id is None and raw_path_value:
            identifier = pathlib.Path(str(raw_path_value)).stem
        if identifier is not None:
            identifier = str(identifier)
        if object_id is not None:
            object_id = str(object_id)
        if node_id is not None:
            node_id = str(node_id)
        asset_entry = _find_asset_entry(asset_map, identifier, object_id, node_id, figure)
        if asset_entry is None:
            state["errors"].append("model_asset_unknown_asset:%s/%s" % (figure_id, identifier or object_id or node_id))
            row["reason"] = "model_asset_unknown_asset"
            state["calls"].append(row)
            continue
        canonical_asset_id = asset_entry.get("asset_id")
        canonical_object_id = asset_entry.get("object_id")
        row["asset_id"] = canonical_asset_id
        row["object_id"] = canonical_object_id
        occurrences = [
            occurrence
            for occurrence in asset_entry.get("occurrences") or []
            if occurrence.get("figure_id") == figure_id
        ]
        if node_id:
            occurrences = [occurrence for occurrence in occurrences if occurrence.get("node_id") == node_id]
        node_ids = [occurrence.get("node_id") for occurrence in occurrences if occurrence.get("node_id")]
        if not node_ids:
            state["errors"].append("model_asset_no_slot:%s/%s" % (figure_id, canonical_asset_id))
            row["reason"] = "model_asset_no_slot"
            state["calls"].append(row)
            continue
        row["node_ids"] = node_ids

        if raw_path_value:
            source = pathlib.Path(str(raw_path_value)).expanduser()
            if not source.is_absolute():
                candidate = asset_dir / source
                if not candidate.exists():
                    alternative = asset_dir / str(figure_id) / source
                    if alternative.exists():
                        candidate = alternative
                source = candidate
        else:
            candidates = [
                asset_dir / str(figure_id) / ("%s.png" % name)
                for name in dict.fromkeys([canonical_asset_id, identifier, canonical_object_id, node_id])
                if name
            ]
            source = next((candidate for candidate in candidates if candidate.is_file()), candidates[0])
        row["source_path"] = str(source)
        if not source.is_file():
            state["errors"].append("model_asset_missing:%s/%s" % (figure_id, canonical_asset_id))
            row["status"] = "missing"
            row["reason"] = "model_asset_missing"
            state["calls"].append(row)
            continue
        raw_bytes = source.read_bytes()
        if len(raw_bytes) < 33 or raw_bytes[:8] != PNG_SIGNATURE or raw_bytes[12:16] != b"IHDR":
            state["errors"].append("model_asset_invalid_png:%s/%s" % (figure_id, canonical_asset_id))
            row["reason"] = "model_asset_invalid_png"
            state["calls"].append(row)
            continue
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        declared_sha = raw.get("sha256") or raw.get("expected_sha256") or raw.get("asset_sha256")
        if declared_sha is not None:
            declared_sha = str(declared_sha).strip().lower()
        row["sha256"] = actual_sha
        row["declared_sha256"] = declared_sha
        row["hash_match"] = True if declared_sha is None else (declared_sha == actual_sha)
        row["bytes"] = len(raw_bytes)
        if declared_sha is not None and declared_sha != actual_sha:
            state["errors"].append("model_asset_hash_mismatch:%s/%s" % (figure_id, canonical_asset_id))
            row["reason"] = "model_asset_hash_mismatch"
            state["calls"].append(row)
            continue
        slot_key = (figure_id, canonical_asset_id, tuple(node_ids))
        if slot_key in seen_slots:
            state["errors"].append("model_asset_duplicate:%s/%s" % (figure_id, canonical_asset_id))
            row["reason"] = "model_asset_duplicate"
            state["calls"].append(row)
            continue
        seen_slots[slot_key] = True
        row["status"] = "accepted"
        row["reason"] = "ok"
        tool_name = raw.get("tool") or raw.get("tool_name") or capability.get("tool") or "undeclared"
        row["tool"] = str(tool_name)
        row["tool_name"] = str(tool_name)
        call_index = raw.get("call_index")
        if call_index is None:
            call_index = raw.get("call_seq")
        if call_index is None:
            call_index = index
        row["call_index"] = call_index
        row["call_seq"] = call_index
        try:
            row["attempt"] = int(raw.get("attempt") or 1)
        except (TypeError, ValueError):
            row["attempt"] = 1
        row["tool_attested"] = bool(
            capability.get("mode") == "agent_tool"
            or raw.get("tool")
            or raw.get("tool_name")
            or raw.get("call_index") is not None
            or raw.get("call_seq") is not None
            or raw.get("executed") is True
        )
        row["out_name"] = _safe_asset_filename(canonical_asset_id)
        row["href"] = "assets/model/%s/%s" % (figure_id, row["out_name"])
        row["output_path"] = "figures/%s" % row["href"]
        state["calls"].append(row)

    if state["errors"]:
        state["accepted"] = False
        state["rejection_reason"] = state["errors"][0]
        for row in state["calls"]:
            if row.get("status") == "accepted":
                row["status"] = "rejected"
                row["reason"] = "set_rejected_due_to_other_asset_error"
        return state

    # All entries passed validation: copy each PNG to OUT/figures/assets/model/.
    for row in state["calls"]:
        target = out_dir / "figures" / row["href"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pathlib.Path(row["source_path"]).read_bytes())
        row["saved_path"] = str(target)
        row["path"] = str(target)
        by_figure = state["by_figure"].setdefault(row["figure_id"], {})
        for node_id in row["node_ids"]:
            by_figure[node_id] = {
                "href": row["href"],
                "path": str(target),
                "asset_id": row["asset_id"],
                "object_id": row["object_id"],
                "sha256": row["sha256"],
                "node_ids": list(row["node_ids"]),
            }
            by_figure[row["object_id"]] = by_figure[node_id]
    state["accepted"] = bool(state["calls"])
    if not state["accepted"]:
        state["errors"].append("model_asset_missing:no_valid_assets")
        state["rejection_reason"] = state["errors"][-1]
    return state


def _write_model_asset_figures(case, style, symbol_by_object, figures_dir, want_png, limits, by_figure):
    """Write vector-layout SVGs that embed validated model assets as <image> slots."""
    canvas = spec.canvas_of(case)
    png_sources = {}
    for figure in case["figures"]:
        figure_id = figure["figure_id"]
        plan = layout_engine.build_figure(
            figure, case, style, symbol_by_object, model_assets=by_figure.get(figure_id)
        )
        svg_text = svg_writer.render_svg(plan, style)
        svg_path = figures_dir / ("%s.svg" % figure_id)
        svg_path.write_text(svg_text, encoding="utf-8")
        if not want_png:
            continue
        target = figures_dir / ("%s.png" % figure_id)
        used = png_writer.rasterize_svg(svg_path, target, canvas["width_px"], canvas["height_px"])
        if used and target.exists():
            png_sources[figure_id] = "svg_render_%s" % used
            continue
        try:
            png_writer.write_png(plan, style, target)
            png_sources[figure_id] = "vector_png_writer_with_model_assets"
        except png_writer.PreviewUnavailable as exc:
            note = "png_preview_unavailable:%s" % exc
            if note not in limits:
                limits.append(note)
            png_sources[figure_id] = None
    return png_sources


def _public_model_asset_state(state):
    return {
        "requested": bool(state.get("requested")),
        "found_any": bool(state.get("found_any")),
        "dir": state.get("dir"),
        "checked_dirs": state.get("checked_dirs") or [],
        "manifest": state.get("manifest"),
        "accepted": bool(state.get("accepted")),
        "rejection_reason": state.get("rejection_reason"),
        "errors": state.get("errors") or [],
        "entries": state.get("entries") or [
            {
                key: value
                for key, value in row.items()
                if key not in ("out_name", "tool_attested")
            }
            for row in state.get("calls") or []
        ],
        "calls": [
            {
                key: value
                for key, value in row.items()
                if key not in ("out_name", "tool_attested")
            }
            for row in state.get("calls") or []
        ],
    }


def _model_calls_from_assets(state):
    rows = []
    for row in state.get("calls") or []:
        item = {
            "figure_id": row.get("figure_id"),
            "asset_id": row.get("asset_id"),
            "object_id": row.get("object_id"),
            "node_ids": list(row.get("node_ids") or []),
            "tool": row.get("tool") or "undeclared",
            "tool_name": row.get("tool_name") or row.get("tool") or "undeclared",
            "call_index": row.get("call_index"),
            "call_seq": row.get("call_seq", row.get("call_index")),
            "attempt": row.get("attempt", 1),
            "saved_path": row.get("saved_path"),
            "path": row.get("saved_path"),
            "output_path": row.get("output_path"),
            "source_path": row.get("source_path"),
            "href": row.get("href"),
            "sha256": row.get("sha256"),
            "declared_sha256": row.get("declared_sha256"),
            "hash_match": row.get("hash_match"),
            "bytes": row.get("bytes"),
            "status": row.get("status"),
            "reason": row.get("reason"),
        }
        if row.get("tool_attested"):
            item["tool_attested"] = True
        rows.append(item)
    return rows


def render(
    case_path,
    out_dir,
    mode="auto",
    palette_variant=None,
    want_png=True,
    seed=7,
    resources=None,
    frozen=None,
    freeze_to=None,
    generator=None,
    model_dir=None,
    model_assets=None,
):
    case = spec.load_case(case_path)
    snapshot = spec.load_frozen_snapshot(frozen) if frozen else None
    style = spec.resolve_style(case, frozen=snapshot["style"] if snapshot else None)
    if palette_variant:
        if palette_variant not in style["palette_variants"]:
            raise SystemExit("unknown palette variant: %r" % palette_variant)
        style["palette_variant"] = palette_variant
        style["active"] = style["palette_variants"][palette_variant]

    invariants = spec.build_invariants(case)
    asset_map = spec.build_asset_map(case, spec.load_symbols(), frozen=snapshot["asset_map"] if snapshot else None)
    symbol_by_object = {entry["object_id"]: entry["symbol"] for entry in asset_map["entries"]}

    out_dir = pathlib.Path(out_dir)
    figures_dir = out_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    spec.write_json(out_dir / "invariants.json", invariants)
    spec.write_json(out_dir / "invariant.json", invariants)
    spec.write_json(out_dir / "asset_map.json", asset_map)
    spec.write_json(out_dir / "style.json", style)

    limits = []
    backend = "vector"
    fallback_reason = None
    model_calls = []
    model_gate = None
    external_model_artifact = False
    external_info = None
    external_requested = bool(model_dir) and mode != "vector"
    model_retry = {
        "attempted": False,
        "status": "not_needed",
        "mismatches_first": {},
        "retry_figures": [],
        "mismatches_after": {},
    }

    capability = capabilities.probe(resources)
    model_asset_state = _prepare_model_assets(case, asset_map, out_dir, model_assets, capability)
    use_model_assets = model_asset_state["requested"] or model_asset_state["found_any"]
    model_asset_embedding = False
    model_asset_png_sources = {}
    if external_requested:
        source_dir = pathlib.Path(model_dir).expanduser()
        external_rows = []
        missing = []
        for figure in case["figures"]:
            figure_id = figure["figure_id"]
            source = source_dir / ("%s.svg" % figure_id)
            if not source.is_file():
                missing.append(figure_id)
                external_rows.append({"figure_id": figure_id, "source": str(source), "present": False})
                continue
            target = figures_dir / ("%s.svg" % figure_id)
            target.write_bytes(source.read_bytes())
            raw_bytes = target.read_bytes()
            external_rows.append(
                {
                    "figure_id": figure_id,
                    "source": str(source),
                    "present": True,
                    "copied_to": str(target),
                    "bytes": len(raw_bytes),
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                }
            )
        external_info = {
            "dir": str(source_dir),
            "requested": True,
            "figures": external_rows,
            "missing": missing,
            "accepted": not missing,
        }
        if missing:
            backend = "vector_fallback"
            fallback_reason = "external_model_artifact_missing:%s" % ",".join(missing)
            limits.append("external_model_artifact_missing:%s" % ",".join(missing))
        else:
            backend = "model"
            external_model_artifact = True
        limits.append("external_model_artifact_input:%s" % source_dir)
    elif mode != "vector" and use_model_assets:
        model_calls = _model_calls_from_assets(model_asset_state)
        if model_asset_state["accepted"]:
            backend = "model"
            model_asset_embedding = True
        else:
            backend = "vector_fallback"
            errors = model_asset_state["errors"] or ["model_asset_invalid:unknown"]
            for error in errors:
                if error not in limits:
                    limits.append(error)
            fallback_reason = "model_asset_invalid:%s" % ";".join(errors[:2])
    elif mode != "model" and not capability["available"]:
        backend = "vector_fallback"
        fallback_reason = "no_image_tool:%s" % capability["reason"]
        limits.append("model_backend_unavailable:%s" % capability["reason"])
    if mode == "model" and not external_requested and not use_model_assets:
        if not capability["available"]:
            backend = "vector_fallback"
            fallback_reason = "no_image_tool:%s" % capability["reason"]
            limits.append("model_backend_unavailable:%s" % capability["reason"])
        elif capability.get("mode") == "agent_tool" and not generator:
            backend = "vector_fallback"
            fallback_reason = "agent_tool_not_invoked:no_model_assets"
            limits.append("agent_tool_requires_runtime_assets:%s" % capability.get("tool"))
        else:
            try:
                for figure in case["figures"]:
                    prompt = model_adapter.build_prompt(figure, case, style, asset_map)
                    target = figures_dir / ("%s.svg" % figure["figure_id"])
                    call = model_adapter.generate(prompt, target, capability["tool"], generator=generator)
                    model_calls.append(
                        {
                            "figure_id": figure["figure_id"],
                            "attempt": 1,
                            "command": call["command"],
                            "prompt_chars": len(prompt),
                            "output_bytes": call["bytes"],
                            "output_sha256": call.get("sha256"),
                        }
                    )
                backend = "model"
            except model_adapter.ModelUnavailable as exc:
                backend = "vector_fallback"
                fallback_reason = "model_call_failed:%s" % exc
                limits.append("model_backend_unavailable:%s" % exc)
                if "timeout" in str(exc).lower():
                    limits.append("model_call_timeout:%s" % exc)

    if backend == "model" and model_asset_embedding:
        model_asset_png_sources = _write_model_asset_figures(
            case, style, symbol_by_object, figures_dir, want_png, limits, model_asset_state["by_figure"]
        )

    if backend == "model" and external_model_artifact:
        mismatches = _model_mismatches(case, figures_dir)
        if mismatches:
            model_retry["attempted"] = True
            model_retry["mismatches_first"] = mismatches
            model_retry["retry_figures"] = sorted(mismatches)
            model_retry["mismatches_after"] = mismatches
            model_retry["status"] = "failed_external_artifact"
            detail = "; ".join(
                "%s:%s" % (figure_id, " | ".join(items[:2]))
                for figure_id, items in sorted(mismatches.items())
            )
            malformed = sorted(
                figure_id
                for figure_id, items in mismatches.items()
                if any(str(item).startswith("malformed_svg") for item in items)
            )
            backend = "vector_fallback"
            external_info["accepted"] = False
            external_info["rejection_reason"] = "structure_validation_failed"
            if malformed:
                limits.append("external_model_output_malformed")
            fallback_reason = (
                "external_model_output_malformed:%s" % detail
                if malformed and len(malformed) == len(mismatches)
                else "external_model_output_failed_structure:%s" % detail
            )
            limits.append("external_model_output_rejected")
        else:
            model_retry["status"] = "not_needed"
    elif backend == "model" and model_asset_embedding:
        mismatches = _model_mismatches(case, figures_dir)
        if mismatches:
            model_retry["attempted"] = True
            model_retry["mismatches_first"] = mismatches
            model_retry["retry_figures"] = sorted(mismatches)
            model_retry["mismatches_after"] = mismatches
            model_retry["status"] = "failed_asset_embedding"
            detail = "; ".join(
                "%s:%s" % (figure_id, " | ".join(items[:2]))
                for figure_id, items in sorted(mismatches.items())
            )
            backend = "vector_fallback"
            model_asset_embedding = False
            model_asset_state["accepted"] = False
            model_asset_state["rejection_reason"] = "model_asset_structure_mismatch"
            for call in model_calls:
                if call.get("status") == "accepted":
                    call["status"] = "rejected_structure"
            fallback_reason = "model_asset_structure_mismatch:%s" % detail
            limits.append("model_asset_output_rejected")
        else:
            model_retry["status"] = "not_needed"
    elif backend == "model":
        mismatches = _model_mismatches(case, figures_dir)
        if mismatches:
            model_retry["attempted"] = True
            model_retry["mismatches_first"] = mismatches
            model_retry["retry_figures"] = sorted(mismatches)
            try:
                for figure in case["figures"]:
                    figure_id = figure["figure_id"]
                    if figure_id not in mismatches:
                        continue
                    retry_prompt = model_adapter.build_prompt(figure, case, style, asset_map) + (
                        "\n[RETRY 1/1] The previous output failed object/relation count validation: %s. "
                        "Regenerate the same figure with exactly the declared panels, nodes, objects and arrows; "
                        "keep the schematic style with flat color fills and no photorealistic textures."
                        % "; ".join(mismatches[figure_id])
                    )
                    target = figures_dir / ("%s.svg" % figure_id)
                    call = model_adapter.generate(retry_prompt, target, capability["tool"], generator=generator)
                    model_calls.append(
                        {
                            "figure_id": figure_id,
                            "attempt": 2,
                            "retry_for": figure_id,
                            "first_mismatch": mismatches[figure_id],
                            "command": call["command"],
                            "prompt_chars": len(retry_prompt),
                            "output_bytes": call["bytes"],
                            "output_sha256": call.get("sha256"),
                        }
                    )
            except model_adapter.ModelUnavailable as exc:
                model_retry["retry_error"] = str(exc)
            mismatches_after = _model_mismatches(case, figures_dir)
            model_retry["mismatches_after"] = mismatches_after
            if mismatches_after:
                model_retry["status"] = "failed_after_retry"
                detail = "; ".join(
                    "%s:%s" % (figure_id, " | ".join(items[:2]))
                    for figure_id, items in sorted(mismatches_after.items())
                )
                malformed = sorted(
                    figure_id
                    for figure_id, items in mismatches_after.items()
                    if any(str(item).startswith("malformed_svg") for item in items)
                )
                backend = "vector_fallback"
                if malformed:
                    limits.append("model_output_malformed")
                if malformed and len(malformed) == len(mismatches_after):
                    fallback_reason = "model_output_malformed:%s" % detail
                else:
                    fallback_reason = "object_count_mismatch_after_retry:%s" % detail
                    limits.append("object_count_mismatch_after_retry")
                limits.append("object_count_mismatch_after_retry_detail:%s" % detail)
            else:
                model_retry["status"] = "passed_after_retry"
        else:
            model_retry["status"] = "not_needed"

    if backend == "model" and model_asset_embedding:
        figure_reports = _model_reports(case, figures_dir, limits)
        if len(figure_reports) != len(case["figures"]):
            backend = "vector_fallback"
            model_asset_embedding = False
            model_asset_state["accepted"] = False
            model_asset_state["rejection_reason"] = "model_output_incomplete"
            for call in model_calls:
                if call.get("status") == "accepted":
                    call["status"] = "rejected_incomplete"
            fallback_reason = "model_output_incomplete:%d/%d" % (len(figure_reports), len(case["figures"]))
            limits.append("model_backend_unavailable:" + fallback_reason)
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)
        else:
            assets_by_figure = {}
            for row in model_calls:
                if row.get("status") == "accepted":
                    assets_by_figure.setdefault(row.get("figure_id"), []).append(
                        {
                            "asset_id": row.get("asset_id"),
                            "object_id": row.get("object_id"),
                            "node_ids": row.get("node_ids") or [],
                            "href": row.get("href"),
                            "output_path": row.get("output_path"),
                            "saved_path": row.get("saved_path"),
                            "sha256": row.get("sha256"),
                            "bytes": row.get("bytes"),
                            "tool": row.get("tool"),
                            "call_index": row.get("call_index"),
                        }
                    )
            for report in figure_reports:
                fid = report.get("figure_id")
                report["producer"] = "model_asset_embedding" if fid in model_asset_state["by_figure"] else "vector"
                if model_asset_png_sources.get(fid):
                    report["png_source"] = model_asset_png_sources[fid]
                report["model_assets"] = assets_by_figure.get(fid) or []
    elif backend == "model":
        figure_reports = _model_reports(case, figures_dir, limits)
        if len(figure_reports) != len(case["figures"]):
            backend = "vector_fallback"
            fallback_reason = "model_output_incomplete:%d/%d" % (len(figure_reports), len(case["figures"]))
            limits.append("model_backend_unavailable:" + fallback_reason)
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)
    else:
        figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)

    if backend == "model":
        # Persist layout signatures before the style gate so the same
        # invariants/layout_signature checks run for every backend.
        _update_invariants_layout(out_dir, invariants, figure_reports)
        # The model output is only kept if it survives the same per-figure checks as
        # the vector path; otherwise the run degrades instead of shipping an
        # unverified figure.
        import style_check

        spec.write_json(
            out_dir / "manifest.json",
            {
                "case_id": case["case_id"],
                "backend": backend,
                "palette_variant": style["palette_variant"],
                "figures": figure_reports,
                "limits": limits,
            },
        )
        report = style_check.check(case_path, out_dir)
        model_gate = {"status": report["status"], "failed": report["summary"]["failed_names"]}
        if report["status"] != "pass":
            if model_asset_embedding:
                model_asset_state["accepted"] = False
                model_asset_state["rejection_reason"] = "style_check_failed"
                for call in model_calls:
                    if call.get("status") == "accepted":
                        call["status"] = "rejected_style_check"
                fallback_reason = "model_asset_output_failed_checks:%d" % report["summary"]["failed"]
                limits.append("model_asset_output_rejected")
                model_asset_embedding = False
            elif external_model_artifact:
                external_info["accepted"] = False
                external_info["rejection_reason"] = "style_check_failed"
                fallback_reason = "external_model_output_failed_checks:%d" % report["summary"]["failed"]
                limits.append("external_model_output_rejected")
            else:
                fallback_reason = "model_output_failed_checks:%d" % report["summary"]["failed"]
            backend = "vector_fallback"
            limits.append("model_output_failed_checks:%s" % ",".join(report["summary"]["failed_names"][:5]))
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)

    _update_invariants_layout(out_dir, invariants, figure_reports)

    frozen_layout_checks = {}
    if snapshot:
        frozen_invariants = {
            entry.get("figure_id"): entry
            for entry in (snapshot.get("invariants") or {}).get("figures") or []
        }
        for report in figure_reports:
            figure_id = report["figure_id"]
            if figure_id not in frozen_invariants:
                frozen_layout_checks[figure_id] = {
                    "expected": None,
                    "actual": report.get("layout_signature"),
                    "match": None,
                    "status": "new_figure",
                    "object_binding": {
                        "expected": None,
                        "actual": report.get("object_binding_signature"),
                        "match": None,
                        "changes": [],
                        "informational": True,
                    },
                    "text_metrics": {
                        "expected": None,
                        "actual": report.get("text_metrics_signature"),
                        "match": None,
                        "informational": True,
                    },
                }
                continue
            expected = frozen_invariants[figure_id].get("layout_signature")
            actual = report.get("layout_signature")
            expected_text = frozen_invariants[figure_id].get("text_metrics_signature")
            actual_text = report.get("text_metrics_signature")
            expected_binding = frozen_invariants[figure_id].get("object_binding") or {}
            actual_binding = report.get("object_binding") or {}
            binding_changes = []
            for node_id in sorted(set(expected_binding) | set(actual_binding)):
                before = (expected_binding.get(node_id) or {}).get("object_id")
                after = (actual_binding.get(node_id) or {}).get("object_id")
                if before != after:
                    binding_changes.append(
                        {"node_id": node_id, "frozen_object_id": before, "current_object_id": after}
                    )
            frozen_layout_checks[figure_id] = {
                "expected": expected,
                "actual": actual,
                "match": bool(expected and actual and expected == actual),
                "status": "checked" if expected and actual else "not_available",
                "object_binding": {
                    "expected": frozen_invariants[figure_id].get("object_binding_signature"),
                    "actual": report.get("object_binding_signature"),
                    "match": (
                        not binding_changes
                        if (expected_binding or actual_binding)
                        else None
                    ),
                    "changes": binding_changes,
                    "informational": True,
                    "enforced_per_run_by": ["ids/node_object_map", "object_counts", "asset_map"],
                },
                "text_metrics": {
                    "expected": expected_text,
                    "actual": actual_text,
                    "match": (
                        bool(expected_text == actual_text)
                        if expected_text and actual_text
                        else None
                    ),
                    "informational": True,
                },
            }

    if model_asset_embedding and backend == "model":
        degradation_path = (
            "agent_tool_model_asset_svg" if capability.get("mode") == "agent_tool" else "model_asset_svg"
        )
    elif backend == "vector_fallback":
        degradation_path = "svg_text_layer_composition"
    elif backend == "model" and external_model_artifact:
        degradation_path = "external_image_model_svg"
    elif backend == "model":
        degradation_path = "image_model_svg"
    else:
        degradation_path = "svg_vector_text_layers"

    frozen_note = None
    if freeze_to:
        frozen_note = spec.write_frozen_snapshot(freeze_to, style, asset_map, invariants)

    if backend == "model" and model_asset_embedding:
        model_execution_kind = (
            "agent_tool_asset_embedding" if capability.get("mode") == "agent_tool" else "model_asset_embedding"
        )
    elif backend == "model" and external_model_artifact:
        model_execution_kind = "external_model_artifact"
    elif backend == "model":
        model_execution_kind = "generator_override" if generator else "managed_image_tool"
    else:
        model_execution_kind = "vector_fallback"
    accepted_calls = [call for call in model_calls if call.get("status", "accepted") == "accepted"]
    model_assets_embedded = bool(backend == "model" and model_asset_embedding and accepted_calls)
    # Supplied model assets are embedded and validated, not generated by a runtime tool.
    # Only calls without an asset_id come from an actual runtime/CLI tool invocation.
    runtime_tool_calls = [call for call in model_calls if "asset_id" not in call]
    model_tool_invoked = bool(runtime_tool_calls and not external_model_artifact)
    image_model_executed = bool(
        backend == "model"
        and runtime_tool_calls
        and not generator
        and not external_model_artifact
        and not model_asset_embedding
    )
    if model_assets_embedded:
        model_execution_status = "not_executed_assets_supplied"
    elif backend == "model" and external_model_artifact:
        model_execution_status = "not_executed_artifact_imported"
    elif backend == "model" and image_model_executed:
        model_execution_status = "executed"
    elif backend == "model" and generator:
        model_execution_status = "not_executed_controlled_generator"
    elif backend == "model":
        model_execution_status = "not_executed"
    else:
        model_execution_status = "not_executed_vector_fallback"
    image_model_calls = []
    for call in model_calls:
        if "asset_id" in call:
            image_model_calls.append(
                {
                    "figure_id": call.get("figure_id"),
                    "attempt": call.get("attempt"),
                    "asset_id": call.get("asset_id"),
                    "object_id": call.get("object_id"),
                    "node_ids": call.get("node_ids") or [],
                    "tool": call.get("tool"),
                    "call_index": call.get("call_index"),
                    "saved_path": call.get("saved_path"),
                    "sha256": call.get("sha256"),
                    "bytes": call.get("bytes"),
                    "status": call.get("status"),
                }
            )
        else:
            image_model_calls.append(
                {
                    "figure_id": call.get("figure_id"),
                    "attempt": call.get("attempt"),
                    "output_bytes": call.get("output_bytes"),
                    "output_sha256": call.get("output_sha256"),
                }
            )
    image_model = {
        "executed": image_model_executed,
        "tool_invoked": model_tool_invoked,
        "assets_embedded": model_assets_embedded,
        "execution_status": model_execution_status,
        "execution_kind": model_execution_kind,
        "tool": capability.get("tool"),
        "tool_mode": capability.get("mode"),
        "tool_key": capability.get("key"),
        "tool_version": capability.get("version"),
        "model": capability.get("model"),
        "source": capability.get("source"),
        "capability_reason": capability.get("reason"),
        "calls": image_model_calls,
        "note": (
            "model asset PNGs supplied externally, embedded as symbol slots and validated; runtime image tool not invoked"
            if model_assets_embedded
            else (
                "external image-model artefact imported and validated"
                if backend == "model" and external_model_artifact
                else (
                    "image tool executed"
                    if image_model_executed
                    else (
                        "deterministic generator override executed"
                        if model_tool_invoked
                        else "vector renderer used; no image model executed"
                    )
                )
            )
        ),
    }
    model_assets_info = _public_model_asset_state(model_asset_state)
    model_calls_payload = {
        "schema_version": "1.0",
        "case_id": case["case_id"],
        "backend": backend,
        "execution_kind": model_execution_kind,
        "tool": capability.get("tool") or (accepted_calls[0].get("tool") if accepted_calls else None),
        "tool_mode": capability.get("mode"),
        "image_model_executed": image_model_executed,
        "model_tool_invoked": model_tool_invoked,
        "model_assets_embedded": model_assets_embedded,
        "model_execution_status": model_execution_status,
        "call_count": len(model_calls),
        "accepted_count": len(accepted_calls),
        "calls": model_calls,
        "model_calls": model_calls,
    }
    model_calls_text = json.dumps(model_calls_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (out_dir / "model_calls.json").write_text(model_calls_text, encoding="utf-8")
    model_calls_sha256 = hashlib.sha256(model_calls_text.encode("utf-8")).hexdigest()
    manifest = {
        "case_id": case["case_id"],
        "backend": backend,
        "fallback_reason": fallback_reason,
        "degradation_path": degradation_path,
        "degradation_backend": backend,
        "generator_override": bool(generator),
        "external_model_artifact": bool(backend == "model" and external_model_artifact),
        "external_model_artifacts": external_info,
        "model_execution_kind": model_execution_kind,
        "image_model_executed": image_model_executed,
        "model_tool_invoked": model_tool_invoked,
        "model_assets_embedded": model_assets_embedded,
        "model_execution_status": model_execution_status,
        "model_asset_embedding": model_assets_embedded,
        "image_model": image_model,
        "mode": mode,
        "seed": seed,
        "palette_variant": style["palette_variant"],
        "style_digest": svg_writer.style_digest(style),
        "defaulted_style_keys": style["defaulted_keys"],
        "defaulted_style_entries": style.get("defaulted_entries") or [],
        "metrics_backend": style.get("metrics_backend"),
        "font_resolution": style.get("font_resolution") or {},
        "svg_font_family": spec.font_stack(style),
        "text_width_safety": style["text_width_safety"],
        "style_reused_from_frozen": bool(style.get("reused_from_frozen")),
        "frozen_source": str(frozen) if frozen else None,
        "frozen_snapshot_sha256": (snapshot or {}).get("snapshot", {}).get("sha256") if snapshot else None,
        "frozen_written": frozen_note,
        "frozen_layout_checks": frozen_layout_checks,
        "capability": capability,
        "model_calls": model_calls,
        "model_calls_file": "model_calls.json",
        "model_calls_sha256": model_calls_sha256,
        "model_assets": model_assets_info,
        "model_retry": model_retry,
        "model_gate": model_gate,
        "figures": figure_reports,
        "limits": limits,
        "font_fallback_chain": style["font_family"],
        "artefacts": [
            "invariants.json",
            "invariant.json",
            "asset_map.json",
            "style.json",
            "manifest.json",
            "model_calls.json",
        ],
    }
    spec.write_json(out_dir / "manifest.json", manifest)

    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render a figure series from a case file")
    parser.add_argument("--case", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", default="auto", choices=("auto", "vector", "model"))
    parser.add_argument("--palette-variant", default=None)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--resources", default=None)
    parser.add_argument("--freeze", default=None, help="write the confirmed series snapshot here")
    parser.add_argument("--frozen", default=None, help="reuse a previously confirmed snapshot")
    parser.add_argument("--generator", default=None, help="override the generator command for the model path")
    parser.add_argument(
        "--model-dir",
        default=None,
        help="directory holding externally generated <figure_id>.svg artefacts to validate before acceptance",
    )
    parser.add_argument(
        "--model-assets",
        default=None,
        help="directory holding runtime image-tool PNG assets (<figure_id>/<asset_id>.png or manifest)",
    )
    args = parser.parse_args(argv)

    try:
        manifest = render(
            args.case,
            args.out,
            mode=args.mode,
            palette_variant=args.palette_variant,
            want_png=True,
            seed=args.seed,
            resources=args.resources,
            frozen=args.frozen,
            freeze_to=args.freeze,
            generator=args.generator,
            model_dir=args.model_dir,
            model_assets=args.model_assets,
        )
    except spec.SpecError as exc:
        print(json.dumps({"status": "spec_error", "message": str(exc)}, ensure_ascii=False))
        return 2

    print(
        json.dumps(
            {
                "status": "ok",
                "case_id": manifest["case_id"],
                "backend": manifest["backend"],
                "fallback_reason": manifest["fallback_reason"],
                "style_reused_from_frozen": manifest["style_reused_from_frozen"],
                "figures": [report["figure_id"] for report in manifest["figures"]],
                "limits": manifest["limits"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())