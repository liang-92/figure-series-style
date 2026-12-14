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


def resolve_style(case, frozen=None):
    """Merge case style_ref over the package default and record every defaulted key.

    With `frozen`, the style is read from an already-confirmed series snapshot and
    may not be re-derived: any value the case tries to change must equal the frozen
    one, otherwise the run stops instead of silently drifting.
    """
    if frozen is not None:
        style = json.loads(json.dumps(frozen))
        style["defaulted_keys"] = []
        style["reused_from_frozen"] = True
        case_style = case.get("style_ref") or {}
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
        if case_style.get("font_family") and list(case_style["font_family"]) != list(style["font_family"]):
            raise SpecError("case changes font_family against the frozen series")
        style["active"] = style["palette_variants"][style["palette_variant"]]
        return _apply_metrics(style)

    default = load_default_style()
    case_style = case.get("style_ref") or {}
    style = {
        "palette_variant": case_style.get("palette_variant", default["palette_variant"]),
        "palette_variants": default["palette_variants"],
        "font_family": list(case_style.get("font_family") or default["font_family"]),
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
    }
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
    return _apply_metrics(style)


def _apply_metrics(style):
    """Bind text measurement to a real font file when one exists, else keep the table."""
    from . import textmetrics

    info = textmetrics.configure(style["font_family"])
    style["text_width_safety"] = textmetrics.effective_safety(style["text_width_safety"])
    style["metrics_backend"] = info["backend"]
    return style


def pt_to_px(pt, dpi):
    return round(pt * dpi / 72.0, 2)


def font_stack(style):
    return ", ".join("'%s'" % name if " " in name else name for name in style["font_family"])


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