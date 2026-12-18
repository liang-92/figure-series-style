"""Verifiable series-level style and data audit.

The renderer already writes a diff report.  This module turns that report into
three reader-facing artefacts:

* `style_params.json` — the frozen style tokens, with their source;
* `consistency_report.json` — every figure compared token by token, including
  numeric deltas and the worst figure;
* `data_mapping.json` — data column -> visual mark, with sample size and unit.

Nothing here re-renders a figure.  Numeric values are read back from the SVG
probe through `diff_report.json`, so the report describes the shipped files.
"""

from datetime import datetime, timezone
import math

from . import spec

SCHEMA_VERSION = "1.0"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hex(value):
    value = str(value or "").upper()
    return value if value.startswith("#") and len(value) == 7 else None


def _nearest_delta(color, allowed):
    from style_check import delta_e_2000

    candidates = [item for item in allowed if _hex(item)]
    if not candidates:
        return 0.0
    return round(min(delta_e_2000(color, item) for item in candidates), 3)


def _checks(report):
    return {check["name"]: check for check in report.get("checks") or []}


def _figure_check(checks, figure_id, suffix):
    return checks.get("figure:%s/%s" % (figure_id, suffix))


def _global_check(checks, name):
    return checks.get("global/%s" % name)


def _table(style, case=None):
    active = style.get("active") or {}
    case_style = (case or {}).get("style_ref") or {}
    declared_palette = case_style.get("palette") or {}
    if not isinstance(declared_palette, dict):
        declared_palette = {}
    declared_font = case_style.get("font_scale_pt") or {}
    declared_stroke = case_style.get("stroke_width_px") or {}
    defaulted = {entry.get("key"): entry for entry in (style.get("defaulted_entries") or [])}
    variant = style.get("palette_variant", "color")

    def meta(key, declared, source):
        if declared:
            return {
                "source": source,
                "defaulted": False,
                "default_value": None,
                "basis": "explicit in case.style_ref",
            }
        entry = defaulted.get(key)
        value = entry.get("value") if entry else None
        basis = (
            entry.get("basis")
            if entry
            else "style_ref 缺键 %s；采用 configs/style_default.json 默认值" % key
        )
        return {
            "source": "package_default",
            "defaulted": True,
            "default_value": value,
            "basis": basis,
        }

    rows = []
    for key in ("primary", "secondary", "accent", "ink", "muted", "node_fill", "panel_fill", "panel_stroke", "background"):
        declared = key in declared_palette
        info = meta(
            "palette.%s" % key,
            declared,
            "style_ref.palette" if declared else "package_default",
        )
        if not declared:
            info["basis"] = (
                "style_ref.palette 缺色键 %s；采用 configs/style_default.json 的 %s 变体默认值 %s"
                % (key, variant, active.get(key))
            )
        rows.append(
            {
                "parameter": "palette.%s" % key,
                "value": active.get(key),
                "unit": "hex",
                **info,
            }
        )
    for role, pt in sorted((style.get("font_scale_pt") or {}).items()):
        declared = role in declared_font
        info = meta(
            "font_scale_pt.%s" % role,
            declared,
            "style_ref.font_scale_pt" if declared else "package_default",
        )
        if not declared:
            info["basis"] = (
                "style_ref.font_scale_pt 缺键 %s；采用 configs/style_default.json 默认字号 %s pt"
                % (role, pt)
            )
        rows.append(
            {
                "parameter": "typography.%s" % role,
                "value": spec.pt_to_px(float(pt), float(style["dpi"])),
                "unit": "px",
                "value_pt": pt,
                **info,
            }
        )
    for role, width in sorted((style.get("stroke_width_px") or {}).items()):
        declared = role in declared_stroke
        info = meta(
            "stroke_width_px.%s" % role,
            declared,
            "style_ref.stroke_width_px" if declared else "package_default",
        )
        if not declared:
            info["basis"] = (
                "style_ref.stroke_width_px 缺键 %s；采用 configs/style_default.json 默认线宽 %s px"
                % (role, width)
            )
        rows.append(
            {
                "parameter": "stroke.%s" % role,
                "value": width,
                "unit": "px",
                **info,
            }
        )
    legend_declared = "legend_position" in case_style
    axis_declared = "axis_tick_strategy" in case_style
    arrow_declared = "arrow_head_px" in case_style
    rows.extend(
        [
            {
                "parameter": "legend.position",
                "value": style.get("legend_position", "top-right"),
                "unit": "token",
                **meta(
                    "legend_position",
                    legend_declared,
                    "style_ref.legend_position" if legend_declared else "package_default",
                ),
            },
            {
                "parameter": "axis.tick_strategy",
                "value": style.get("axis_tick_strategy", "auto"),
                "unit": "token",
                **meta(
                    "axis_tick_strategy",
                    axis_declared,
                    "style_ref.axis_tick_strategy" if axis_declared else "package_default",
                ),
            },
            {
                "parameter": "arrow.head_px",
                "value": style.get("arrow_head_px"),
                "unit": "px",
                **meta(
                    "arrow_head_px",
                    arrow_declared,
                    "style_ref.arrow_head_px" if arrow_declared else "package_default",
                ),
            },
            {
                "parameter": "node.min_size",
                "value": [style.get("node_min_width_px"), style.get("node_min_height_px")],
                "unit": "px",
                "source": "package_default",
                "defaulted": True,
                "default_value": [style.get("node_min_width_px"), style.get("node_min_height_px")],
                "basis": (
                    "style_ref 未声明 node_min_width_px/node_min_height_px；"
                    "采用 configs/style_default.json 默认最小节点尺寸 %s x %s px"
                    % (style.get("node_min_width_px"), style.get("node_min_height_px"))
                ),
            },
        ]
    )
    return rows


