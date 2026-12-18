"""Case parsing plus the three frozen artefacts: invariants, asset_map, style.

Everything here runs *before* any pixels exist.  The renderer is only allowed to
consume these structures, so a structural change can only come from a change in
the case file, never from a stylistic decision taken while drawing.
"""

import json
import pathlib

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_STYLE_PATH = PACKAGE_ROOT / "configs" / "style_default.json"
SYMBOLS_PATH = PACKAGE_ROOT / "assets" / "symbols.json"

REQUIRED_STYLE_KEYS = (
    "font_family",
    "font_scale_pt",
    "stroke_width_px",
    "corner_radius_px",
    "padding_ratio",
)


class SpecError(ValueError):
    """Raised when a case file cannot be frozen into invariants."""


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def load_symbols():
    return read_json(SYMBOLS_PATH)["symbols"]


def load_default_style():
    return read_json(DEFAULT_STYLE_PATH)


def load_case(path):
    case = read_json(path)
    validate_case(case, source=str(path))
    return case


def validate_case(case, source="case"):
    if not isinstance(case, dict):
        raise SpecError("%s: case must be a JSON object" % source)
    if not case.get("case_id"):
        raise SpecError("%s: missing case_id" % source)
    figures = case.get("figures")
    if not isinstance(figures, list) or not figures:
        raise SpecError("%s: figures must be a non-empty list" % source)
    seen_figure = set()
    for figure in figures:
        figure_id = figure.get("figure_id")
        if not figure_id:
            raise SpecError("%s: figure without figure_id" % source)
        if figure_id in seen_figure:
            raise SpecError("%s: duplicate figure_id %r" % (source, figure_id))
        seen_figure.add(figure_id)
        panels = figure.get("panels")
        if not isinstance(panels, list) or not panels:
            raise SpecError("%s/%s: panels must be a non-empty list" % (source, figure_id))
        for panel in panels:
            if not panel.get("panel_id"):
                raise SpecError("%s/%s: panel without panel_id" % (source, figure_id))
            node_ids = [node.get("node_id") for node in panel.get("nodes") or []]
            if not node_ids:
                raise SpecError("%s/%s/%s: panel has no nodes" % (source, figure_id, panel.get("panel_id")))
            if len(set(node_ids)) != len(node_ids):
                raise SpecError("%s/%s/%s: duplicate node_id" % (source, figure_id, panel.get("panel_id")))
            for node in panel.get("nodes") or []:
                if not node.get("object_id"):
                    raise SpecError(
                        "%s/%s/%s: node %r without object_id"
                        % (source, figure_id, panel.get("panel_id"), node.get("node_id"))
                    )
            for arrow in panel.get("arrows") or []:
                for end in ("from", "to"):
                    if arrow.get(end) not in node_ids:
                        raise SpecError(
                            "%s/%s/%s: arrow endpoint %r is not a node of this panel"
                            % (source, figure_id, panel.get("panel_id"), arrow.get(end))
                        )
    # Data bindings are optional evidence, not a structural gate.  Their
    # inconsistencies are collected by `collect_data_anomalies()` after the
    # case loads, recorded as anomalies, and degrade the run without blocking
    # the normal figures from being rendered and checked.


def _is_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _anomaly(code, figure_id, detail, **extra):
    row = {
        "code": code,
        "figure_id": figure_id,
        "detail": detail,
        "severity": "degrade",
        "action": "recorded_and_degraded",
    }
    row.update(extra)
    return row


