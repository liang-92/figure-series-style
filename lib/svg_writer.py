"""SVG writer: primitives -> editable vector file.

Formatting is fully deterministic (fixed attribute order, fixed number format),
so the same case produces byte-identical output on every run.
"""

import hashlib
import json

XML_ESCAPE = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&apos;",
}


def num(value):
    value = round(float(value), 2)
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return ("%.2f" % value).rstrip("0").rstrip(".")


def esc(text):
    out = []
    for ch in str(text):
        out.append(XML_ESCAPE.get(ch, ch))
    return "".join(out)


PROVENANCE_KEYS = (
    "defaulted_keys",
    "defaulted_entries",
    "requested_font_family",
    "font_resolution",
    "reused_from_frozen",
    "case_style_keys",
)


def style_digest(style):
    payload = {key: value for key, value in style.items() if key not in PROVENANCE_KEYS}
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def _attrs(pairs):
    return " ".join('%s="%s"' % (key, esc(value)) for key, value in pairs)


def _data_attrs(data):
    return [(("data-" + key), value) for key, value in sorted((data or {}).items())]


def render_svg(figure_plan, style):
    canvas = figure_plan["canvas"]
    header = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        + _attrs(
            [
                ("width", str(canvas["width_px"])),
                ("height", str(canvas["height_px"])),
                ("viewBox", "0 0 %d %d" % (canvas["width_px"], canvas["height_px"])),
                ("data-figure-id", figure_plan["figure_id"]),
                ("data-orientation", canvas["orientation"]),
                ("data-palette-variant", figure_plan["palette_variant"]),
                ("data-style-digest", style_digest(style)),
            ]
        )
        + ">\n"
    )

    lines = [header]
    background = style["palette_variants"][figure_plan["palette_variant"]]["background"]
    lines.append(
        "  <rect class=\"canvas\" "
        + _attrs([("x", "0"), ("y", "0"), ("width", str(canvas["width_px"])), ("height", str(canvas["height_px"])), ("fill", background)])
        + "/>\n"
    )

    for primitive in figure_plan["primitives"]:
        lines.append("  " + _element(primitive) + "\n")

    lines.append("</svg>\n")
    return "".join(lines)


def _element(primitive):
    kind = primitive["kind"]
    cls = primitive.get("cls", "")
    data = _data_attrs(primitive.get("data"))
    if kind == "rect":
        pairs = [
            ("class", cls),
            ("x", num(primitive["x"])),
            ("y", num(primitive["y"])),
            ("width", num(primitive["w"])),
            ("height", num(primitive["h"])),
            ("rx", num(primitive.get("rx", 0))),
            ("fill", primitive.get("fill", "none")),
            ("stroke", primitive.get("stroke", "none")),
            ("stroke-width", num(primitive.get("stroke_width", 0))),
        ] + data
        return "<rect " + _attrs(pairs) + "/>"
    if kind == "circle":
        pairs = [
            ("class", cls),
            ("cx", num(primitive["cx"])),
            ("cy", num(primitive["cy"])),
            ("r", num(primitive["r"])),
            ("fill", primitive.get("fill", "none")),
            ("stroke", primitive.get("stroke", "none")),
            ("stroke-width", num(primitive.get("stroke_width", 0))),
        ] + data
        return "<circle " + _attrs(pairs) + "/>"
    if kind == "polygon":
        pairs = [
            ("class", cls),
            ("points", " ".join("%s,%s" % (num(px), num(py)) for px, py in primitive["points"])),
            ("fill", primitive.get("fill", "none")),
            ("stroke", primitive.get("stroke", "none")),
            ("stroke-width", num(primitive.get("stroke_width", 0))),
        ] + data
        return "<polygon " + _attrs(pairs) + "/>"
    if kind == "line":
        pairs = [
            ("class", cls),
            ("x1", num(primitive["x1"])),
            ("y1", num(primitive["y1"])),
            ("x2", num(primitive["x2"])),
            ("y2", num(primitive["y2"])),
            ("fill", "none"),
            ("stroke", primitive.get("stroke", "none")),
            ("stroke-width", num(primitive.get("stroke_width", 0))),
        ] + data
        return "<line " + _attrs(pairs) + "/>"
    if kind == "polyline":
        pairs = [
            ("class", cls),
            ("points", " ".join("%s,%s" % (num(px), num(py)) for px, py in primitive["points"])),
            ("fill", "none"),
            ("stroke", primitive.get("stroke", "none")),
            ("stroke-width", num(primitive.get("stroke_width", 0))),
        ] + data
        return "<polyline " + _attrs(pairs) + "/>"
    if kind == "image":
        pairs = [
            ("class", cls),
            ("href", primitive["href"]),
            ("x", num(primitive["x"])),
            ("y", num(primitive["y"])),
            ("width", num(primitive["w"])),
            ("height", num(primitive["h"])),
            ("preserveAspectRatio", "xMidYMid meet"),
        ] + data
        return "<image " + _attrs(pairs) + "/>"
    if kind == "text":
        pairs = [
            ("class", cls),
            ("x", num(primitive["x"])),
            ("y", num(primitive["y"])),
            ("font-family", primitive["font"]),
            ("font-size", num(primitive["size"])),
            ("fill", primitive.get("fill", "#000000")),
            ("xml:space", "preserve"),
        ] + data
        content = esc(primitive["content"])
        return "<text " + _attrs(pairs) + ">" + content + "</text>"
    raise ValueError("unsupported primitive kind: %r" % kind)