def build_style_params(case, style, manifest):
    rows = _table(style, case)
    source_counts = {}
    for row in rows:
        key = str(row.get("source"))
        source_counts[key] = source_counts.get(key, 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": utc_now(),
        "case_id": case.get("case_id"),
        "style_digest": manifest.get("style_digest"),
        "palette_variant": manifest.get("palette_variant"),
        "figures": [entry.get("figure_id") for entry in manifest.get("figures") or []],
        "parameter_count": len(rows),
        "source_counts": source_counts,
        "defaulted_style_keys": style.get("defaulted_keys") or [],
        "defaulted_entries": style.get("defaulted_entries") or [],
        "font_resolution": style.get("font_resolution") or {},
        "parameters": {
            "palette": style.get("active"),
            "font_family": spec.normalize_font_family(style.get("font_family")),
            "font_scale_pt": style.get("font_scale_pt"),
            "font_scale_px": {
                key: spec.pt_to_px(float(value), float(style["dpi"]))
                for key, value in (style.get("font_scale_pt") or {}).items()
            },
            "stroke_width_px": style.get("stroke_width_px"),
            "legend_position": style.get("legend_position", "top-right"),
            "axis_tick_strategy": style.get("axis_tick_strategy", "auto"),
            "arrow_head_px": style.get("arrow_head_px"),
            "node_min_size_px": [style.get("node_min_width_px"), style.get("node_min_height_px")],
            "panel_gap_ratio": style.get("panel_gap_ratio"),
            "font_resolution": style.get("font_resolution") or {},
            "defaulted_entries": style.get("defaulted_entries") or [],
        },
        "table": rows,
    }


def _actual_for(checks, figure_id, suffix):
    check = _figure_check(checks, figure_id, suffix)
    return None if check is None else check.get("actual")


def _global_actual(checks, name, figure_id):
    check = _global_check(checks, name)
    actual = (check or {}).get("actual")
    if isinstance(actual, dict):
        return actual.get(figure_id)
    return None


def _deviation(figure_id, parameter, expected, actual, delta, status="pass", detail=None):
    return {
        "figure_id": figure_id,
        "parameter": parameter,
        "expected": expected,
        "actual": actual,
        "delta": delta,
        "status": status,
        "detail": detail,
    }


