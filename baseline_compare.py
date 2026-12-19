#!/usr/bin/env python3
"""Controlled baseline comparison: naive re-draw vs. the frozen-style path.

The baseline is not a claim about any particular image model.  It is a controlled
simulation: the same renderer is fed the inputs a naive "regenerate the whole
figure from the prompt" workflow effectively has — no frozen style, no relation
table, labels re-written from scratch, one palette pick per figure.  Both arms
are rendered to real files and measured with the same probe, so the numbers in
gain_report.json come from artefacts, not from opinion.

The report is a NON-AGENT script baseline: both arms are scripts run inside this
package (skill = frozen-style render path, naive = scripted re-draw simulation).
No real Agent arm and no image model are executed, so the deltas are script-vs-
script baseline differences, not real Agent usage gain and not a model score.

Usage:
    python baseline_compare.py --case case.json --workdir tmp/baseline [--report /tmp/gain_report.json]

The package root ships a frozen `gain_report.json` generated from
`examples/example_series_3fig.json` with a frozen snapshot; USAGE.md gives the
byte-reproducible command.  Without --report the report still goes to a fresh
temporary directory outside the package, so an ad-hoc run cannot add a file to
the package tree.

Exit codes:
    0  report written
    2  case rejected
"""

import argparse
import json
import pathlib
import tempfile
import shutil
import sys

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

from lib import layout_engine, spec, svg_probe, svg_writer, textmetrics  # noqa: E402

NAIVE_FONTS = ["Arial", "Times New Roman", "Microsoft YaHei"]
NAIVE_STROKES = [
    {"panel": 1.0, "node": 1.5, "arrow": 1.5},
    {"panel": 1.5, "node": 2.5, "arrow": 1.0},
    {"panel": 0.75, "node": 1.0, "arrow": 2.0},
]
NAIVE_LABEL_LIMIT = 12


def normalize_label(text):
    """Whitespace-insensitive form used for label comparison.

    Wrapping inserts a break where the source had none (after a hyphen, between
    two CJK characters), so comparing raw strings would flag correct labels.  The
    character sequence itself is still compared exactly.
    """
    return "".join(text.split())


def naive_figure(figure):
    """What a from-scratch re-draw keeps: panel order and node identities.

    Relations are replaced by a sequential chain and long labels are shortened,
    which is exactly the drift the frozen-invariant path is meant to prevent.
    """
    clone = json.loads(json.dumps(figure))
    for panel in clone["panels"]:
        node_ids = [node["node_id"] for node in panel.get("nodes") or []]
        panel["arrows"] = [
            {"from": node_ids[index], "to": node_ids[index + 1], "relation": "link"}
            for index in range(len(node_ids) - 1)
        ]
        for node in panel.get("nodes") or []:
            label = node.get("label") or node["node_id"]
            if len(label) > NAIVE_LABEL_LIMIT:
                node["label"] = label[:NAIVE_LABEL_LIMIT] + "…"
    return clone


def naive_style(style, index):
    clone = json.loads(json.dumps(style))
    variants = sorted(clone["palette_variants"].keys())
    clone["palette_variant"] = variants[index % len(variants)]
    clone["active"] = clone["palette_variants"][clone["palette_variant"]]
    clone["font_family"] = [NAIVE_FONTS[index % len(NAIVE_FONTS)]]
    clone["stroke_width_px"] = dict(NAIVE_STROKES[index % len(NAIVE_STROKES)])
    return clone


def render_arm(case, style, figures, symbol_by_object, out_dir):
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for figure in figures:
        plan = layout_engine.build_figure(figure, case, style, symbol_by_object)
        text = svg_writer.render_svg(plan, style)
        path = out_dir / ("%s.svg" % figure["figure_id"])
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths


