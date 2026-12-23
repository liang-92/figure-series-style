"""Deterministic geometry for one figure.

The engine turns frozen structures (invariants + asset_map + style) into a flat
list of primitives.  Both output writers consume that same list, so the vector
file and the raster preview cannot drift apart, and the probe in style_check.py
reads back exactly the values that are asserted here.
"""

import math

from . import textmetrics
from .spec import canvas_of, font_stack, pt_to_px

PANEL_LABELS = "abcdefghijklmnopqrstuvwxyz"


def panel_grid(count, orientation):
    if count <= 1:
        return 1, 1
    if orientation == "portrait":
        if count <= 3:
            return 1, count
        if count == 4:
            return 2, 2
        return 2, int(math.ceil(count / 2.0))
    if count <= 3:
        return count, 1
    if count == 4:
        return 2, 2
    if count <= 6:
        return 3, 2
    return 3, int(math.ceil(count / 3.0))


def _r(value):
    return round(float(value), 2)


def _wrap_label(text, size_px, max_width, max_lines=2, safety=1.0):
    lines = textmetrics.wrap_text(text, size_px, max_width, max_lines, safety)
    if lines is not None:
        return lines, size_px
    # Shrink one step at a time before allowing a third line: keeps a label inside
    # its box instead of pushing the box wide and breaking the panel rhythm.
    for factor in (0.95, 0.9, 0.85, 0.8):
        candidate = round(size_px * factor, 2)
        lines = textmetrics.wrap_text(text, candidate, max_width, max_lines, safety)
        if lines is not None:
            return lines, candidate
    lines = textmetrics.wrap_text(text, size_px, max_width, 3, safety)
    if lines is not None:
        return lines, size_px
    # Word boundaries exhausted: break inside a word at the smallest ladder size
    # rather than returning one over-wide line that drags the box off canvas.
    for factor in (0.95, 0.9, 0.85, 0.8):
        candidate = round(size_px * factor, 2)
        lines = textmetrics.wrap_text_hard(text, candidate, max_width, 3, safety)
        if lines is not None:
            return lines, candidate
    floor = round(size_px * 0.8, 2)
    return textmetrics.wrap_text_hard(text, floor, max_width, None, safety) or [text], floor


def build_figure(figure, case, style, symbol_by_object, model_assets=None):
    canvas = canvas_of(case)
    width = canvas["width_px"]
    height = canvas["height_px"]
    orientation = canvas["orientation"]
    palette = style["active"]
    font = font_stack(style)
    dpi = style["dpi"]

    node_pt = style["font_scale_pt"]["node"]
    panel_pt = style["font_scale_pt"]["panel_label"]
    node_size = pt_to_px(node_pt, dpi)
    panel_size = pt_to_px(panel_pt, dpi)

    margin = _r(style["padding_ratio"] * min(width, height))
    gap = _r(max(margin * 0.6, 12))
    radius = style["corner_radius_px"]
    stroke = style["stroke_width_px"]

    panels = figure["panels"]
    cols, rows = panel_grid(len(panels), orientation)
    usable_w = width - 2 * margin - (cols - 1) * gap
    usable_h = height - 2 * margin - (rows - 1) * gap
    cell_w = _r(usable_w / cols)
    cell_h = _r(usable_h / rows)

    primitives = []
    metrics = {"figure_id": figure["figure_id"], "nodes": {}, "panel_boxes": {}, "wrap": {}}

    panel_index = 0
    for row in range(rows):
        for col in range(cols):
            if panel_index >= len(panels):
                break
            panel = panels[panel_index]
            px = _r(margin + col * (cell_w + gap))
            py = _r(margin + row * (cell_h + gap))
            pw = cell_w
            ph = cell_h
            panel_label = PANEL_LABELS[panel_index] if panel_index < len(PANEL_LABELS) else "p%d" % panel_index
            metrics["panel_boxes"][panel["panel_id"]] = {
                "x": px,
                "y": py,
                "w": pw,
                "h": ph,
                "order": panel_index,
                "panel_label": panel_label,
            }
            primitives.append(
                {
                    "kind": "rect",
                    "x": px,
                    "y": _r(py + panel_size * 0.5),
                    "w": pw,
                    "h": _r(ph - panel_size * 0.5),
                    "rx": radius,
                    "fill": palette["panel_fill"],
                    "stroke": palette["panel_stroke"],
                    "stroke_width": stroke["panel"],
                    "cls": "panel",
                    "data": {"panel-id": panel["panel_id"], "order": str(panel_index)},
                }
            )
            primitives.append(
                {
                    "kind": "text",
                    "x": _r(px + 4),
                    "y": _r(py + panel_size),
                    "size": panel_size,
                    "fill": palette["ink"],
                    "font": font,
                    "content": "%s)" % panel_label,
                    "cls": "panel-label",
                    "data": {"panel-id": panel["panel_id"]},
                }
            )

            node_boxes = _place_nodes(
                panel=panel,
                px=px,
                py=py,
                pw=pw,
                ph=ph,
                orientation=orientation,
                style=style,
                palette=palette,
                font=font,
                node_size=node_size,
                primitives=primitives,
                metrics=metrics,
                panel_label=panel_size,
                symbol_by_object=symbol_by_object,
                model_assets=model_assets,
            )
            _draw_arrows(
                panel=panel,
                node_boxes=node_boxes,
                style=style,
                palette=palette,
                primitives=primitives,
            )
            panel_index += 1

    metrics["node_count"] = len(metrics["nodes"])
    metrics["arrow_count"] = sum(
        1 for primitive in primitives if primitive["kind"] == "polyline" and "arrow" in primitive["cls"].split()
    )
    return {
        "figure_id": figure["figure_id"],
        "canvas": {"width_px": width, "height_px": height, "orientation": orientation},
        "palette_variant": style["palette_variant"],
        "primitives": primitives,
        "metrics": metrics,
    }


