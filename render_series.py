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


STRUCTURE_SIGNATURE_SCHEMA = "2.0"


def _layout_signature(plan):
    """Structural geometry digest: canvas, panels, node placement, arrow topology.

    Text-independent by construction.  A replaced label may re-wrap, so the node
    box size, the resolved font size and the pixel polyline drawn between box
    edges all move; none of that is a structural change.  This digest therefore
    keeps only what the renderer may not change:

    * canvas size and orientation;
    * panel boxes (position, size, order, panel letter);
    * node id -> panel_id / lane / slot centre;
    * arrow from/to/relation, stroke width, anchored at the two slot centres.

    What each node *represents* (object_id) is a separate binding digest, because
    an added figure may reuse a figure id and re-bind its slots to other objects
    (`c601_h2_add_6f3a`).  That binding is compared and reported next to this
    digest, but it never decides pass/fail.

    Text-dependent values are written to `_text_metrics_signature()` instead and
    are informational only: they are never compared with the frozen snapshot.
    """
    return _signature_of(_structure_geometry(plan))


def _structure_geometry(plan):
    """The structural geometry dict that `_layout_signature()` hashes.

    Kept public so an external fixture can mutate one field, re-hash it and prove
    the frozen comparison still fails on a real structural change.
    """
    metrics = plan["metrics"]
    nodes = metrics.get("nodes") or {}
    centers = {}
    for node_id, item in nodes.items():
        box = item.get("box") or {}
        if isinstance(box, dict) and "cx" in box and "cy" in box:
            centers[node_id] = [round(float(box["cx"]), 2), round(float(box["cy"]), 2)]
    arrows = []
    for primitive in plan.get("primitives") or []:
        if "arrow" not in (primitive.get("cls") or "").split():
            continue
        data = primitive.get("data") or {}
        arrows.append(
            {
                "data": {
                    "from": data.get("from"),
                    "to": data.get("to"),
                    "relation": data.get("relation"),
                },
                "points": [centers.get(data.get("from")), centers.get(data.get("to"))],
                "stroke_width": primitive.get("stroke_width"),
            }
        )
    return {
        "schema": STRUCTURE_SIGNATURE_SCHEMA,
        "canvas": plan["canvas"],
        "panel_boxes": metrics.get("panel_boxes"),
        "nodes": {
            node_id: {
                "panel_id": item.get("panel_id"),
                "lane": item.get("lane"),
                "center": centers.get(node_id),
            }
            for node_id, item in sorted(nodes.items())
        },
        "arrows": arrows,
    }


def _signature_of(geometry):
    return sha256_text(json.dumps(geometry, ensure_ascii=False, sort_keys=True))


def _object_binding(plan):
    """node id -> panel_id / object_id, the semantic binding of each slot."""
    return {
        node_id: {
            "panel_id": item.get("panel_id"),
            "object_id": item.get("object_id"),
        }
        for node_id, item in sorted((plan["metrics"].get("nodes") or {}).items())
    }


def _object_binding_signature(plan):
    """Digest of the slot -> object binding, reported next to the structure digest."""
    binding = _object_binding(plan)
    return sha256_text(json.dumps(binding, ensure_ascii=False, sort_keys=True))


def _text_metrics_signature(plan):
    """Informational digest of everything that depends on the label text.

    Node box size, resolved font size, line count and the drawn arrow polyline
    change whenever a label is re-worded.  Recording them separately lets a
    reader see that the text layer changed while the structure stayed frozen;
    the digest never decides pass/fail.
    """
    metrics = plan["metrics"]
    nodes = {
        node_id: {
            "box": item.get("box"),
            "font_size_px": item.get("font_size_px"),
            "line_count": len(item.get("lines") or []),
            "lines": item.get("lines") or [],
        }
        for node_id, item in sorted((metrics.get("nodes") or {}).items())
    }
    drawn_arrows = [
        {
            "data": primitive.get("data"),
            "points": primitive.get("points"),
            "stroke_width": primitive.get("stroke_width"),
        }
        for primitive in plan.get("primitives") or []
        if "arrow" in (primitive.get("cls") or "").split()
    ]
    payload = {"nodes": nodes, "drawn_arrows": drawn_arrows}
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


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
        probe = svg_probe.probe(svg_path)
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


def _model_reports(case, figures_dir, limits):
    """Reports for figures actually written by the generator, read back from disk."""
    from lib import svg_probe

    reports = []
    for figure in case["figures"]:
        svg_path = figures_dir / ("%s.svg" % figure["figure_id"])
        if not svg_path.exists():
            continue
        text = svg_path.read_text(encoding="utf-8")
        probe = svg_probe.probe(svg_path)
        png_path = figures_dir / ("%s.png" % figure["figure_id"])
        if not png_path.exists():
            note = "png_preview_unavailable:model_backend"
            if note not in limits:
                limits.append(note)
            png_path = None
        reports.append(
            {
                "figure_id": figure["figure_id"],
                "svg": str(svg_path),
                "svg_sha256": sha256_text(text),
                "png": str(png_path) if png_path else None,
                "node_count": len(probe["nodes"]),
                "arrow_count": len(probe["arrows"]),
                "panel_order": [panel["panel_id"] for panel in figure["panels"]],
                "wrapped_nodes": [],
                "producer": "model",
                "layout_signature": None,
            }
        )
    return reports


def _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits):
    reports = []
    for figure in case["figures"]:
        plan = layout_engine.build_figure(figure, case, style, symbol_by_object)
        svg_text = svg_writer.render_svg(plan, style)
        svg_path = figures_dir / ("%s.svg" % figure["figure_id"])
        svg_path.write_text(svg_text, encoding="utf-8")

        png_path = None
        if want_png:
            target = figures_dir / ("%s.png" % figure["figure_id"])
            try:
                png_writer.write_png(plan, style, target)
                png_path = str(target)
            except png_writer.PreviewUnavailable as exc:
                note = "png_preview_unavailable:%s" % exc
                if note not in limits:
                    limits.append(note)

        reports.append(
            {
                "figure_id": figure["figure_id"],
                "svg": str(svg_path),
                "svg_sha256": sha256_text(svg_text),
                "png": png_path,
                "node_count": plan["metrics"]["node_count"],
                "arrow_count": plan["metrics"]["arrow_count"],
                "panel_order": [panel["panel_id"] for panel in figure["panels"]],
                "wrapped_nodes": sorted(
                    node_id for node_id, lines in plan["metrics"]["wrap"].items() if len(lines) > 1
                ),
                "producer": "vector",
                "layout_signature": _layout_signature(plan),
                "object_binding": _object_binding(plan),
                "object_binding_signature": _object_binding_signature(plan),
                "text_metrics_signature": _text_metrics_signature(plan),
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
                        }
                    )
                backend = "model"
            except model_adapter.ModelUnavailable as exc:
                backend = "vector_fallback"
                fallback_reason = "model_call_failed:%s" % exc
                limits.append("model_backend_unavailable:%s" % exc)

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
                backend = "vector_fallback"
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
    manifest = {
        "case_id": case["case_id"],
        "backend": backend,
        "fallback_reason": fallback_reason,
        "degradation_path": degradation_path,
        "degradation_backend": backend,
        "generator_override": bool(generator),
        "model_execution_kind": model_execution_kind,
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