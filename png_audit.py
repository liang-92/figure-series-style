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

Path handling: `manifest.json` records platform paths such as
`/app/output/figures/fig_1.png`, while `result.json` records paths relative to
the output directory.  When a recorded path does not exist on this machine the
auditor maps it under `--out` (the `/app/output/...` suffix is appended to
`--out`), so a copied output directory can be audited in place without
rewriting any JSON.  Missing, undecodable or tampered previews never raise a
bare traceback: they are reported in `failures` / `errors` with the offending
asset path and the run exits non-zero.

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
    try:
        data = pathlib.Path(path).read_bytes()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return {"error": "not a PNG signature"}
        length, chunk = struct.unpack(">I4s", data[8:16])
        if chunk != b"IHDR":
            return {"error": "first chunk is %r" % chunk}
        width, height, depth, colour, compression, filtering, interlace = struct.unpack(
            ">IIBBBBB", data[16:29]
        )
    except Exception as exc:  # truncated / unreadable file
        return {"error": "%s: %s" % (type(exc).__name__, exc)}
    return {
        "width": width,
        "height": height,
        "bit_depth": depth,
        "colour_type": colour,
        "interlace": interlace,
        "ihdr_length": length,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _resolve_asset(value, out_dir):
    """Map a recorded manifest path onto a local file under `out_dir`.

    When `out_dir` is given it wins: a recorded `/app/output/...` path is always
    rebased to `<out_dir>/...` (so a stale `/app/output` left by another run can
    never be audited instead of the copied `--out` tree); `/app/output/x.png`
    becomes `<out_dir>/x.png` and a relative path is looked up under `out_dir`
    (then `out_dir/figures`).  An absolute path without an `output` anchor is
    used as-is when it exists (tamper-test directories copy the tree and rewrite
    paths), otherwise looked up by basename under `out_dir/figures`.
    The returned path may not exist; callers check `is_file()`.
    """
    if not value:
        return None
    recorded = pathlib.Path(str(value))
    if recorded.is_absolute():
        parts = recorded.parts
        anchors = [index for index, part in enumerate(parts) if part == "output"]
        if anchors:
            rel = pathlib.Path(*parts[anchors[-1] + 1:])
            direct = out_dir / rel
            if direct.exists():
                return direct
            in_figures = out_dir / "figures" / recorded.name
            if in_figures.exists():
                return in_figures
            return direct
        if recorded.exists():
            return recorded
        in_figures = out_dir / "figures" / recorded.name
        return in_figures if in_figures.exists() else recorded
    direct = out_dir / recorded
    if direct.exists():
        return direct
    in_figures = out_dir / "figures" / recorded.name
    return in_figures if in_figures.exists() else direct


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


def _svg_content_bbox(svg_path):
    """Axis-aligned bbox of the drawn shapes in the SVG (canvas rect excluded)."""
    import re
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(str(svg_path)).getroot()
    except Exception:
        return None
    xs = []
    ys = []

    def add(x0, y0, x1, y1):
        xs.extend([float(x0), float(x1)])
        ys.extend([float(y0), float(y1)])

    def number(value, default=0.0):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        classes = (element.get("class") or "").split()
        if "canvas" in classes:
            continue
        if tag == "rect":
            x, y = number(element.get("x")), number(element.get("y"))
            w, h = number(element.get("width")), number(element.get("height"))
            if w > 0 and h > 0:
                add(x, y, x + w, y + h)
        elif tag == "circle":
            cx, cy, radius = number(element.get("cx")), number(element.get("cy")), number(element.get("r"))
            if radius > 0:
                add(cx - radius, cy - radius, cx + radius, cy + radius)
        elif tag == "line":
            add(
                number(element.get("x1")),
                number(element.get("y1")),
                number(element.get("x2")),
                number(element.get("y2")),
            )
        elif tag in ("polygon", "polyline"):
            points = [float(item) for item in re.findall(r"-?\d+(?:\.\d+)?", element.get("points") or "")]
            for index in range(0, len(points) - 1, 2):
                xs.append(points[index])
                ys.append(points[index + 1])
    if not xs or not ys:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def _registration(svg_box, ink_box, width, height):
    """Compare the SVG shape bbox with the ink bbox measured on the PNG."""
    if not svg_box or not ink_box:
        return False, {"reason": "bbox_unavailable", "svg_content_bbox": svg_box, "ink_bbox": ink_box}
    ink_x, ink_y, ink_w, ink_h = ink_box
    measured = [ink_x, ink_y, ink_x + ink_w - 1, ink_y + ink_h - 1]
    tolerance = max(8, int(round(0.01 * min(width, height))))
    deltas = [round(abs(float(a) - float(b)), 2) for a, b in zip(svg_box, measured)]
    return max(deltas) <= tolerance, {
        "svg_content_bbox": [round(float(value), 2) for value in svg_box],
        "png_ink_bbox": measured,
        "max_edge_delta_px": max(deltas),
        "tolerance_px": tolerance,
    }


def _write_report(report_path, report):
    path = pathlib.Path(report_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def audit(out_dir, report_path=None):
    from PIL import Image

    out_dir = pathlib.Path(out_dir)
    report_path = pathlib.Path(report_path) if report_path else out_dir / "png_audit.json"
    errors = []
    failures = []
    rows = []

    def empty_report(note):
        return {
            "out": str(out_dir),
            "renderer_dependency": "none",
            "rows": rows,
            "failures": failures,
            "errors": errors,
            "summary": {
                "figures": len(rows),
                "passed": 0,
                "failed": [row.get("figure_id") for row in rows if row.get("status") != "pass"],
                "failed_assets": [item.get("asset") for item in failures],
                "failure_count": len(failures),
                "note": note,
            },
            "status": "fail",
        }

    manifest_file = out_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(
            {
                "code": "manifest_unreadable",
                "asset": str(manifest_file),
                "detail": "%s: %s" % (type(exc).__name__, exc),
            }
        )
        report = empty_report("manifest unreadable")
        _write_report(report_path, report)
        return report, report_path

    result_file = out_dir / "result.json"
    result = {}
    if result_file.exists():
        try:
            result = json.loads(result_file.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(
                {
                    "code": "result_unreadable",
                    "asset": str(result_file),
                    "detail": "%s: %s" % (type(exc).__name__, exc),
                }
            )
            result = {}
    result_by_id = {}
    for entry in result.get("figures") or []:
        if isinstance(entry, dict) and entry.get("figure_id"):
            result_by_id[entry["figure_id"]] = entry

    entries = manifest.get("figures") if isinstance(manifest, dict) else None
    if not isinstance(entries, list) or not entries:
        errors.append(
            {
                "code": "manifest_has_no_figures",
                "asset": str(manifest_file),
                "detail": "manifest.figures is missing or empty",
            }
        )
        entries = []

    for entry in entries:
        if not isinstance(entry, dict):
            failures.append({"figure_id": None, "asset": None, "reason": "manifest_entry_invalid", "detail": repr(entry)})
            errors.append({"code": "manifest_entry_invalid", "asset": str(manifest_file), "detail": repr(entry)})
            continue
        figure_id = entry.get("figure_id")
        raw_svg = entry.get("svg")
        raw_png = entry.get("png")
        svg_path = _resolve_asset(raw_svg, out_dir)
        png_path = _resolve_asset(raw_png, out_dir)
        row = {
            "figure_id": figure_id,
            "svg": raw_svg,
            "png": raw_png,
            "svg_resolved": str(svg_path) if svg_path else None,
            "png_resolved": str(png_path) if png_path else None,
        }
        if png_path is None or not png_path.is_file():
            row.update({"status": "fail", "reason": "preview_missing", "failed_checks": ["preview_present"]})
            rows.append(row)
            failures.append(
                {
                    "figure_id": figure_id,
                    "asset": raw_png,
                    "resolved_path": str(png_path) if png_path else None,
                    "asset_kind": "png",
                    "reason": "preview_missing",
                    "detail": "PNG preview file not found",
                }
            )
            continue
        try:
            header = ihdr(png_path)
            if header.get("error"):
                raise ValueError("invalid PNG header: %s" % header["error"])
            image = Image.open(png_path)
            image.load()
        except Exception as exc:
            detail = "%s: %s" % (type(exc).__name__, exc)
            row.update(
                {
                    "status": "fail",
                    "reason": "png_decode_error",
                    "error": detail,
                    "failed_checks": ["png_decodable"],
                }
            )
            rows.append(row)
            failures.append(
                {
                    "figure_id": figure_id,
                    "asset": raw_png,
                    "resolved_path": str(png_path),
                    "asset_kind": "png",
                    "reason": "png_decode_error",
                    "detail": detail,
                }
            )
            continue

        svg_size_error = None
        if svg_path is not None and svg_path.is_file():
            try:
                svg_width, svg_height = _svg_size(svg_path)
            except Exception as exc:
                svg_width, svg_height = 0, 0
                svg_size_error = "%s: %s" % (type(exc).__name__, exc)
        else:
            svg_width, svg_height = 0, 0
            svg_size_error = "svg file not found"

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
        try:
            row.update(_ink_bbox(image))
        except Exception as exc:
            detail = "%s: %s" % (type(exc).__name__, exc)
            row.update({"ink_pixels": 0, "bbox": None, "coverage": 0.0, "ink_error": detail})
        registered, registration_detail = _registration(
            _svg_content_bbox(svg_path) if svg_path is not None and svg_path.is_file() else None,
            row.get("bbox"),
            image.size[0],
            image.size[1],
        )
        row["registration"] = registration_detail
        checks = {
            "ihdr_matches_pillow": [header.get("width"), header.get("height")] == list(image.size),
            "svg_readable": svg_size_error is None,
            "svg_size_matches_png": svg_width > 0 and svg_height > 0 and [svg_width, svg_height] == list(image.size),
            "ink_present": row["ink_pixels"] > 0,
            "png_registration": registered,
            "result_lists_both_paths": bool(row["result_svg"]) and bool(row["result_png"]),
            "result_png_sha256": row["png_sha256_matches_result"],
        }
        failed_checks = sorted(name for name, ok in checks.items() if not ok)
        row["checks"] = checks
        row["failed_checks"] = failed_checks
        row["status"] = "pass" if not failed_checks else "fail"
        if failed_checks:
            failure = {
                "figure_id": figure_id,
                "asset": raw_png if ({"png_registration", "result_png_sha256", "ihdr_matches_pillow", "svg_size_matches_png", "ink_present"} & set(failed_checks)) else (raw_svg or raw_png),
                "resolved_path": str(png_path),
                "asset_kind": "png",
                "reason": "check_failed",
                "failed_checks": failed_checks,
            }
            if svg_size_error is not None:
                failure["svg_error"] = svg_size_error
            failures.append(failure)
        rows.append(row)

    passed = sum(1 for row in rows if row.get("status") == "pass")
    report = {
        "out": str(out_dir),
        "renderer_dependency": "none",
        "rows": rows,
        "failures": failures,
        "errors": errors,
        "summary": {
            "figures": len(rows),
            "passed": passed,
            "failed": [row["figure_id"] for row in rows if row["status"] != "pass"],
            "failed_assets": [item.get("asset") for item in failures],
            "failure_count": len(failures),
        },
        "status": "pass" if rows and all(row["status"] == "pass" for row in rows) and not errors else "fail",
    }
    _write_report(report_path, report)
    return report, report_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent PNG preview audit (no browser)")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)
    try:
        report, path = audit(args.out, args.report)
    except Exception as exc:  # last-resort structured failure, never a bare traceback
        payload = {
            "status": "fail",
            "out": args.out,
            "rows": [],
            "failures": [],
            "errors": [
                {
                    "code": "png_audit_exception",
                    "asset": args.out,
                    "detail": "%s: %s" % (type(exc).__name__, exc),
                }
            ],
            "summary": {"figures": 0, "passed": 0, "failed": [], "failed_assets": [], "failure_count": 0},
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"status": report["status"], "summary": report["summary"], "report": str(path)}, ensure_ascii=False, indent=2))
    for row in report["rows"]:
        print(
            "%-10s %s size=%s mode=%s alpha=%s ink=%s"
            % (
                row.get("figure_id"),
                row.get("status"),
                row.get("pillow_size"),
                row.get("pillow_mode"),
                row.get("has_alpha"),
                row.get("ink_pixels"),
            )
        )
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
