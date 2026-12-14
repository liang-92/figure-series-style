#!/usr/bin/env python3
"""Independent PNG preview audit, with no browser and no Edge dependency.

The preview is written by `lib/png_writer.py`.  This script opens it with a
different decoder (Pillow), compares the IHDR header against the decoded image,
checks the canvas against the SVG `width`/`height`, and verifies that the
`result.json` figure entries point at both the SVG and the PNG.

It deliberately does not rasterise the SVG: G01 must run on a Linux container
where Edge and the host fonts do not exist.  A second renderer is useful for
visual fidelity, but it cannot be a submission-time dependency.  Blank,
truncated, wrong-size or mis-registered previews are still caught here.

Usage:
    python png_audit.py --out out/ [--report out/png_audit.json]
Exit codes: 0 all previews readable and registered, 1 otherwise
"""

import argparse
import hashlib
import json
import pathlib
import struct

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent


def ihdr(path):
    data = pathlib.Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return {"error": "not a PNG signature"}
    length, chunk = struct.unpack(">I4s", data[8:16])
    if chunk != b"IHDR":
        return {"error": "first chunk is %r" % chunk}
    width, height, depth, colour, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", data[16:29]
    )
    return {
        "width": width,
        "height": height,
        "bit_depth": depth,
        "colour_type": colour,
        "interlace": interlace,
        "ihdr_length": length,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _ink_bbox(image):
    """Non-background pixels at luminance < 245, without numpy or a second encoder."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    data = rgb.tobytes()
    min_x, min_y, max_x, max_y = width, height, -1, -1
    ink = 0
    for y in range(height):
        row = y * width
        for x in range(width):
            offset = (row + x) * 3
            if 0.299 * data[offset] + 0.587 * data[offset + 1] + 0.114 * data[offset + 2] < 245:
                ink += 1
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    if not ink:
        return {"ink_pixels": 0, "bbox": None, "coverage": 0.0}
    return {
        "ink_pixels": ink,
        "bbox": [min_x, min_y, max_x - min_x + 1, max_y - min_y + 1],
        "coverage": round(ink / float(width * height), 6),
    }


def _svg_size(svg_path):
    import xml.etree.ElementTree as ET

    root = ET.parse(str(svg_path)).getroot()
    return int(float(root.get("width") or 0)), int(float(root.get("height") or 0))


def audit(out_dir, report_path=None):
    from PIL import Image

    out_dir = pathlib.Path(out_dir)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    result_path = out_dir / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    result_by_id = {entry["figure_id"]: entry for entry in result.get("figures") or []}
    rows = []
    for entry in manifest["figures"]:
        figure_id = entry["figure_id"]
        row = {"figure_id": figure_id, "svg": entry.get("svg"), "png": entry.get("png")}
        if not entry.get("png") or not pathlib.Path(entry["png"]).exists():
            row.update({"status": "fail", "reason": "preview missing"})
            rows.append(row)
            continue
        png_path = pathlib.Path(entry["png"])
        header = ihdr(png_path)
        image = Image.open(png_path)
        image.load()
        svg_width, svg_height = _svg_size(entry["svg"])
        result_entry = result_by_id.get(figure_id) or {}
        row.update(
            {
                "pillow_size": list(image.size),
                "pillow_mode": image.mode,
                "has_alpha": image.mode in ("RGBA", "LA")
                or (image.mode == "P" and "transparency" in image.info),
                "ihdr": header,
                "svg_size": [svg_width, svg_height],
                "result_svg": result_entry.get("svg"),
                "result_png": result_entry.get("png"),
                "result_png_sha256": result_entry.get("png_sha256"),
                "png_sha256_matches_result": result_entry.get("png_sha256") == header.get("sha256"),
            }
        )
        row.update(_ink_bbox(image))
        checks = {
            "ihdr_matches_pillow": [header.get("width"), header.get("height")] == list(image.size),
            "svg_size_matches_png": [svg_width, svg_height] == list(image.size),
            "ink_present": row["ink_pixels"] > 0,
            "result_lists_both_paths": bool(row["result_svg"]) and bool(row["result_png"]),
            "result_png_sha256": row["png_sha256_matches_result"],
        }
        row["checks"] = checks
        row["status"] = "pass" if all(checks.values()) else "fail"
        rows.append(row)

    report = {
        "out": str(out_dir),
        "renderer_dependency": "none",
        "rows": rows,
        "summary": {
            "figures": len(rows),
            "failed": [row["figure_id"] for row in rows if row["status"] != "pass"],
        },
        "status": "pass" if rows and all(row["status"] == "pass" for row in rows) else "fail",
    }
    if report_path is None:
        report_path = out_dir / "png_audit.json"
    pathlib.Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, pathlib.Path(report_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent PNG preview audit (no browser)")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)
    report, path = audit(args.out, args.report)
    print(json.dumps({"status": report["status"], "summary": report["summary"], "report": str(path)}, ensure_ascii=False, indent=2))
    for row in report["rows"]:
        print(
            "%-10s %s size=%s mode=%s alpha=%s ink=%s"
            % (
                row["figure_id"],
                row["status"],
                row.get("pillow_size"),
                row.get("pillow_mode"),
                row.get("has_alpha"),
                row.get("ink_pixels"),
            )
        )
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())