"""PNG preview writer (optional).

Pillow is not guaranteed on the target runtime, so this module is imported
defensively: when it is missing the renderer keeps the SVG and records
`png_preview_unavailable` in the limits list instead of failing the case.
"""

import pathlib
import re
import subprocess
import xml.etree.ElementTree as ET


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
        elif kind == "image":
            asset_path = primitive.get("path")
            if asset_path and pathlib.Path(asset_path).is_file():
                from PIL import Image
                asset = Image.open(asset_path).convert("RGBA")
                width_px = max(1, int(round(primitive["w"] * scale)))
                height_px = max(1, int(round(primitive["h"] * scale)))
                asset = asset.resize((width_px, height_px), Image.LANCZOS)
                image.paste(
                    asset,
                    (int(round(primitive["x"] * scale)), int(round(primitive["y"] * scale))),
                    asset,
                )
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


def _png_color(value):
    """Parse #rgb/#rrggbb/named basics for the Pillow fallback preview."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text or text in ("none", "transparent"):
        return None
    named = {"white": "#ffffff", "black": "#000000", "red": "#ff0000", "blue": "#0000ff", "green": "#008000"}
    text = named.get(text, text)
    if not text.startswith("#"):
        return None
    body = text[1:]
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    if len(body) != 6:
        return None
    try:
        return tuple(int(body[index : index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return None


def render_svg_png_pillow(svg_path, png_path, width, height):
    """Best-effort pure-Pillow preview when no SVG raster backend is installed.

    It covers the basic shapes and text used by schematic figures; complex
    effects are intentionally ignored in this fallback.  Never raises.
    """
    try:
        from PIL import Image, ImageDraw
        import re

        root = ET.parse(svg_path).getroot()
        image = Image.new("RGBA", (int(width), int(height)), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        number = re.compile(r"-?\d+(?:\.\d+)?")

        def _nums(text):
            return [float(item) for item in number.findall(str(text or ""))]

        def _paint(element, inherited_fill=None, inherited_stroke=None, inherited_width=1.0):
            fill_attr = element.get("fill")
            stroke_attr = element.get("stroke")
            fill = _png_color(fill_attr) if fill_attr is not None else inherited_fill
            stroke = _png_color(stroke_attr) if stroke_attr is not None else inherited_stroke
            try:
                stroke_width = int(round(float(element.get("stroke-width") or inherited_width)))
            except (TypeError, ValueError):
                stroke_width = 1
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if tag == "rect":
                x = float(element.get("x") or 0)
                y = float(element.get("y") or 0)
                w = float(element.get("width") or 0)
                h = float(element.get("height") or 0)
                if w > 0 and h > 0:
                    draw.rectangle([x, y, x + w, y + h], fill=fill, outline=stroke, width=max(stroke_width, 1) if stroke else 1)
                return
            if tag in ("circle", "ellipse"):
                cx = float(element.get("cx") or 0)
                cy = float(element.get("cy") or 0)
                if tag == "circle":
                    rx = ry = float(element.get("r") or 0)
                else:
                    rx = float(element.get("rx") or 0)
                    ry = float(element.get("ry") or 0)
                if rx > 0 and ry > 0:
                    draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=stroke, width=max(stroke_width, 1) if stroke else 1)
                return
            if tag == "line":
                coords = [float(element.get("x1") or 0), float(element.get("y1") or 0), float(element.get("x2") or 0), float(element.get("y2") or 0)]
                if stroke:
                    draw.line(coords, fill=stroke, width=max(stroke_width, 1))
                return
            if tag in ("polygon", "polyline"):
                values = _nums(element.get("points"))
                points = [(values[index], values[index + 1]) for index in range(0, len(values) - 1, 2)]
                if len(points) >= 2:
                    if tag == "polygon":
                        draw.polygon(points, fill=fill, outline=stroke)
                    else:
                        draw.line(points, fill=stroke, width=max(stroke_width, 1) if stroke else 1)
                return
            if tag == "image":
                href = (
                    element.get("href")
                    or element.get("{http://www.w3.org/1999/xlink}href")
                    or element.get("data-href")
                    or ""
                )
                if href and not href.startswith("data:"):
                    asset_path = pathlib.Path(href)
                    if not asset_path.is_absolute():
                        asset_path = pathlib.Path(svg_path).parent / asset_path
                    if asset_path.is_file():
                        from PIL import Image
                        asset = Image.open(asset_path).convert("RGBA")
                        x = int(round(float(element.get("x") or 0)))
                        y = int(round(float(element.get("y") or 0)))
                        w_px = max(1, int(round(float(element.get("width") or asset.width))))
                        h_px = max(1, int(round(float(element.get("height") or asset.height))))
                        asset = asset.resize((w_px, h_px), Image.LANCZOS)
                        image.paste(asset, (x, y), asset)
                return
            if tag == "text":
                text = "".join(element.itertext()).strip()
                if text:
                    x = float(element.get("x") or 0)
                    y = float(element.get("y") or 0)
                    size = 12
                    try:
                        size = max(8, int(round(float(str(element.get("font-size") or "12").replace("px", "")))))
                    except ValueError:
                        size = 12
                    draw.text((x, y - size), text, fill=stroke or fill or (0, 0, 0, 255))
                return

        def _walk(element, fill=None, stroke=None, width=1.0):
            fill_attr = element.get("fill")
            stroke_attr = element.get("stroke")
            fill = _png_color(fill_attr) if fill_attr is not None else fill
            stroke = _png_color(stroke_attr) if stroke_attr is not None else stroke
            try:
                width = float(element.get("stroke-width") or width)
            except (TypeError, ValueError):
                pass
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if tag not in ("svg", "g", "defs", "symbol", "marker", "clippath", "title", "desc"):
                _paint(element, fill, stroke, width)
            for child in list(element):
                _walk(child, fill, stroke, width)

        _walk(root)
        image.save(png_path, format="PNG")
        return "pillow_fallback"
    except Exception:
        return None


def rasterize_svg(svg_path, png_path, width, height):
    """Best-effort raster preview for an ingested SVG; never raises."""
    try:
        import cairosvg
        cairosvg.svg2png(
            url=str(svg_path),
            write_to=str(png_path),
            output_width=width,
            output_height=height,
        )
        return "cairosvg"
    except Exception:
        pass
    for command in (
        ["rsvg-convert", "-w", str(width), "-h", str(height), "-o", str(png_path), str(svg_path)],
        ["resvg", "--width", str(width), "--height", str(height), str(svg_path), str(png_path)],
    ):
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=30)
            return command[0]
        except Exception:
            continue
    return render_svg_png_pillow(svg_path, png_path, width, height)
