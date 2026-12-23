#!/usr/bin/env python3
"""Post-render verification: invariants diff + style diff.

Usage:
    python style_check.py --case case.json --out out/ [--report out/diff_report.json]

Exit codes:
    0  every check passed
    1  at least one check failed (details in diff_report.json)
    2  missing artefacts (case not rendered yet)
"""

import argparse
import json
import math
import pathlib
import sys

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

from lib import series, spec, svg_probe, textmetrics  # noqa: E402

SHRINK_STEPS = (1.0, 0.95, 0.9, 0.85, 0.8)


def _ok(name, expected, actual, extra=None):
    check = {"name": name, "status": "pass", "expected": expected, "actual": actual}
    if extra:
        check.update(extra)
    return check


def _fail(name, expected, actual, extra=None):
    check = {"name": name, "status": "fail", "expected": expected, "actual": actual}
    if extra:
        check.update(extra)
    return check


def _allowed_font_sizes(style):
    allowed = []
    for key, pt in style["font_scale_pt"].items():
        base = spec.pt_to_px(pt, style["dpi"])
        for factor in SHRINK_STEPS:
            allowed.append(round(base * factor, 2))
    return sorted(set(allowed))


def _looks_char_split(family):
    """Detect a font-family that was built by iterating a string.

    The defect signature is a comma-separated list of single-letter tokens,
    e.g. ``A, r, i, a, l`` for ``Arial``.  A real multi-family stack has
    multi-character family names and does not match this test.
    """
    parts = [part.strip() for part in str(family).split(",")]
    return len(parts) >= 3 and all(len(part) == 1 and part.isalpha() for part in parts)


def _hex_to_lab(value):
    value = value.lstrip("#")
    rgb = [int(value[index:index + 2], 16) / 255.0 for index in (0, 2, 4)]

    def linear(channel):
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = [linear(channel) for channel in rgb]
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def pivot(t):
        return t ** (1.0 / 3.0) if t > 0.008856 else 7.787 * t + 16.0 / 116.0

    fx, fy, fz = pivot(x), pivot(y), pivot(z)
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


def delta_e_2000(hex_a, hex_b):
    """CIEDE2000, following Sharma, Wu & Dalal (2005), eq. 1-22.

    Reference implementation: `colour-science/colour` `delta_E_CIE2000`;
    the numeric constants below are the published ones, not fitted here.
    """
    l1, a1, b1 = _hex_to_lab(hex_a)
    l2, a2, b2 = _hex_to_lab(hex_b)
    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    c_bar = (c1 + c2) / 2.0
    g = 0.5 * (1.0 - math.sqrt(c_bar ** 7 / (c_bar ** 7 + 25.0 ** 7))) if c_bar else 0.0
    ap1 = (1.0 + g) * a1
    ap2 = (1.0 + g) * a2
    cp1 = math.hypot(ap1, b1)
    cp2 = math.hypot(ap2, b2)
    hp1 = math.degrees(math.atan2(b1, ap1)) % 360.0
    hp2 = math.degrees(math.atan2(b2, ap2)) % 360.0
    delta_l = l2 - l1
    delta_c = cp2 - cp1
    if cp1 * cp2 == 0:
        delta_h_deg = 0.0
    else:
        delta_h_deg = (hp2 - hp1 + 540.0) % 360.0 - 180.0
    delta_h = 2.0 * math.sqrt(cp1 * cp2) * math.sin(math.radians(delta_h_deg / 2.0))
    l_bar = (l1 + l2) / 2.0
    cp_bar = (cp1 + cp2) / 2.0
    if cp1 * cp2 == 0:
        hp_bar = hp1 + hp2
    elif abs(hp1 - hp2) <= 180.0:
        hp_bar = (hp1 + hp2) / 2.0
    elif hp1 + hp2 < 360.0:
        hp_bar = (hp1 + hp2 + 360.0) / 2.0
    else:
        hp_bar = (hp1 + hp2 - 360.0) / 2.0
    t = (
        1.0
        - 0.17 * math.cos(math.radians(hp_bar - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * hp_bar))
        + 0.32 * math.cos(math.radians(3.0 * hp_bar + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * hp_bar - 63.0))
    )
    delta_theta = 30.0 * math.exp(-(((hp_bar - 275.0) / 25.0) ** 2))
    rc = 2.0 * math.sqrt(cp_bar ** 7 / (cp_bar ** 7 + 25.0 ** 7)) if cp_bar else 0.0
    sl = 1.0 + 0.015 * (l_bar - 50.0) ** 2 / math.sqrt(20.0 + (l_bar - 50.0) ** 2)
    sc = 1.0 + 0.045 * cp_bar
    sh = 1.0 + 0.015 * cp_bar * t
    rt = -math.sin(math.radians(2.0 * delta_theta)) * rc
    return math.sqrt(
        (delta_l / sl) ** 2
        + (delta_c / sc) ** 2
        + (delta_h / sh) ** 2
        + rt * (delta_c / sc) * (delta_h / sh)
    )


