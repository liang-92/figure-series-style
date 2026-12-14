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
    spec.write_json(out_dir / "asset_map.json", asset_map)
    spec.write_json(out_dir / "style.json", style)

    limits = []
    backend = "vector"
    fallback_reason = None
    model_calls = []

    capability = capabilities.probe(resources)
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
        figure_reports = _model_reports(case, figures_dir, limits)
        if len(figure_reports) != len(case["figures"]):
            backend = "vector_fallback"
            fallback_reason = "model_output_incomplete:%d/%d" % (len(figure_reports), len(case["figures"]))
            limits.append("model_backend_unavailable:" + fallback_reason)
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)
    else:
        figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)

    frozen_note = None
    if freeze_to:
        frozen_note = spec.write_frozen_snapshot(freeze_to, style, asset_map, invariants)

    manifest = {
        "case_id": case["case_id"],
        "backend": backend,
        "fallback_reason": fallback_reason,
        "mode": mode,
        "seed": seed,
        "palette_variant": style["palette_variant"],
        "style_digest": svg_writer.style_digest(style),
        "defaulted_style_keys": style["defaulted_keys"],
        "metrics_backend": style.get("metrics_backend"),
        "text_width_safety": style["text_width_safety"],
        "style_reused_from_frozen": bool(style.get("reused_from_frozen")),
        "frozen_source": str(frozen) if frozen else None,
        "frozen_snapshot_sha256": (snapshot or {}).get("snapshot", {}).get("sha256") if snapshot else None,
        "frozen_written": frozen_note,
        "capability": capability,
        "model_calls": model_calls,
        "figures": figure_reports,
        "limits": limits,
        "font_fallback_chain": style["font_family"],
    }
    spec.write_json(out_dir / "manifest.json", manifest)

    if backend == "model":
        # The model output is only kept if it survives the same per-figure checks as
        # the vector path; otherwise the run degrades instead of shipping an
        # unverified figure.
        import style_check

        report = style_check.check(case_path, out_dir)
        if report["status"] != "pass":
            backend = "vector_fallback"
            fallback_reason = "model_output_failed_checks:%d" % report["summary"]["failed"]
            limits.append("model_output_failed_checks:%s" % ",".join(report["summary"]["failed_names"][:5]))
            figure_reports = _write_vector_figures(case, style, symbol_by_object, figures_dir, want_png, limits)
            manifest.update(
                {
                    "backend": backend,
                    "fallback_reason": fallback_reason,
                    "figures": figure_reports,
                    "limits": limits,
                    "model_gate": {
                        "status": report["status"],
                        "failed": report["summary"]["failed_names"],
                    },
                }
            )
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