def measure(case, invariants, style_paths, style):
    """Return the three metrics plus the raw observations behind them."""
    invariant_by_id = {entry["figure_id"]: entry for entry in invariants["figures"]}
    expected_palette = {value.upper() for value in style["active"].values()}
    expected_font = spec.font_stack(style)
    expected_widths = {round(float(value), 2) for value in style["stroke_width_px"].values()}

    structure_fields = []
    text_fields = []
    style_fields = {"palette": [], "font_family": [], "stroke_widths": []}
    observations = []

    for figure in case["figures"]:
        figure_id = figure["figure_id"]
        path = style_paths[figure_id]
        probe = svg_probe.probe(path)
        expected = invariant_by_id[figure_id]

        panel_counts = {}
        for node in probe["nodes"]:
            panel_counts[node["panel_id"]] = panel_counts.get(node["panel_id"], 0) + 1
        relations = sorted([[arrow["from"], arrow["to"], arrow["relation"]] for arrow in probe["arrows"]])
        objects = {}
        for node in probe["nodes"]:
            objects[node["object_id"]] = objects.get(node["object_id"], 0) + 1

        fields = {
            "orientation": probe["root"]["orientation"] == invariants["canvas"]["orientation"],
            "canvas_size": [probe["root"]["width"], probe["root"]["height"]]
            == [invariants["canvas"]["width_px"], invariants["canvas"]["height_px"]],
            "panel_order": [panel["panel_id"] for panel in probe["panels"]] == expected["panel_order"],
            "node_count": panel_counts == expected["panel_node_counts"],
            "relations": relations == expected["relation_set"],
            "object_counts": objects == expected["object_counts"],
        }
        structure_fields.append(sum(1 for value in fields.values() if value) / float(len(fields)))

        expected_labels = {}
        for panel in figure["panels"]:
            for node in panel.get("nodes") or []:
                expected_labels[node["node_id"]] = node.get("label") or node["node_id"]
        by_node = {}
        for text in probe["texts"]:
            if "label" in text["cls"] and text["node_id"]:
                by_node.setdefault(text["node_id"], []).append(text["content"])
        matched = 0
        for node_id, label in expected_labels.items():
            rendered = " ".join(by_node.get(node_id, []))
            if normalize_label(rendered) == normalize_label(label):
                matched += 1
        text_fields.append(matched / float(len(expected_labels)))

        palette_hits = probe["fills"] | probe["strokes"]
        off_palette = sorted(color for color in palette_hits if color not in expected_palette | {"NONE"})
        style_fields["palette"].append(1.0 if not off_palette else 0.0)
        style_fields["font_family"].append(1.0 if probe["font_families"] == {expected_font} else 0.0)
        style_fields["stroke_widths"].append(1.0 if set(probe["stroke_widths"]) <= expected_widths else 0.0)

        observations.append(
            {
                "figure_id": figure_id,
                "structure_fields": fields,
                "labels_expected": len(expected_labels),
                "labels_exact": matched,
                "off_palette_colors": off_palette,
                "font_families": sorted(probe["font_families"]),
                "stroke_widths": sorted(probe["stroke_widths"]),
            }
        )

    style_consistency = sum(sum(values) / len(values) for values in style_fields.values()) / len(style_fields)
    return {
        "structure_fidelity": round(sum(structure_fields) / len(structure_fields), 4),
        "text_accuracy": round(sum(text_fields) / len(text_fields), 4),
        "style_consistency": round(style_consistency, 4),
        "observations": observations,
    }


def _default_report_path():
    """Gain report path outside the package: the package ships no reports/ dir."""
    temp_root = pathlib.Path(tempfile.mkdtemp(prefix="figure-series-style_gain_"))
    return temp_root / "gain_report.json"


