"""Read structural and stylistic facts back out of a written SVG file.

The probe never trusts the renderer: it parses the file that will actually be
shipped and reports what is in it, so a check can fail on a real defect.
"""

import xml.etree.ElementTree as ET

NS = "{http://www.w3.org/2000/svg}"


def _tag(element):
    return element.tag.replace(NS, "")


def _classes(element):
    return (element.get("class") or "").split()


def _number(value, default=0.0):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return default


def _color(value):
    if not value:
        return None
    value = value.strip().upper()
    if value in ("NONE", "TRANSPARENT"):
        return "NONE"
    if value.startswith("#"):
        return value
    if value.startswith("URL("):
        return "URL"
    return value


def probe(path):
    tree = ET.parse(str(path))
    root = tree.getroot()
    result = {
        "path": str(path),
        "root": {
            "figure_id": root.get("data-figure-id"),
            "orientation": root.get("data-orientation"),
            "palette_variant": root.get("data-palette-variant"),
            "style_digest": root.get("data-style-digest"),
            "width": _number(root.get("width")),
            "height": _number(root.get("height")),
        },
        "fills": set(),
        "strokes": set(),
        "stroke_widths": set(),
        "font_families": set(),
        "font_sizes": set(),
        "panels": [],
        "nodes": [],
        "arrows": [],
        "arrowheads": [],
        "texts": [],
        "shape_signature": [],
        "symbols_by_node": {},
        "label_fonts": {},
    }

    for element in root.iter():
        tag = _tag(element)
        classes = _classes(element)
        if "canvas" in classes:
            continue
        fill = _color(element.get("fill"))
        stroke = _color(element.get("stroke"))
        if fill:
            result["fills"].add(fill)
        if stroke:
            result["strokes"].add(stroke)
        if element.get("stroke-width") is not None and stroke not in (None, "NONE"):
            result["stroke_widths"].add(_number(element.get("stroke-width")))

        if tag == "text":
            family = element.get("font-family") or ""
            size = _number(element.get("font-size"))
            result["font_families"].add(family)
            result["font_sizes"].add(size)
            content = element.text or ""
            if any(child.tag.endswith("tspan") for child in element):
                content = "".join((child.text or "") for child in element)
            result["texts"].append(
                {
                    "cls": classes,
                    "content": content,
                    "size": size,
                    "family": family,
                    "node_id": element.get("data-node-id"),
                    "panel_id": element.get("data-panel-id"),
                    "figure_scope": root.get("data-figure-id"),
                }
            )
            if "label" in classes and element.get("data-node-id"):
                result["label_fonts"].setdefault(element.get("data-node-id"), []).append(
                    {"family": family, "size": size, "content": content}
                )

        if "symbol" in classes and element.get("data-node-id"):
            result["symbols_by_node"].setdefault(element.get("data-node-id"), set()).add(
                element.get("data-symbol")
            )

        if "panel" in classes:
            result["panels"].append(
                {
                    "panel_id": element.get("data-panel-id"),
                    "order": int(element.get("data-order") or -1),
                    "x": _number(element.get("x")),
                    "y": _number(element.get("y")),
                    "w": _number(element.get("width")),
                    "h": _number(element.get("height")),
                }
            )
        elif "node" in classes:
            slot_cx = element.get("data-cx")
            slot_cy = element.get("data-cy")
            result["nodes"].append(
                {
                    "node_id": element.get("data-node-id"),
                    "object_id": element.get("data-object-id"),
                    "panel_id": element.get("data-panel-id"),
                    "x": _number(element.get("x")),
                    "y": _number(element.get("y")),
                    "w": _number(element.get("width")),
                    "h": _number(element.get("height")),
                    # Slot centre written by the renderer; text-independent by
                    # construction.  None when a generator did not emit it and
                    # the centre has to be derived from the drawn box.
                    "slot_cx": _number(slot_cx, None) if slot_cx is not None else None,
                    "slot_cy": _number(slot_cy, None) if slot_cy is not None else None,
                    "fill": fill,
                    "stroke": stroke,
                    "stroke_width": _number(element.get("stroke-width")),
                }
            )
        elif "arrowhead" in classes:
            result["arrowheads"].append(
                {
                    "from": element.get("data-from"),
                    "to": element.get("data-to"),
                    "points": element.get("points"),
                }
            )
        elif "arrow" in classes:
            points_text = (element.get("points") or "").replace(",", " ").split()
            result["arrows"].append(
                {
                    "from": element.get("data-from"),
                    "to": element.get("data-to"),
                    "relation": element.get("data-relation"),
                    "points": element.get("points"),
                    "stroke_width": _number(element.get("stroke-width")),
                    "vertices": len(points_text) // 2,
                }
            )

        if tag in ("rect", "circle", "polygon", "line", "polyline") and not (
            classes and classes[0] in ("panel", "node", "symbol", "arrow", "arrowhead")
        ):
            result["shape_signature"].append(tag)

    result["panels"].sort(key=lambda entry: entry["order"])
    return result


def node_rects_by_panel(probe_result):
    grouped = {}
    for node in probe_result["nodes"]:
        grouped.setdefault(node["panel_id"], []).append(node)
    return grouped