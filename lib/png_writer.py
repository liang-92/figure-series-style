"""PNG preview writer (optional).

Pillow is not guaranteed on the target runtime, so this module is imported
defensively: when it is missing the renderer keeps the SVG and records
`png_preview_unavailable` in the limits list instead of failing the case.
"""

import pathlib


class PreviewUnavailable(RuntimeError):
    pass


FONT_CANDIDATES = (
    ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/arial.ttf"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)


def write_png(figure_plan, style, path):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:  # pragma: no cover - depends on runtime
        raise PreviewUnavailable("pillow_missing: %s" % exc)

    canvas = figure_plan["canvas"]
    width = canvas["width_px"]
    height = canvas["height_px"]
    scale = 1.0
    palette = style["palette_variants"][figure_plan["palette_variant"]]

    image = Image.new("RGB", (width, height), palette["background"])
    draw = ImageDraw.Draw(image)

    regular, fallback = _pick_fonts()
    font_cache = {}

    def font_for(size, text):
        needs_cjk = any(ord(ch) > 0x2E80 for ch in text)
        key = (round(size, 2), needs_cjk)
        if key in font_cache:
            return font_cache[key]
        path = regular if needs_cjk else fallback
        try:
            font = ImageFont.truetype(path, int(round(size)))
        except OSError:
            font = ImageFont.load_default()
        font_cache[key] = font
        return font

    for primitive in figure_plan["primitives"]:
        kind = primitive["kind"]
        fill = primitive.get("fill", "none")
        stroke = primitive.get("stroke", "none")
        stroke_width = primitive.get("stroke_width", 0)
        if kind == "rect":
            box = [
                primitive["x"] * scale,
                primitive["y"] * scale,
                (primitive["x"] + primitive["w"]) * scale,
                (primitive["y"] + primitive["h"]) * scale,
            ]
            draw.rounded_rectangle(
                box,
                radius=max(0, primitive.get("rx", 0) * scale),
                fill=None if fill == "none" else fill,
                outline=None if stroke == "none" else stroke,
                width=max(1, int(round(stroke_width))) if stroke != "none" else 1,
            )
        elif kind == "circle":
            box = [
                (primitive["cx"] - primitive["r"]) * scale,
                (primitive["cy"] - primitive["r"]) * scale,
                (primitive["cx"] + primitive["r"]) * scale,
                (primitive["cy"] + primitive["r"]) * scale,
            ]
            draw.ellipse(
                box,
                fill=None if fill == "none" else fill,
                outline=None if stroke == "none" else stroke,
                width=max(1, int(round(stroke_width))) if stroke != "none" else 1,
            )
        elif kind == "polygon":
            points = [(px * scale, py * scale) for px, py in primitive["points"]]
            draw.polygon(points, fill=None if fill == "none" else fill, outline=None if stroke == "none" else stroke)
        elif kind == "line":
            draw.line(
                [
                    (primitive["x1"] * scale, primitive["y1"] * scale),
                    (primitive["x2"] * scale, primitive["y2"] * scale),
                ],
                fill=stroke,
                width=max(1, int(round(stroke_width))),
            )
        elif kind == "polyline":
            points = [(px * scale, py * scale) for px, py in primitive["points"]]
            draw.line(points, fill=stroke, width=max(1, int(round(stroke_width))), joint="curve")
        elif kind == "text":
            anchor = "ls"
            if primitive.get("anchor") == "middle":
                anchor = "ms"
            draw.text(
                (primitive["x"] * scale, primitive["y"] * scale),
                primitive["content"],
                fill=primitive.get("fill", "#000000"),
                font=font_for(primitive["size"] * scale, primitive["content"]),
                anchor=anchor,
            )

    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG", optimize=False)
    return path


def _pick_fonts():
    for regular, fallback in FONT_CANDIDATES:
        if pathlib.Path(regular).exists() and pathlib.Path(fallback).exists():
            return regular, fallback
    raise PreviewUnavailable("no_usable_font_file")