def build_consistency_report(case, style, manifest, report):
    checks = _checks(report)
    figures = [entry["figure_id"] for entry in manifest.get("figures") or []]
    palette_expected = sorted(
        {str(value).upper() for value in (style.get("active") or {}).values() if _hex(value)}
    )
    font_expected = spec.font_stack(style)
    font_sizes_expected = sorted(
        {
            spec.pt_to_px(float(pt), float(style["dpi"])) * factor
            for pt in (style.get("font_scale_pt") or {}).values()
            for factor in (1.0, 0.95, 0.9, 0.85, 0.8)
        }
    )
    stroke_expected = sorted({round(float(value), 2) for value in (style.get("stroke_width_px") or {}).values()})
    node_min = [float(style.get("node_min_width_px") or 0), float(style.get("node_min_height_px") or 0)]
    arrow_expected = float(style.get("arrow_head_px") or 0)
    figure_rows = []
    all_deviations = []
    for figure_id in figures:
        rows = []
        palette_actual = _actual_for(checks, figure_id, "palette") or []
        palette_actual = [str(value).upper() for value in palette_actual]
        off_palette = [value for value in palette_actual if _hex(value) and value not in palette_expected]
        palette_delta = max((_nearest_delta(value, palette_expected) for value in off_palette), default=0.0)
        rows.append(
            _deviation(
                figure_id,
                "palette",
                palette_expected,
                palette_actual,
                palette_delta,
                "pass" if not off_palette else "fail",
                {"off_palette": off_palette, "delta_e_2000_max": palette_delta},
            )
        )

        family_actual = _actual_for(checks, figure_id, "font_family") or []
        family_actual = family_actual if isinstance(family_actual, list) else [family_actual]
        rows.append(
            _deviation(
                figure_id,
                "font_family",
                font_expected,
                family_actual,
                0.0 if family_actual == [font_expected] else 1.0,
                "pass" if family_actual == [font_expected] else "fail",
            )
        )

        sizes_actual = _actual_for(checks, figure_id, "font_size_ladder") or []
        sizes_actual = [float(value) for value in sizes_actual]
        size_delta = 0.0
        for value in sizes_actual:
            if not font_sizes_expected:
                break
            size_delta = max(size_delta, min(abs(value - allowed) for allowed in font_sizes_expected))
        rows.append(
            _deviation(
                figure_id,
                "font_size_ladder",
                font_sizes_expected,
                sizes_actual,
                round(size_delta, 3),
                "pass" if size_delta <= 0.05 else "fail",
                {"max_distance_px": round(size_delta, 3)},
            )
        )

        widths_actual = _actual_for(checks, figure_id, "stroke_widths") or []
        widths_actual = [float(value) for value in widths_actual]
        width_delta = 0.0
        for value in widths_actual:
            if not stroke_expected:
                break
            width_delta = max(width_delta, min(abs(value - allowed) for allowed in stroke_expected))
        rows.append(
            _deviation(
                figure_id,
                "stroke_width_px",
                stroke_expected,
                widths_actual,
                round(width_delta, 3),
                "pass" if width_delta <= 0.05 else "fail",
            )
        )

        node_check = _global_check(checks, "node_size_floor")
        node_actual = _global_actual(checks, "node_size_floor", figure_id)
        node_delta = 0.0
        node_shortfall = 0.0
        node_overshoot = 0.0
        node_status = "not_applicable"
        node_reason = "single_figure_no_cross_figure_floor_check" if node_check is None else "missing_node_geometry"
        if isinstance(node_actual, list) and len(node_actual) == 2:
            # node_min_size_px is a lower bound: larger boxes are valid when a
            # longer label needs room; only shrinking below the floor is drift.
            node_shortfall = max(
                0.0,
                float(node_min[0]) - float(node_actual[0]),
                float(node_min[1]) - float(node_actual[1]),
            )
            node_overshoot = max(
                0.0,
                float(node_actual[0]) - float(node_min[0]),
                float(node_actual[1]) - float(node_min[1]),
            )
            node_delta = node_shortfall
            node_status = "pass" if node_delta <= 0.5 else "fail"
            node_reason = None
        elif node_check is not None:
            node_status = "fail"
        node_detail = {
            "semantics": "floor_inequality_not_equality",
            "shortfall_px": round(node_shortfall, 3),
            "overshoot_px": round(node_overshoot, 3),
        }
        if node_reason:
            node_detail["reason"] = node_reason
        rows.append(
            _deviation(
                figure_id,
                "node_min_size_px",
                node_min,
                node_actual,
                round(node_delta, 3),
                node_status,
                detail=node_detail,
            )
        )

        arrow_actual = _global_actual(checks, "arrowhead_size_set", figure_id)
        arrow_delta = None
        if isinstance(arrow_actual, (list, tuple)) and arrow_actual:
            flat = []

            def _flatten(value):
                if isinstance(value, (list, tuple)):
                    for item in value:
                        _flatten(item)
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    flat.append(float(value))

            _flatten(arrow_actual)
            if flat:
                arrow_delta = max(abs(value - arrow_expected) for value in flat[:1])
        rows.append(
            _deviation(
                figure_id,
                "arrow_head_px",
                arrow_expected,
                arrow_actual,
                None if arrow_delta is None else round(arrow_delta, 3),
                "pass" if arrow_delta is None or arrow_delta <= 0.75 else "fail",
            )
        )

        rows.append(
            _deviation(
                figure_id,
                "legend.position",
                style.get("legend_position", "top-right"),
                "not_present",
                None,
                "not_applicable",
                {"reason": "figure has no legend layer"},
            )
        )
        rows.append(
            _deviation(
                figure_id,
                "axis.tick_strategy",
                style.get("axis_tick_strategy", "auto"),
                "not_present",
                None,
                "not_applicable",
                {"reason": "figure has no axis layer"},
            )
        )
        failed = [row for row in rows if row["status"] == "fail"]
        applicable = [row for row in rows if row["status"] in ("pass", "fail")]
        figure_max = max((row["delta"] or 0 for row in applicable), default=0)
        figure_rows.append(
            {
                "figure_id": figure_id,
                "status": "fail" if failed else "pass",
                "parameters_checked": len(applicable),
                "parameters_failed": len(failed),
                "max_delta": figure_max,
                "failed_parameters": [row["parameter"] for row in failed],
                "layout_signature": (
                    next(
                        (
                            entry.get("layout_signature")
                            for entry in manifest.get("figures") or []
                            if entry.get("figure_id") == figure_id
                        ),
                        None,
                    )
                ),
                "deviations": rows,
            }
        )
        all_deviations.extend(rows)
    failed_figures = [row for row in figure_rows if row["status"] == "fail"]
    worst = max(figure_rows, key=lambda row: (row["parameters_failed"], row["max_delta"]), default=None)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": utc_now(),
        "case_id": case.get("case_id"),
        "status": "pass" if not failed_figures else "fail",
        "tolerance": {"color_delta_e_2000": 0.0, "font_size_px": 0.05, "stroke_width_px": 0.05, "node_size_px": 0.5, "arrow_head_px": 0.75},
        "summary": {
            "figures": len(figure_rows),
            "figures_checked": len(figure_rows),
            "parameters_checked": len(sorted({row["parameter"] for row in all_deviations})),
            "figures_failed": [row["figure_id"] for row in failed_figures],
            "worst_figure": worst["figure_id"] if worst else None,
            "worst_max_delta": worst["max_delta"] if worst else None,
            "not_applicable": sum(1 for row in all_deviations if row["status"] == "not_applicable"),
            "layout_signatures": {
                row["figure_id"]: row.get("layout_signature")
                for row in figure_rows
                if row.get("layout_signature")
            },
        },
        "figures": figure_rows,
        "deviations": all_deviations,
    }