def compare(case_paths, workdir, report_path=None, frozen=None):
    if isinstance(case_paths, (str, pathlib.Path)):
        case_paths = [case_paths]
    workdir = pathlib.Path(workdir)
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)

    per_case = []
    for index, case_path in enumerate(case_paths):
        per_case.append(_compare_one(case_path, workdir / ("case_%02d" % index), frozen=frozen))
    frozen_label = None
    if frozen:
        frozen_style = spec.load_frozen_snapshot(frozen)["style"]
        frozen_label = "frozen_style_digest:" + svg_writer.style_digest(frozen_style)

    aggregate = {"skill": {}, "naive": {}, "gain": {}}
    for arm in ("skill", "naive", "gain"):
        for metric in ("structure_fidelity", "text_accuracy", "style_consistency"):
            values = [entry[arm][metric] for entry in per_case]
            aggregate[arm][metric] = round(sum(values) / len(values), 4)

    report = {
        "cases": [entry["case_id"] for entry in per_case],
        "evaluation_mode": "non_agent_scripted_baseline",
        "agent_arms_executed": False,
        "usage_gain_is_agent_gain": False,
        "honesty_note": (
            "Both arms are scripts shipped in this package: skill = frozen-style render path, "
            "naive = scripted re-draw simulation. No real Agent arm and no image model were "
            "executed. The gain values are script-vs-script baseline deltas; they are not real "
            "Agent usage gain, not model quality evidence and not a platform score."
        ),
        # Portable label only (never a path, not even a directory name): a digest
        # of the frozen style keeps the shipped report reproducible from any
        # snapshot location and across machines.
        "frozen_source": frozen_label,
        "simulation_note": (
            "naive arm = same renderer fed the inputs of a from-scratch re-draw "
            "(no frozen style, sequential arrows, labels re-written and truncated). "
            "Both arms are measured from written SVG files by the same probe; the "
            "numbers describe this controlled simulation, not any specific model. "
            "text_accuracy compares whitespace-insensitively because wrapping "
            "inserts line breaks that the source text does not contain."
        ),
        "per_case": per_case,
        "aggregate": aggregate,
    }
    report_path = pathlib.Path(report_path) if report_path else _default_report_path()
    spec.write_json(report_path, report)
    report["report_path"] = str(report_path)
    return report


def _compare_one(case_path, workdir, frozen=None):
    case = spec.load_case(case_path)
    if frozen:
        snapshot = spec.load_frozen_snapshot(frozen)
        style = spec.resolve_style(case, frozen=snapshot["style"])
        asset_map = spec.build_asset_map(case, spec.load_symbols(), frozen=snapshot["asset_map"])
    else:
        style = spec.resolve_style(case)
        asset_map = spec.build_asset_map(case, spec.load_symbols())
    invariants = spec.build_invariants(case)
    symbol_by_object = {entry["object_id"]: entry["symbol"] for entry in asset_map["entries"]}
    naive_source_style = style if not frozen else spec.resolve_style(case)

    skill_paths = {}
    for figure in case["figures"]:
        plan = layout_engine.build_figure(figure, case, style, symbol_by_object)
        text = svg_writer.render_svg(plan, style)
        path = workdir / "skill" / ("%s.svg" % figure["figure_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        skill_paths[figure["figure_id"]] = path

    naive_figures = [naive_figure(figure) for figure in case["figures"]]
    naive_paths = {}
    for index, figure in enumerate(naive_figures):
        variant_style = naive_style(naive_source_style, index)
        plan = layout_engine.build_figure(figure, case, variant_style, symbol_by_object)
        text = svg_writer.render_svg(plan, variant_style)
        path = workdir / "naive" / ("%s.svg" % figure["figure_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        naive_paths[figure["figure_id"]] = path

    skill_metrics = measure(case, invariants, skill_paths, style)
    naive_metrics = measure(case, invariants, naive_paths, style)
    return {
        "case_id": case["case_id"],
        "skill_style_reused_from_frozen": bool(style.get("reused_from_frozen")),
        "skill_style_digest": svg_writer.style_digest(style),
        "skill": {key: value for key, value in skill_metrics.items() if key != "observations"},
        "naive": {key: value for key, value in naive_metrics.items() if key != "observations"},
        "gain": {
            "structure_fidelity": round(skill_metrics["structure_fidelity"] - naive_metrics["structure_fidelity"], 4),
            "text_accuracy": round(skill_metrics["text_accuracy"] - naive_metrics["text_accuracy"], 4),
            "style_consistency": round(skill_metrics["style_consistency"] - naive_metrics["style_consistency"], 4),
        },
        "observations": {"skill": skill_metrics["observations"], "naive": naive_metrics["observations"]},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare naive re-draw against the frozen-style path")
    parser.add_argument("--case", required=True, nargs="+", help="one or more case files")
    parser.add_argument("--workdir", default="tmp/baseline")
    parser.add_argument("--report", default=None)
    parser.add_argument("--frozen", default=None, help="frozen series snapshot used by the skill arm")
    args = parser.parse_args(argv)

    try:
        report = compare(args.case, args.workdir, args.report, frozen=args.frozen)
    except spec.SpecError as exc:
        print(json.dumps({"status": "spec_error", "message": str(exc)}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {
                "cases": report["cases"],
                "evaluation_mode": report["evaluation_mode"],
                "aggregate": report["aggregate"],
                "report": report["report_path"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())