def _place_nodes(
    panel,
    px,
    py,
    pw,
    ph,
    orientation,
    style,
    palette,
    font,
    node_size,
    primitives,
    metrics,
    panel_label,
    symbol_by_object,
    model_assets=None,
):
    palette = palette
    nodes = panel.get("nodes") or []
    radius = style["corner_radius_px"]
    stroke = style["stroke_width_px"]
    pad = style["node_padding_px"]
    inner_pad = _r(max(10.0, pw * 0.045))
    symbol_size = _r(max(14.0, node_size * 1.5))

    avail_w = pw - 2 * inner_pad
    avail_h = ph - 2 * inner_pad - panel_label * 1.4

    # Two lanes when a single flow lane would squeeze the boxes below the minimum
    # width; the lane count is a function of the frozen node count only.
    lanes = 1
    if orientation == "portrait":
        per_lane = max(1, len(nodes) // 2) if len(nodes) > 2 else len(nodes)
        lanes = 2 if len(nodes) > 2 else 1
    else:
        per_lane = len(nodes)
        if node_size and (avail_w / max(1, len(nodes))) < (style["node_min_width_px"] + 8):
            lanes = 2
            per_lane = int(math.ceil(len(nodes) / 2.0))

    node_gap = _r(max(10.0, (avail_w if orientation == "landscape" else avail_h) * 0.04))
    boxes = {}
    lane_gap = _r(max(14.0, node_gap * 1.4))
    safety = style["text_width_safety"]

    for index, node in enumerate(nodes):
        lane = index // max(1, per_lane) if lanes > 1 else 0
        slot = index % max(1, per_lane)
        text = node.get("label") or node["node_id"]
        symbol_name = symbol_by_object.get(node["object_id"], "process")
        # The text budget is what remains of 62% of the slot after the symbol
        # and padding: the box must stay inside its slot, so a long label wraps
        # instead of growing the box past the panel edge.
        slot_budget = (avail_w / max(1, per_lane)) * 0.62
        max_text_w = max(
            style["node_min_width_px"] - symbol_size - 3 * pad,
            slot_budget - symbol_size - 3 * pad,
        )
        lines, used_size = _wrap_label(text, node_size, max_text_w, 2, safety)
        widest = max(textmetrics.text_width(line, used_size, safety) for line in lines)
        box_w = _r(max(style["node_min_width_px"], symbol_size + widest + 3 * pad))
        line_h = _r(used_size * 1.25)
        box_h = _r(max(style["node_min_height_px"], symbol_size + 2 * pad, len(lines) * line_h + 2 * pad))

        # Grow the box towards the slot it lives in, so a sparse panel does not end
        # up with postage-stamp nodes floating in whitespace.  Growth is capped at
        # 62% of the slot, which keeps a visible gap for the arrows.  The box is
        # never shrunk below the width its own label needs.
        if orientation == "landscape":
            slot_w = _r(avail_w / max(1, per_lane))
            box_w = _r(max(box_w, min(max(box_w, style["node_min_width_px"]), slot_w * 0.62)))
            box_h = _r(max(box_h, min(box_w * 0.34, (avail_h / lanes) * 0.55)))
        else:
            slot_h = _r(avail_h / max(1, per_lane))
            box_h = _r(max(box_h, min(max(box_h, style["node_min_height_px"]), slot_h * 0.62)))
            box_w = _r(max(box_w, min(box_h * 2.9, (avail_w / lanes) * 0.55)))

        if orientation == "landscape":
            slot_w = _r(avail_w / max(1, per_lane))
            lane_h = _r(avail_h / lanes)
            cx = px + inner_pad + slot * slot_w + slot_w / 2.0
            cy = py + panel_label * 1.4 + inner_pad + lane * lane_h + lane_h / 2.0
        else:
            slot_h = _r(avail_h / max(1, per_lane))
            lane_w = _r(avail_w / lanes)
            cx = px + inner_pad + lane * lane_w + lane_w / 2.0
            cy = py + panel_label * 1.4 + inner_pad + slot * slot_h + slot_h / 2.0

        box = {
            "x": _r(cx - box_w / 2.0),
            "y": _r(cy - box_h / 2.0),
            "w": box_w,
            "h": box_h,
            "cx": _r(cx),
            "cy": _r(cy),
        }
        boxes[node["node_id"]] = box
        metrics["nodes"][node["node_id"]] = {
            "panel_id": panel["panel_id"],
            "object_id": node["object_id"],
            "box": box,
            "font_size_px": used_size,
            "lines": lines,
            "lane": lane,
        }
        metrics["wrap"][node["node_id"]] = lines

        primitives.append(
            {
                "kind": "rect",
                "x": box["x"],
                "y": box["y"],
                "w": box["w"],
                "h": box["h"],
                "rx": radius,
                "fill": palette["node_fill"],
                "stroke": palette["primary"],
                "stroke_width": stroke["node"],
                "cls": "node",
                "data": {
                    "node-id": node["node_id"],
                    "object-id": node["object_id"],
                    "panel-id": panel["panel_id"],
                    # Slot centre (text-independent): the drawn box height and
                    # width follow the wrapped label, its centre does not.
                    "cx": box["cx"],
                    "cy": box["cy"],
                },
            }
        )

        model_slot = _model_asset_slot(model_assets, node, panel["panel_id"])
        if model_slot is not None:
            # A runtime image asset may replace only its own symbol slot.  The
            # node box, text and arrows stay independent editable vector elements.
            primitives.append(
                {
                    "kind": "image",
                    "href": model_slot["href"],
                    "path": model_slot["path"],
                    "x": _r(box["x"] + pad),
                    "y": _r(box["y"] + (box["h"] - symbol_size) / 2.0),
                    "w": symbol_size,
                    "h": symbol_size,
                    "cls": "symbol model-asset",
                    "data": {
                        "node-id": node["node_id"],
                        "object-id": node["object_id"],
                        "asset-id": model_slot.get("asset_id") or "",
                        "symbol": symbol_name,
                        "role": "model_asset",
                        "source": "model_asset",
                    },
                }
            )
            metrics.setdefault("model_assets", {})[node["node_id"]] = {
                "asset_id": model_slot.get("asset_id"),
                "href": model_slot["href"],
                "sha256": model_slot.get("sha256"),
            }
        else:
            symbol_primitives = _symbol_primitives(
                symbol_name=symbol_name,
                x=box["x"] + pad,
                y=box["y"] + (box["h"] - symbol_size) / 2.0,
                size=symbol_size,
                palette=palette,
                node_id=node["node_id"],
                stroke_width=stroke["node"],
            )
            if not symbol_primitives:
                # Unknown symbol: draw a neutral rounded square so the object still has
                # a visible anchor and the mismatch is reported instead of hidden.
                symbol_primitives = [
                    {
                        "kind": "rect",
                        "x": _r(box["x"] + pad),
                        "y": _r(box["y"] + (box["h"] - symbol_size) / 2.0),
                        "w": symbol_size,
                        "h": symbol_size,
                        "rx": 3,
                        "fill": "none",
                        "stroke": palette["muted"],
                        "stroke_width": stroke["node"],
                        "cls": "symbol",
                        "data": {"node-id": node["node_id"], "symbol": "unknown"},
                    }
                ]
            primitives.extend(symbol_primitives)

        text_x = _r(box["x"] + pad + symbol_size + pad)
        total_text_h = len(lines) * line_h
        first_baseline = _r(box["y"] + (box["h"] - total_text_h) / 2.0 + used_size * 0.95)
        for line_index, line in enumerate(lines):
            primitives.append(
                {
                    "kind": "text",
                    "x": text_x,
                    "y": _r(first_baseline + line_index * line_h),
                    "size": used_size,
                    "fill": palette["ink"],
                    "font": font,
                    "content": line,
                    "cls": "label",
                    "data": {"node-id": node["node_id"], "line": str(line_index)},
                }
            )
    return boxes


def _model_asset_slot(model_assets, node, panel_id):
    """Return the validated asset mapped to this node, or None.

    `model_assets` is keyed by figure id and maps node_id or object_id to an
    asset record carrying the relative SVG href, the absolute source path and
    the validated SHA-256.  Validation happens before layout starts, so this
    helper only selects slots and never mutates frozen structure.
    """
    if not model_assets:
        return None
    node_id = node.get("node_id")
    object_id = node.get("object_id")
    if node_id in model_assets:
        return model_assets[node_id]
    entry = model_assets.get(object_id)
    if entry is None:
        return None
    # An asset scoped to specific panels/nodes only applies to those slots.
    targets = entry.get("node_ids")
    if targets and node_id not in targets:
        return None
    return entry


def _symbol_primitives(symbol_name, x, y, size, palette, node_id, stroke_width):
    from . import spec

    library = spec.load_symbols()
    entry = library.get(symbol_name)
    if entry is None:
        return []
    scale = size / 24.0
    out = []
    for shape in entry["shapes"]:
        role = shape.get("role", "body")
        fill = palette["node_fill"] if role in ("body", "body_secondary") else "none"
        stroke = palette["primary"] if role != "nucleus" else palette["accent"]
        common = {
            "fill": fill,
            "stroke": stroke,
            "stroke_width": stroke_width,
            "cls": "symbol",
            "data": {"node-id": node_id, "symbol": symbol_name, "role": role},
        }
        if shape["kind"] == "circle":
            out.append(
                dict(
                    common,
                    kind="circle",
                    cx=_r(x + shape["cx"] * scale),
                    cy=_r(y + shape["cy"] * scale),
                    r=_r(shape["r"] * scale),
                )
            )
        elif shape["kind"] == "polygon":
            out.append(
                dict(
                    common,
                    kind="polygon",
                    points=[(_r(x + px * scale), _r(y + py * scale)) for px, py in shape["points"]],
                )
            )
        elif shape["kind"] == "rect":
            out.append(
                dict(
                    common,
                    kind="rect",
                    x=_r(x + shape["x"] * scale),
                    y=_r(y + shape["y"] * scale),
                    w=_r(shape["w"] * scale),
                    h=_r(shape["h"] * scale),
                    rx=_r(shape.get("r", 0) * scale),
                )
            )
        elif shape["kind"] == "line":
            out.append(
                dict(
                    common,
                    kind="line",
                    x1=_r(x + shape["x1"] * scale),
                    y1=_r(y + shape["y1"] * scale),
                    x2=_r(x + shape["x2"] * scale),
                    y2=_r(y + shape["y2"] * scale),
                )
            )
    return out


def _edge_point(box, toward):
    """Point on the box border in the direction of `toward`."""
    cx, cy = box["cx"], box["cy"]
    dx = toward[0] - cx
    dy = toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    hw = box["w"] / 2.0
    hh = box["h"] / 2.0
    scale = min(
        hw / abs(dx) if dx else float("inf"),
        hh / abs(dy) if dy else float("inf"),
    )
    return _r(cx + dx * scale), _r(cy + dy * scale)


def _draw_arrows(panel, node_boxes, style, palette, primitives):
    stroke = style["stroke_width_px"]["arrow"]
    head = style["arrow_head_px"]
    for arrow in panel.get("arrows") or []:
        source = node_boxes[arrow["from"]]
        target = node_boxes[arrow["to"]]
        start = _edge_point(source, (target["cx"], target["cy"]))
        end = _edge_point(target, (source["cx"], source["cy"]))
        same_lane = abs(source["cy"] - target["cy"]) < 1.5 or abs(source["cx"] - target["cx"]) < 1.5
        if same_lane:
            points = [start, end]
            last = (end[0] - start[0], end[1] - start[1])
        else:
            mid_y = _r((start[1] + end[1]) / 2.0)
            points = [start, (_r(start[0]), mid_y), (_r(end[0]), mid_y), end]
            last = (end[0] - points[-2][0], end[1] - points[-2][1])
        primitives.append(
            {
                "kind": "polyline",
                "points": points,
                "fill": "none",
                "stroke": palette["primary"],
                "stroke_width": stroke,
                "cls": "arrow",
                "data": {
                    "from": arrow["from"],
                    "to": arrow["to"],
                    "relation": arrow.get("relation", "link"),
                },
            }
        )
        primitives.extend(_arrow_head(end, last, head, palette, arrow))


def _arrow_head(end, direction, size, palette, arrow):
    dx, dy = direction
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    tip = (end[0], end[1])
    base_x = end[0] - ux * size
    base_y = end[1] - uy * size
    left = (_r(base_x + px * size * 0.45), _r(base_y + py * size * 0.45))
    right = (_r(base_x - px * size * 0.45), _r(base_y - py * size * 0.45))
    return [
        {
            "kind": "polygon",
            "points": [tip, left, right],
            "fill": palette["primary"],
            "stroke": "none",
            "stroke_width": 0,
            "cls": "arrowhead",
            "data": {"from": arrow["from"], "to": arrow["to"]},
        }
    ]