def collect_data_anomalies(case):
    """Return every data-contract anomaly without raising.

    A case without `data_source` has no anomalies.  Once a figure declares a
    table, column/unit/sample-size inconsistencies are recorded here so the
    run can still deliver the figures and mark the result as degraded.
    """
    anomalies = []
    schemas = {}
    for figure in case.get("figures") or []:
        figure_id = figure.get("figure_id")
        data_source = figure.get("data_source")
        if data_source is None:
            continue
        if not isinstance(data_source, dict):
            anomalies.append(
                _anomaly("data_source_invalid", figure_id, "data_source must be an object")
            )
            continue
        columns = data_source.get("columns")
        valid_columns = (
            isinstance(columns, list)
            and bool(columns)
            and all(isinstance(item, str) and item.strip() for item in columns)
        )
        if not valid_columns:
            anomalies.append(
                _anomaly(
                    "data_source_invalid",
                    figure_id,
                    "data_source.columns must be a non-empty list of strings",
                )
            )
            columns = []
        elif len(set(columns)) != len(columns):
            anomalies.append(
                _anomaly("data_source_invalid", figure_id, "data_source.columns has duplicate names")
            )
        sample_size = data_source.get("sample_size")
        if not _is_positive_int(sample_size):
            anomalies.append(
                _anomaly(
                    "sample_size_invalid",
                    figure_id,
                    "sample_size must be a positive integer, got %r" % (sample_size,),
                )
            )
        units = data_source.get("units") or {}
        if not isinstance(units, dict):
            anomalies.append(
                _anomaly("units_invalid", figure_id, "data_source.units must be an object keyed by column")
            )
            units = {}
        schema_id = str(data_source.get("schema_id") or data_source.get("table") or figure_id)
        schemas.setdefault(schema_id, []).append(
            {
                "figure_id": figure_id,
                "columns": [str(item) for item in columns],
                "units": {str(key): str(value) for key, value in units.items()},
                "sample_size": sample_size,
            }
        )
        for panel in figure.get("panels") or []:
            for node in panel.get("nodes") or []:
                bindings = node.get("data")
                if bindings is None:
                    continue
                if isinstance(bindings, dict):
                    bindings = [bindings]
                if not isinstance(bindings, list):
                    anomalies.append(
                        _anomaly(
                            "data_binding_invalid",
                            figure_id,
                            "%s/%s.data must be an object or list" % (panel.get("panel_id"), node.get("node_id")),
                        )
                    )
                    continue
                for binding in bindings:
                    if not isinstance(binding, dict) or not binding.get("column"):
                        anomalies.append(
                            _anomaly(
                                "data_binding_invalid",
                                figure_id,
                                "%s/%s.data each binding needs a column" % (panel.get("panel_id"), node.get("node_id")),
                            )
                        )
                        continue
                    column = str(binding["column"])
                    if columns and column not in columns:
                        anomalies.append(
                            _anomaly(
                                "data_column_not_declared",
                                figure_id,
                                "%s/%s.data: column %r is not in data_source.columns %s"
                                % (panel.get("panel_id"), node.get("node_id"), column, columns),
                                column=column,
                                node_id=node.get("node_id"),
                            )
                        )
                    if "value" in binding:
                        try:
                            float(binding["value"])
                        except (TypeError, ValueError):
                            anomalies.append(
                                _anomaly(
                                    "data_value_invalid",
                                    figure_id,
                                    "%s/%s.data: value for %r must be numeric"
                                    % (panel.get("panel_id"), node.get("node_id"), column),
                                    column=column,
                                    node_id=node.get("node_id"),
                                )
                            )
                    if "n" in binding and not _is_positive_int(binding["n"]):
                        anomalies.append(
                            _anomaly(
                                "sample_size_invalid",
                                figure_id,
                                "%s/%s.data.n must be a positive integer, got %r"
                                % (panel.get("panel_id"), node.get("node_id"), binding["n"]),
                                column=column,
                                node_id=node.get("node_id"),
                            )
                        )
                    unit = binding.get("unit")
                    expected_unit = units.get(column)
                    if unit is not None and expected_unit is not None and str(unit) != str(expected_unit):
                        anomalies.append(
                            _anomaly(
                                "data_unit_mismatch",
                                figure_id,
                                "%s/%s.data: unit %r for column %r disagrees with data_source.units %r"
                                % (panel.get("panel_id"), node.get("node_id"), unit, column, expected_unit),
                                column=column,
                                node_id=node.get("node_id"),
                            )
                        )

    for schema_id, entries in schemas.items():
        reference = entries[0]
        for entry in entries[1:]:
            if entry["columns"] != reference["columns"]:
                missing = sorted(set(reference["columns"]) - set(entry["columns"]))
                extra = sorted(set(entry["columns"]) - set(reference["columns"]))
                anomalies.append(
                    _anomaly(
                        "data_column_mismatch",
                        entry["figure_id"],
                        "schema %r: %s has %s, %s has %s (missing=%s, extra=%s)"
                        % (
                            schema_id,
                            reference["figure_id"],
                            reference["columns"],
                            entry["figure_id"],
                            entry["columns"],
                            missing,
                            extra,
                        ),
                        schema_id=schema_id,
                        reference_figure=reference["figure_id"],
                        columns=entry["columns"],
                        missing=missing,
                        extra=extra,
                    )
                )
            for column in sorted(set(reference["columns"]) & set(entry["columns"])):
                first = reference["units"].get(column)
                second = entry["units"].get(column)
                if first is not None and second is not None and first != second:
                    anomalies.append(
                        _anomaly(
                            "data_unit_mismatch",
                            entry["figure_id"],
                            "schema %r, column %r: %s has %r, %s has %r"
                            % (schema_id, column, reference["figure_id"], first, entry["figure_id"], second),
                            schema_id=schema_id,
                            reference_figure=reference["figure_id"],
                            column=column,
                            expected_unit=first,
                            actual_unit=second,
                        )
                    )
    return anomalies