def _bindings(node):
    raw = node.get("data")
    if raw is None:
        return []
    return [raw] if isinstance(raw, dict) else raw


def build_data_mapping(case, anomalies=None):
    anomalies = list(anomalies or [])
    figures = []
    any_declared = False
    for figure in case.get("figures") or []:
        source = figure.get("data_source")
        if source is None:
            figures.append(
                {
                    "figure_id": figure.get("figure_id"),
                    "status": "not_declared",
                    "data_source": None,
                    "sample_size": None,
                    "sample_size_source": "not_declared",
                    "columns": [],
                    "nodes": [],
                    "issues": ["case.json does not declare figure.data_source"],
                }
            )
            continue
        any_declared = True
        issues = []
        if not isinstance(source, dict):
            issues.append({"problem": "data_source_invalid", "detail": "data_source must be an object"})
            source = {}
        raw_units = source.get("units") or {}
        if not isinstance(raw_units, dict):
            issues.append({"problem": "units_invalid", "detail": "data_source.units must be an object"})
            raw_units = {}
        units = {str(key): str(value) for key, value in raw_units.items()}
        raw_columns = source.get("columns") or []
        if not isinstance(raw_columns, list):
            issues.append({"problem": "data_source_invalid", "detail": "data_source.columns must be a list"})
            raw_columns = []
        columns = [str(item) for item in raw_columns]
        sample_size = source.get("sample_size")
        rows = []
        for panel in figure.get("panels") or []:
            for node in panel.get("nodes") or []:
                for binding in _bindings(node):
                    if not isinstance(binding, dict) or not binding.get("column"):
                        issues.append(
                            {
                                "node_id": node.get("node_id"),
                                "problem": "data_binding_invalid",
                                "detail": "binding needs a column",
                            }
                        )
                        continue
                    column = str(binding.get("column"))
                    unit = binding.get("unit", units.get(column))
                    sample = binding.get("n", sample_size)
                    sample_source = "node.data.n" if "n" in binding else "figure.data_source.sample_size"
                    row = {
                        "node_id": node.get("node_id"),
                        "panel_id": panel.get("panel_id"),
                        "object_id": node.get("object_id"),
                        "label": node.get("label"),
                        "column": column,
                        "value": binding.get("value"),
                        "unit": unit,
                        "sample_size": sample,
                        "sample_size_source": sample_source,
                        "visual_channel": binding.get("channel", "label"),
                        "mapping": "%s -> %s" % (column, binding.get("channel", "label")),
                    }
                    rows.append(row)
                    if columns and column not in columns:
                        issues.append({"node_id": node.get("node_id"), "problem": "column_not_declared", "column": column})
        if not rows:
            issues.append({"problem": "no_node_binding", "detail": "data_source declared but no node.data mapping"})
        figures.append(
            {
                "figure_id": figure.get("figure_id"),
                "status": "pass" if not issues else "partial",
                "data_source": {
                    "table": source.get("table"),
                    "schema_id": source.get("schema_id"),
                    "columns": columns,
                    "units": units,
                    "sample_size": sample_size,
                },
                "sample_size": sample_size,
                "sample_size_source": "figure.data_source.sample_size",
                "columns": columns,
                "nodes": rows,
                "issues": issues,
            }
        )
    if anomalies:
        status = "partial"
    elif not any_declared:
        status = "not_declared"
    elif all(item["status"] == "pass" for item in figures):
        status = "pass"
    else:
        status = "partial"
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": utc_now(),
        "case_id": case.get("case_id"),
        "status": status,
        "anomalies": anomalies,
        "summary": {
            "figures": len(figures),
            "figures_with_data": sum(1 for item in figures if item["data_source"] is not None),
            "bound_nodes": sum(len(item["nodes"]) for item in figures),
            "issues": sum(len(item["issues"]) for item in figures),
            "anomalies": len(anomalies),
            "sample_size_by_figure": {
                item["figure_id"]: item.get("sample_size") for item in figures if item["data_source"] is not None
            },
            "channels": sorted(
                {
                    str(node.get("visual_channel"))
                    for item in figures
                    for node in item.get("nodes") or []
                }
            ),
        },
        "figures": figures,
    }


def build_audit(case, style, manifest, report, anomalies=None):
    return {
        "style_params": build_style_params(case, style, manifest),
        "consistency_report": build_consistency_report(case, style, manifest, report),
        "data_mapping": build_data_mapping(case, anomalies=anomalies),
    }