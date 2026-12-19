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
import pathlib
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
    model_retry = {
        "attempted": False,
        "status": "not_needed",
        "mismatches_first": {},
        "retry_figures": [],
        "mismatches_after": {},
    }

    capability = capabilities.probe(resources)
    if mode != "model" and not capability["available"]:
        backend = "vector_fallback"
        fallback_reason = "no_image_tool:%s" % capability["reason"]
        limits.append("model_backend_unavailable:%s" % capability["reason"])
    if mode == "model":
        if not capability["available"]:
            backend = "vector_fallback"
            fallback_reason = "no_image_tool:%s" % capability["reason"]
            limits.append("model_backend_unavailable:%s" % capability["reason"])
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

    if backend == "model":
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

    if backend == "model":
        figure_reports = _model_reports(case, figures_dir, limits)
        if len(figure_reports) != len(case["figures"]):
            backend = "vector_fallback"
            fallback_reason = "model_output_incomplete:%d/%d" % (len(figure_reports), len(case["figures"]))
            limits.append("model_backend_unavailable:" + fallback_reason)
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)
    else:
        figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)

    if backend == "model":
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
            backend = "vector_fallback"
            fallback_reason = "model_output_failed_checks:%d" % report["summary"]["failed"]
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

    if backend == "vector_fallback":
        degradation_path = "svg_text_layer_composition"
    elif backend == "model":
        degradation_path = "image_model_svg"
    else:
        degradation_path = "svg_vector_text_layers"

    frozen_note = None
    if freeze_to:
        frozen_note = spec.write_frozen_snapshot(freeze_to, style, asset_map, invariants)

    if backend == "model":
        model_execution_kind = "controlled_stub_generator" if generator else "managed_image_tool"
    else:
        model_execution_kind = "vector_fallback"
    model_tool_invoked = bool(model_calls)
    image_model_executed = bool(backend == "model" and model_calls and not generator)
    image_model = {
        "executed": image_model_executed,
        "tool_invoked": model_tool_invoked,
        "execution_kind": model_execution_kind,
        "tool": capability.get("tool"),
        "tool_key": capability.get("key"),
        "tool_version": capability.get("version"),
        "model": capability.get("model"),
        "source": capability.get("source"),
        "capability_reason": capability.get("reason"),
        "calls": [
            {
                "figure_id": call.get("figure_id"),
                "attempt": call.get("attempt"),
                "output_bytes": call.get("output_bytes"),
                "output_sha256": call.get("output_sha256"),
            }
            for call in model_calls
        ],
        "note": (
            "real image tool executed"
            if image_model_executed
            else (
                "controlled stub generator only; not a real image model"
                if model_tool_invoked
                else "image model not executed; vector renderer used"
            )
        ),
    }
    manifest = {
        "case_id": case["case_id"],
        "backend": backend,
        "fallback_reason": fallback_reason,
        "degradation_path": degradation_path,
        "degradation_backend": backend,
        "generator_override": bool(generator),
        "model_execution_kind": model_execution_kind,
        "image_model_executed": image_model_executed,
        "model_tool_invoked": model_tool_invoked,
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
        "model_retry": model_retry,
        "model_gate": model_gate,
        "figures": figure_reports,
        "limits": limits,
        "font_fallback_chain": style["font_family"],
        "artefacts": ["invariants.json", "invariant.json", "asset_map.json", "style.json", "manifest.json"],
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