def normalize_font_family(value):
    """Return a font stack as a list of complete family names.

    A case may carry either a single string (``"Arial"``), a comma-separated
    string (``"Arial, Helvetica"``) or an already-normalized list.  Never call
    ``list()`` on a string: that turns ``Arial`` into ``A, r, i, a, l``.
    """
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        raise SpecError("font_family must be a string or a list of strings")
    families = []
    for part in parts:
        name = str(part).strip()
        if len(name) >= 2 and name[0] == name[-1] and name[0] in ("'", '"'):
            name = name[1:-1].strip()
        if name:
            families.append(name)
    if not families:
        raise SpecError("font_family must contain at least one family")
    if len(families) >= 3 and all(len(name) == 1 and name.isalpha() for name in families):
        raise SpecError("font_family looks character-split: %r" % (families,))
    return families


def font_family_key(value):
    """Comparable key for a CSS font stack.

    CSS family names are case-insensitive and quoted/unquoted forms describe the
    same family.  Use this key for equality; keep the original spelling in
    reports.  Malformed character-split stacks return ``None`` so they can never
    compare equal to a valid stack.
    """
    try:
        names = normalize_font_family(value)
    except SpecError:
        return None
    return tuple(name.casefold() for name in names)


def resolve_style(case, frozen=None):
    """Merge case style_ref over the package default and record every defaulted key.

    With `frozen`, the style is read from an already-confirmed series snapshot and
    may not be re-derived: any value the case tries to change must equal the frozen
    one, otherwise the run stops instead of silently drifting.
    """
    if frozen is not None:
        style = json.loads(json.dumps(frozen))
        style["defaulted_keys"] = []
        style["defaulted_entries"] = []
        style["reused_from_frozen"] = True
        case_style = case.get("style_ref") or {}
        style["case_style_keys"] = sorted(str(key) for key in case_style.keys())
        style["requested_font_family"] = list(style.get("requested_font_family") or style["font_family"])
        for key in ("palette_variant", "dpi", "corner_radius_px", "padding_ratio", "text_width_safety"):
            if key in case_style and case_style[key] != style.get(key):
                raise SpecError(
                    "case wants style.%s=%r but the frozen series has %r"
                    % (key, case_style[key], style.get(key))
                )
        for key, value in (case_style.get("font_scale_pt") or {}).items():
            if style["font_scale_pt"].get(key) != value:
                raise SpecError("case changes font_scale_pt.%s against the frozen series" % key)
        for key, value in (case_style.get("stroke_width_px") or {}).items():
            if style["stroke_width_px"].get(key) != value:
                raise SpecError("case changes stroke_width_px.%s against the frozen series" % key)
        if case_style.get("font_family") and normalize_font_family(case_style["font_family"]) != normalize_font_family(style["font_family"]):
            raise SpecError("case changes font_family against the frozen series")
        style["active"] = style["palette_variants"][style["palette_variant"]]
        style.setdefault("legend_position", "top-right")
        style.setdefault("axis_tick_strategy", "auto")
        return _apply_metrics(style)

    default = load_default_style()
    case_style = case.get("style_ref") or {}
    style = {
        "palette_variant": case_style.get("palette_variant", default["palette_variant"]),
        "palette_variants": default["palette_variants"],
        "font_family": normalize_font_family(case_style.get("font_family") or default["font_family"]),
        "font_scale_pt": dict(default["font_scale_pt"]),
        "dpi": case_style.get("dpi", default["dpi"]),
        "stroke_width_px": dict(default["stroke_width_px"]),
        "corner_radius_px": case_style.get("corner_radius_px", default["corner_radius_px"]),
        "padding_ratio": case_style.get("padding_ratio", default["padding_ratio"]),
        "panel_gap_ratio": case_style.get("panel_gap_ratio", default["panel_gap_ratio"]),
        "arrow_head_px": case_style.get("arrow_head_px", default["arrow_head_px"]),
        "node_padding_px": default["node_padding_px"],
        "node_min_width_px": default["node_min_width_px"],
        "node_min_height_px": default["node_min_height_px"],
        "text_width_safety": case_style.get("text_width_safety", default["text_width_safety"]),
        "legend_position": case_style.get("legend_position", "top-right"),
        "axis_tick_strategy": case_style.get("axis_tick_strategy", "auto"),
    }
    style["case_style_keys"] = sorted(str(key) for key in case_style.keys())
    style["requested_font_family"] = list(style["font_family"])
    style["font_scale_pt"].update(case_style.get("font_scale_pt") or {})
    style["stroke_width_px"].update(case_style.get("stroke_width_px") or {})

    if case_style.get("palette"):
        variant = style["palette_variant"]
        merged = dict(default["palette_variants"].get(variant, {}))
        merged.update({key: str(value).upper() for key, value in case_style["palette"].items()})
        style["palette_variants"] = dict(default["palette_variants"])
        style["palette_variants"][variant] = merged

    if style["palette_variant"] not in style["palette_variants"]:
        style["palette_variant"] = "color"

    defaulted = []
    for key in REQUIRED_STYLE_KEYS:
        if key not in case_style:
            defaulted.append(key)
    if "palette" not in case_style:
        defaulted.append("palette")
    style["defaulted_keys"] = sorted(defaulted)
    style["active"] = style["palette_variants"][style["palette_variant"]]
    style["defaulted_entries"] = _default_entries(case_style, style)
    return _apply_metrics(style)