def palette_contrast(palette):
    keys = ("primary", "secondary", "accent")
    pairs = []
    for index, first in enumerate(keys):
        for second in keys[index + 1:]:
            pairs.append(
                {
                    "pair": [first, second],
                    "delta_e_2000": round(delta_e_2000(palette[first], palette[second]), 3),
                }
            )
    worst = min(pairs, key=lambda item: item["delta_e_2000"])
    return {
        "pairs": pairs,
        "minimum": worst,
        "threshold": 10.0,
        "threshold_source": (
            "Brychtova & Coltekin (2015/2016): CIEDE2000 dE00=10 is a safe "
            "same/different threshold for graphical marks; used as a floor, not a quality score"
        ),
    }


def check(case_path, out_dir, report_path=None, frozen_dir=None):
    case = spec.load_case(case_path)
    frozen_style_path = (pathlib.Path(frozen_dir) / "style.json") if frozen_dir else None
    if frozen_style_path is not None and frozen_style_path.exists():
        style = spec.resolve_style(case, frozen=json.loads(frozen_style_path.read_text(encoding="utf-8")))
    else:
        style = spec.resolve_style(case)
    out_dir = pathlib.Path(out_dir)
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit("manifest.json missing: run render_series.py first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    invariants = json.loads((out_dir / "invariants.json").read_text(encoding="utf-8"))
    asset_map = json.loads((out_dir / "asset_map.json").read_text(encoding="utf-8"))

    if case.get("style_ref", {}).get("palette_variant"):
        style["palette_variant"] = case["style_ref"]["palette_variant"]
    palette = style["palette_variants"][manifest.get("palette_variant", style["palette_variant"])]
    allowed_colors = {value.upper() for value in palette.values()} | {"NONE"}
    expected_font = spec.font_stack(style)
    expected_widths = {round(float(value), 2) for value in style["stroke_width_px"].values()}
    allowed_sizes = _allowed_font_sizes(style)

    checks = []
    per_figure_assets = {}
    for entry in asset_map["entries"]:
        for occurrence in entry["occurrences"]:
            bucket = per_figure_assets.setdefault(occurrence["figure_id"], {})
            bucket[entry["object_id"]] = bucket.get(entry["object_id"], 0) + 1

    invariant_by_id = {entry["figure_id"]: entry for entry in invariants["figures"]}
    probe_by_figure = {}

    for figure_report in manifest["figures"]:
        figure_id = figure_report["figure_id"]
        probe = svg_probe.probe(figure_report["svg"])
        probe_by_figure[figure_id] = probe
        expected = invariant_by_id[figure_id]
        label = "figure:%s" % figure_id

        checks.append(
            _ok("%s/orientation" % label, invariants["canvas"]["orientation"], probe["root"]["orientation"])
            if probe["root"]["orientation"] == invariants["canvas"]["orientation"]
            else _fail("%s/orientation" % label, invariants["canvas"]["orientation"], probe["root"]["orientation"])
        )

        expected_canvas = [invariants["canvas"]["width_px"], invariants["canvas"]["height_px"]]
        actual_canvas = [probe["root"]["width"], probe["root"]["height"]]
        checks.append(
            _ok("%s/canvas_size" % label, expected_canvas, actual_canvas)
            if actual_canvas == expected_canvas
            else _fail("%s/canvas_size" % label, expected_canvas, actual_canvas)
        )

        panel_order = [panel["panel_id"] for panel in probe["panels"]]
        checks.append(
            _ok("%s/panel_order" % label, expected["panel_order"], panel_order)
            if panel_order == expected["panel_order"]
            else _fail("%s/panel_order" % label, expected["panel_order"], panel_order)
        )

        panel_counts = {}
        for node in probe["nodes"]:
            panel_counts[node["panel_id"]] = panel_counts.get(node["panel_id"], 0) + 1
        checks.append(
            _ok("%s/node_count_per_panel" % label, expected["panel_node_counts"], panel_counts)
            if panel_counts == expected["panel_node_counts"]
            else _fail("%s/node_count_per_panel" % label, expected["panel_node_counts"], panel_counts)
        )

        actual_relations = sorted([[arrow["from"], arrow["to"], arrow["relation"]] for arrow in probe["arrows"]])
        checks.append(
            _ok("%s/relations" % label, expected["relation_set"], actual_relations)
            if actual_relations == expected["relation_set"]
            else _fail("%s/relations" % label, expected["relation_set"], actual_relations)
        )

        actual_objects = {}
        for node in probe["nodes"]:
            actual_objects[node["object_id"]] = actual_objects.get(node["object_id"], 0) + 1
        expected_objects = per_figure_assets.get(figure_id, {})
        checks.append(
            _ok("%s/object_counts" % label, expected_objects, actual_objects)
            if actual_objects == expected_objects
            else _fail("%s/object_counts" % label, expected_objects, actual_objects)
        )

        node_ids = sorted(node["node_id"] for node in probe["nodes"])
        checks.append(
            _ok("%s/node_ids" % label, sorted(expected["node_order"]), node_ids)
            if node_ids == sorted(expected["node_order"])
            else _fail("%s/node_ids" % label, sorted(expected["node_order"]), node_ids)
        )

        off_palette = sorted(color for color in (probe["fills"] | probe["strokes"]) if color not in allowed_colors)
        checks.append(
            _ok("%s/palette" % label, sorted(allowed_colors), sorted(probe["fills"] | probe["strokes"]))
            if not off_palette
            else _fail(
                "%s/palette" % label,
                sorted(allowed_colors),
                sorted(probe["fills"] | probe["strokes"]),
                {"off_palette": off_palette},
            )
        )

        checks.append(
            _ok("%s/stroke_widths" % label, sorted(expected_widths), sorted(probe["stroke_widths"]))
            if set(probe["stroke_widths"]) <= expected_widths
            else _fail(
                "%s/stroke_widths" % label,
                sorted(expected_widths),
                sorted(probe["stroke_widths"]),
                {"unexpected": sorted(set(probe["stroke_widths"]) - expected_widths)},
            )
        )

        families = {family for family in probe["font_families"] if family}
        expected_key = spec.font_family_key(expected_font)
        actual_keys = {spec.font_family_key(family) for family in families}
        checks.append(
            _ok("%s/font_family" % label, expected_font, sorted(families))
            if actual_keys == {expected_key}
            else _fail("%s/font_family" % label, expected_font, sorted(families))
        )
        split_families = sorted(family for family in (families | {expected_font}) if _looks_char_split(family))
        checks.append(
            _ok("%s/font_family_integrity" % label, "complete family names", sorted(families))
            if not split_families
            else _fail(
                "%s/font_family_integrity" % label,
                "complete family names",
                sorted(families),
                {"character_split": split_families},
            )
        )

        bad_sizes = sorted(
            size for size in probe["font_sizes"] if not any(abs(size - allowed) <= 0.05 for allowed in allowed_sizes)
        )
        checks.append(
            _ok("%s/font_size_ladder" % label, "within style ladder", sorted(probe["font_sizes"]))
            if not bad_sizes
            else _fail(
                "%s/font_size_ladder" % label,
                "within style ladder",
                sorted(probe["font_sizes"]),
                {"outside_ladder": bad_sizes},
            )
        )

        missing_labels = []
        overflowing = []
        labels_by_node = {}
        for text in probe["texts"]:
            if "label" not in text["cls"] or not text["node_id"]:
                continue
            labels_by_node.setdefault(text["node_id"], []).append(text)
        for node in probe["nodes"]:
            texts = labels_by_node.get(node["node_id"]) or []
            if not texts:
                missing_labels.append(node["node_id"])
                continue
            widest = max(textmetrics.text_width(text["content"], text["size"], style["text_width_safety"]) for text in texts)
            if widest > node["w"] + 0.5:
                overflowing.append({"node_id": node["node_id"], "label_width": round(widest, 2), "box_width": node["w"]})
        checks.append(
            _ok("%s/labels_present" % label, "every node has a text label", "ok")
            if not missing_labels
            else _fail("%s/labels_present" % label, "every node has a text label", missing_labels)
        )
        checks.append(
            _ok("%s/label_fit" % label, "label width within node box", "ok")
            if not overflowing
            else _fail("%s/label_fit" % label, "label width within node box", overflowing)
        )

    checks.extend(series.cross_figure_checks(probe_by_figure, has_reference=bool(frozen_dir)))
    checks.extend(
        series.global_style_checks(
            probe_by_figure,
            node_floor=(style.get("node_min_width_px"), style.get("node_min_height_px")),
        )
    )
    checks.extend(series.alignment_checks(case, asset_map, probe_by_figure))

    contrast = palette_contrast(palette)
    minimum = contrast["minimum"]
    checks.append(
        _ok(
            "palette_delta_e",
            "CIEDE2000 >= %.1f for primary/secondary/accent pairs" % contrast["threshold"],
            minimum,
            {
                "pairs": contrast["pairs"],
                "formula": "CIEDE2000 (Sharma, Wu & Dalal 2005)",
                "threshold_source": contrast["threshold_source"],
            },
        )
        if minimum["delta_e_2000"] >= contrast["threshold"]
        else _fail(
            "palette_delta_e",
            "CIEDE2000 >= %.1f for primary/secondary/accent pairs" % contrast["threshold"],
            minimum,
            {
                "pairs": contrast["pairs"],
                "formula": "CIEDE2000 (Sharma, Wu & Dalal 2005)",
                "threshold_source": contrast["threshold_source"],
            },
        )
    )

    for figure_report in manifest["figures"]:
        figure_id = figure_report["figure_id"]
        expected_sig = (invariant_by_id.get(figure_id) or {}).get("layout_signature")
        actual_sig = figure_report.get("layout_signature")
        if expected_sig and actual_sig and expected_sig == actual_sig:
            checks.append(
                _ok("figure:%s/layout_signature" % figure_id, expected_sig, actual_sig)
            )
        else:
            checks.append(
                _fail(
                    "figure:%s/layout_signature" % figure_id,
                    expected_sig,
                    actual_sig,
                    {"reason": "layout_signature_missing_or_mismatch"},
                )
            )

    if frozen_dir:
        frozen_path = pathlib.Path(frozen_dir) / "style.json"
        frozen_assets_path = pathlib.Path(frozen_dir) / "asset_map.json"
        if not frozen_path.exists() or not frozen_assets_path.exists():
            checks.append(_fail("frozen/style_identity", "frozen style.json + asset_map.json", "missing in %s" % frozen_dir))
        else:
            frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
            frozen_assets = json.loads(frozen_assets_path.read_text(encoding="utf-8"))
            keys = ("palette_variant", "font_family", "font_scale_pt", "stroke_width_px", "dpi")
            frozen_view = {key: frozen.get(key) for key in keys}
            used_view = {key: style.get(key) for key in keys}

            def _same_key(key):
                if key == "font_family":
                    return spec.font_family_key(frozen_view[key]) == spec.font_family_key(used_view[key])
                return frozen_view[key] == used_view[key]

            same = all(_same_key(key) for key in keys)
            mismatched = [key for key in keys if not _same_key(key)]
            checks.append(
                _ok("frozen/style_identity", frozen_view, used_view)
                if same
                else _fail("frozen/style_identity", frozen_view, used_view, {"mismatched_keys": mismatched})
            )
            active_expected = frozen.get("active")
            checks.append(
                _ok("frozen/active_palette", active_expected, palette)
                if active_expected == palette
                else _fail("frozen/active_palette", active_expected, palette)
            )
            checks.extend(
                series.frozen_reference_checks(
                    probe_by_figure,
                    frozen,
                    frozen_assets,
                    style,
                    allowed_sizes,
                    new_objects={
                        entry["object_id"] for entry in asset_map["entries"] if entry.get("origin") == "new"
                    },
                )
            )

    failed = [check for check in checks if check["status"] == "fail"]
    report = {
        "case_id": case["case_id"],
        "checks": checks,
        "summary": {
            "total": len(checks),
            "passed": len(checks) - len(failed),
            "failed": len(failed),
            "failed_names": [check["name"] for check in failed],
        },
        "status": "pass" if not failed else "fail",
    }
    report["style_validation"] = summarize_style_validation(
        report,
        scope="standalone_style_check",
        backend="svg_vector",
        image_model_executed=False,
        model_backend_status="not_applicable",
        reason="style_consistency_checks_%s:standalone_style_check" % ("passed" if report["status"] == "pass" else "failed"),
        manifest=manifest,
        invariants=invariants,
    )
    report_path = pathlib.Path(report_path) if report_path else out_dir / "diff_report.json"
    spec.write_json(report_path, report)
    return report


_PER_FIGURE_STYLE_SUFFIXES = {
    "palette",
    "stroke_widths",
    "font_family",
    "font_family_integrity",
    "font_size_ladder",
}
_PER_FIGURE_STRUCTURE_SUFFIXES = {
    "orientation",
    "canvas_size",
    "panel_order",
    "node_count_per_panel",
    "relations",
    "object_counts",
    "node_ids",
    "labels_present",
    "label_fit",
}


def _style_check_category(name):
    if name.startswith("figure:"):
        suffix = name.split("/", 1)[1] if "/" in name else name
        if suffix in _PER_FIGURE_STYLE_SUFFIXES:
            return "figure_style_attributes"
        if suffix == "layout_signature":
            return "layout_signature"
        if suffix in _PER_FIGURE_STRUCTURE_SUFFIXES:
            return "structure_and_layout"
        return "other"
    if name.startswith("series/object:") or name == "series/shared_objects":
        return "object_cross_figure"
    if name.startswith("global/"):
        return "global_style"
    if name.startswith("ids/"):
        return "ids_three_way"
    if name in ("palette_delta_e", "output/font_family_integrity"):
        return "palette_and_output"
    if name.startswith("frozen/"):
        return "frozen_style"
    return "other"


def summarize_style_validation(
    report,
    scope,
    backend,
    image_model_executed,
    model_backend_status,
    reason,
    audit_report=None,
    manifest=None,
    invariants=None,
    status_override=None,
):
    """Build per-check expected/actual/status evidence for the style audit.

    The same function is used for vector fallback, controlled generator,
    image-model and external-artifact outputs; only the declared scope fields
    differ. The status is always derived from actual checks (never a fixed
    placeholder).
    """
    categories = {}
    checks_out = []
    for check in report.get("checks") or []:
        name = str(check.get("name"))
        category = _style_check_category(name)
        item = {
            "name": name,
            "category": category,
            "status": check.get("status"),
            "expected": check.get("expected"),
            "actual": check.get("actual"),
        }
        if check.get("detail") is not None:
            item["detail"] = check.get("detail")
        checks_out.append(item)
        bucket = categories.setdefault(category, {"status": "pass", "total": 0, "passed": 0, "failed": 0, "failed_names": [], "checks": []})
        bucket["total"] += 1
        budget = bucket["checks"]
        budget.append({key: item[key] for key in ("name", "status", "expected", "actual") if key in item})
        if item["status"] == "pass":
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1
            bucket["failed_names"].append(name)
            bucket["status"] = "fail"
    failed_checks = [item for item in checks_out if item["status"] != "pass"]
    derived_status = "pass" if (report.get("status") == "pass" and not failed_checks) else "fail"
    if status_override in ("pass", "fail"):
        derived_status = status_override
    layout_rows = []
    if manifest and invariants:
        invariant_by_id = {entry.get("figure_id"): entry for entry in invariants.get("figures") or []}
        manifest_by_id = {entry.get("figure_id"): entry for entry in manifest.get("figures") or []}
        consistency_sigs = ((audit_report or {}).get("summary") or {}).get("layout_signatures") or {}
        for figure_id in sorted(set(invariant_by_id) | set(manifest_by_id)):
            expected_sig = (invariant_by_id.get(figure_id) or {}).get("layout_signature")
            actual_sig = (manifest_by_id.get(figure_id) or {}).get("layout_signature")
            consistency_sig = consistency_sigs.get(figure_id)
            consistent = bool(
                expected_sig
                and actual_sig
                and expected_sig == actual_sig
                and (consistency_sig is None or consistency_sig == actual_sig)
            )
            layout_rows.append(
                {
                    "figure_id": figure_id,
                    "expected": expected_sig,
                    "actual": actual_sig,
                    "consistency_report": consistency_sig,
                    "status": "pass" if consistent else "fail",
                }
            )
    if any(row["status"] == "fail" for row in layout_rows):
        derived_status = "fail"
    audit_failed = [
        item.get("parameter")
        for item in (audit_report or {}).get("deviations") or []
        if item.get("status") == "fail"
    ]
    return {
        "status": derived_status,
        "scope": scope,
        "backend": backend,
        "image_model_executed": bool(image_model_executed),
        "model_backend_status": model_backend_status,
        "reason": reason,
        "checks_total": len(checks_out),
        "checks_passed": len(checks_out) - len(failed_checks),
        "checks_failed": len(failed_checks),
        "failed_names": [item["name"] for item in failed_checks],
        "categories": categories,
        "layout_signatures": layout_rows,
        "audit": {
            "consistency_status": (audit_report or {}).get("status"),
            "failed_parameters": audit_failed,
        },
        "checks": checks_out,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Diff rendered figures against invariants and style")
    parser.add_argument("--case", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", default=None)
    parser.add_argument("--frozen", default=None, help="directory holding the frozen series style/asset snapshot")
    args = parser.parse_args(argv)

    report = check(args.case, args.out, args.report, args.frozen)
    print(
        json.dumps(
            {
                "status": report["status"],
                "summary": report["summary"],
                "report": args.report or str(pathlib.Path(args.out) / "diff_report.json"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())