def _default_entries(case_style, style):
    """Record the concrete value and the basis of every style key taken from defaults."""
    entries = []
    seen = set()

    def add(key, value, basis):
        if key in seen:
            return
        seen.add(key)
        entries.append(
            {
                "key": key,
                "value": json.loads(json.dumps(value, ensure_ascii=False)),
                "source": "configs/style_default.json",
                "basis": basis,
            }
        )

    top_level = (
        ("palette_variant", "palette_variant"),
        ("font_family", "font_family"),
        ("dpi", "dpi"),
        ("corner_radius_px", "corner_radius_px"),
        ("padding_ratio", "padding_ratio"),
        ("panel_gap_ratio", "panel_gap_ratio"),
        ("arrow_head_px", "arrow_head_px"),
        ("node_padding_px", "node_padding_px"),
        ("node_min_width_px", "node_min_width_px"),
        ("node_min_height_px", "node_min_height_px"),
        ("text_width_safety", "text_width_safety"),
        ("legend_position", "legend_position"),
        ("axis_tick_strategy", "axis_tick_strategy"),
    )
    for key, field in top_level:
        if key not in case_style:
            add(key, style.get(field), "style_ref 缺键 %s；采用 configs/style_default.json 默认值" % key)

    font_declared = case_style.get("font_scale_pt") or {}
    for role, value in sorted((style.get("font_scale_pt") or {}).items()):
        if role not in font_declared:
            add(
                "font_scale_pt.%s" % role,
                value,
                "style_ref.font_scale_pt 缺键 %s；采用 configs/style_default.json 默认字号阶梯值" % role,
            )
    stroke_declared = case_style.get("stroke_width_px") or {}
    for role, value in sorted((style.get("stroke_width_px") or {}).items()):
        if role not in stroke_declared:
            add(
                "stroke_width_px.%s" % role,
                value,
                "style_ref.stroke_width_px 缺键 %s；采用 configs/style_default.json 默认线宽值" % role,
            )

    declared_palette = case_style.get("palette")
    if not isinstance(declared_palette, dict):
        declared_palette = {}
    if "palette" not in case_style:
        add(
            "palette",
            style.get("active"),
            "style_ref 缺 palette；采用 configs/style_default.json 的 %s 变体" % style.get("palette_variant"),
        )
    for key, value in sorted((style.get("active") or {}).items()):
        if key not in declared_palette:
            add(
                "palette.%s" % key,
                value,
                "style_ref.palette 缺色键 %s；采用 configs/style_default.json 的 %s 变体默认值"
                % (key, style.get("palette_variant")),
            )
    return entries


def _apply_metrics(style):
    """Bind text measurement to a real font file when one exists, else keep the table."""
    from . import textmetrics

    info = textmetrics.configure(style["font_family"])
    style["text_width_safety"] = textmetrics.effective_safety(style["text_width_safety"])
    style["metrics_backend"] = info["backend"]
    style["font_resolution"] = info.get("resolution") or {}
    return style


def pt_to_px(pt, dpi):
    return round(pt * dpi / 72.0, 2)


def font_stack(style):
    families = normalize_font_family(style["font_family"])
    resolution = style.get("font_resolution") or {}
    resolved = resolution.get("resolved_family")
    if resolution.get("fallback_level") == "package_fallback" and resolved:
        if resolved.casefold() not in {name.casefold() for name in families}:
            families.append(resolved)
    return ", ".join("'%s'" % name if " " in name else name for name in families)


def canvas_of(case):
    canvas = case.get("canvas") or {}
    return {
        "width_px": int(canvas.get("width_px", 1280)),
        "height_px": int(canvas.get("height_px", 720)),
        "orientation": canvas.get("orientation", "landscape"),
    }


def symbol_for_object(case, object_id):
    for asset in case.get("assets") or []:
        if asset.get("object_id") == object_id:
            return asset.get("symbol") or asset.get("kind") or "process"
    return "process"


def build_invariants(case):
    """The structural contract: everything the renderer may not change."""
    canvas = canvas_of(case)
    figures = []
    for figure in case["figures"]:
        panel_order = [panel["panel_id"] for panel in figure["panels"]]
        panel_node_counts = {}
        object_counts = {}
        node_order = []
        relation_set = []
        arrow_total = 0
        for panel in figure["panels"]:
            nodes = panel.get("nodes") or []
            panel_node_counts[panel["panel_id"]] = len(nodes)
            for node in nodes:
                node_order.append(node["node_id"])
                object_id = node["object_id"]
                object_counts[object_id] = object_counts.get(object_id, 0) + 1
            for arrow in panel.get("arrows") or []:
                arrow_total += 1
                relation_set.append([arrow["from"], arrow["to"], arrow.get("relation", "link")])
        relation_set.sort()
        figures.append(
            {
                "figure_id": figure["figure_id"],
                "panel_order": panel_order,
                "node_count": len(node_order),
                "arrow_count": arrow_total,
                "panel_node_counts": panel_node_counts,
                "object_counts": object_counts,
                "node_order": node_order,
                "relation_set": relation_set,
            }
        )
    return {"case_id": case["case_id"], "canvas": canvas, "figures": figures}


def build_asset_map(case, symbols, frozen=None):
    assets = case.get("assets") or []
    by_object = {}
    for asset in assets:
        by_object[asset["object_id"]] = asset

    occurrences = {}
    for figure in case["figures"]:
        for panel in figure["panels"]:
            for node in panel.get("nodes") or []:
                occurrences.setdefault(node["object_id"], []).append(
                    {
                        "figure_id": figure["figure_id"],
                        "panel_id": panel["panel_id"],
                        "node_id": node["node_id"],
                    }
                )

    entries = []
    for object_id, places in sorted(occurrences.items()):
        asset = by_object.get(object_id)
        if asset is None:
            raise SpecError("object %r is drawn but not declared in assets" % object_id)
        symbol_name = asset.get("symbol") or asset.get("kind") or "process"
        if symbol_name not in symbols:
            raise SpecError(
                "object %r references symbol %r which is not in assets/symbols.json"
                % (object_id, symbol_name)
            )
        declared = asset.get("count")
        if declared is not None and int(declared) != len(places):
            raise SpecError(
                "asset %r declares count=%s but the figures place it %d times"
                % (asset.get("asset_id", object_id), declared, len(places))
            )
        entries.append(
            {
                "asset_id": asset.get("asset_id", object_id),
                "object_id": object_id,
                "symbol": symbol_name,
                "scientific_role": asset.get("role", ""),
                "source": asset.get("source", "package symbol library"),
                "allowed_variants": asset.get("allowed_variants", ["size", "rotation"]),
                "count": len(places),
                "occurrences": places,
            }
        )

    if frozen is not None:
        frozen_by_object = {entry["object_id"]: entry for entry in frozen.get("entries", [])}
        for entry in entries:
            previous = frozen_by_object.get(entry["object_id"])
            if previous is None:
                if not by_object[entry["object_id"]].get("new"):
                    raise SpecError(
                        "object %r is not part of the frozen series; declare it with \"new\": true "
                        "and a fresh symbol instead of reusing the frozen registry silently"
                        % entry["object_id"]
                    )
                entry["origin"] = "new"
                continue
            if previous["symbol"] != entry["symbol"]:
                raise SpecError(
                    "object %r is frozen with symbol %r but this case draws %r"
                    % (entry["object_id"], previous["symbol"], entry["symbol"])
                )
            entry["origin"] = "frozen"
            entry["asset_id"] = previous.get("asset_id", entry["asset_id"])
            entry["scientific_role"] = previous.get("scientific_role", entry["scientific_role"])

    declared_only = sorted(set(by_object) - set(occurrences))
    return {
        "case_id": case["case_id"],
        "entries": entries,
        "declared_but_unused": declared_only,
        "object_count": len(entries),
        "placement_count": sum(entry["count"] for entry in entries),
    }


def write_frozen_snapshot(out_dir, style, asset_map, invariants):
    """Persist the confirmed series contract so a later figure reuses it verbatim."""
    import hashlib

    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payloads = {
        "style.json": style,
        "asset_map.json": asset_map,
        "invariants.json": invariants,
    }
    digests = {}
    for name, payload in payloads.items():
        write_json(out_dir / name, payload)
        text = (out_dir / name).read_text(encoding="utf-8")
        digests[name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    write_json(out_dir / "snapshot.json", {"files": sorted(payloads), "sha256": digests})
    return {"dir": str(out_dir), "sha256": digests}


def load_frozen_snapshot(directory):
    directory = pathlib.Path(directory)
    missing = [name for name in ("style.json", "asset_map.json", "invariants.json") if not (directory / name).exists()]
    if missing:
        raise SpecError("frozen snapshot incomplete in %s: missing %s" % (directory, ", ".join(missing)))
    style = json.loads((directory / "style.json").read_text(encoding="utf-8"))
    asset_map = json.loads((directory / "asset_map.json").read_text(encoding="utf-8"))
    invariants = json.loads((directory / "invariants.json").read_text(encoding="utf-8"))
    snapshot_path = directory / "snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8")) if snapshot_path.exists() else {}
    return {"style": style, "asset_map": asset_map, "invariants": invariants, "snapshot": snapshot}