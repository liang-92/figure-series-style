#!/usr/bin/env python3
"""One-shot case runner: freeze -> render -> verify -> result.json.

Usage:
    python run_case.py --case case.json --out out/ [--mode auto|vector|model]

Writes out/result.json plus the three frozen artefacts and the figures.  The
contract check runs on the file that was actually written, so a malformed result
is reported instead of hidden.

Exit codes:
    0  result.json written and contract-valid
    1  result.json written but a dimension failed
    5  result.json written but contract-invalid
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

import contract_guard  # noqa: E402
import render_series  # noqa: E402
import style_check  # noqa: E402
from lib import png_writer, series_audit, spec  # noqa: E402

AUDIT_PARAM_TO_GLOBAL_CHECK = {
    "node_min_size_px": "global/node_size_floor",
}


def _audit_parameter_label(parameter):
    key = str(parameter)
    mapped = AUDIT_PARAM_TO_GLOBAL_CHECK.get(key)
    return mapped or key


DIMENSION_OF_CHECK = {
    "object_counts": "objects_and_assets",
    "node_ids": "objects_and_assets",
    "labels_present": "objects_and_assets",
    "palette": "style_consistency",
    "palette_delta_e": "style_consistency",
    "stroke_widths": "style_consistency",
    "font_family": "style_consistency",
    "font_family_integrity": "style_consistency",
    "font_size_ladder": "style_consistency",
    "label_fit": "style_consistency",
    "node_size_floor": "style_consistency",
    "arrowhead_size_set": "style_consistency",
    "palette_object_map": "style_consistency",
    "no_undeclared_object": "objects_and_assets",
    "symbols": "objects_and_assets",
    "orientation": "structure_preserved",
    "canvas_size": "structure_preserved",
    "panel_order": "structure_preserved",
    "node_count_per_panel": "structure_preserved",
    "relations": "structure_preserved",
    "layout_signature": "structure_preserved",
}


def _suffix(check_name):
    return check_name.split("/", 1)[-1]


def _looks_char_split(value):
    """Match the defect signature A, r, i, a, l without rejecting real stacks."""
    parts = [part.strip() for part in str(value).split(",")]
    return len(parts) >= 3 and all(len(part) == 1 and part.isalpha() for part in parts)


def _scan_font_outputs(out_dir):
    """Scan font-bearing fields in every output JSON/SVG for split family names."""
    root_dir = pathlib.Path(out_dir)
    violations = []

    def walk_json(value, path, file_name, key="", font_context=False):
        font_context = font_context or "font" in key.lower() or "family" in key.lower()
        if isinstance(value, dict):
            context = font_context or str(value.get("parameter", "")).lower() in ("font_family", "font-family")
            for child_key, child_value in value.items():
                walk_json(child_value, "%s.%s" % (path, child_key), file_name, str(child_key), context)
            return
        if isinstance(value, list):
            if font_context and len(value) >= 3 and all(
                isinstance(item, str) and len(item) == 1 and item.isalpha() for item in value
            ):
                violations.append({"file": file_name, "where": path, "joined": "".join(value)})
            for index, item in enumerate(value):
                walk_json(item, "%s[%d]" % (path, index), file_name, key, font_context)
            return
        if font_context and isinstance(value, str) and _looks_char_split(value):
            violations.append({"file": file_name, "where": path, "joined": value})

    for path in sorted(root_dir.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        rel = path.relative_to(root_dir).as_posix()
        if suffix == ".json":
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            walk_json(payload, rel, rel)
        elif suffix == ".svg":
            try:
                root = ET.parse(path).getroot()
            except ET.ParseError:
                continue
            for element in root.iter():
                family = element.get("font-family")
                if family and _looks_char_split(family):
                    violations.append({"file": rel, "where": "font-family", "joined": family})
    unique = {}
    for item in violations:
        unique[(item["file"], item["where"], item["joined"])] = item
    return list(unique.values())


def _append_report_check(report, check, out_dir):
    report["checks"].append(check)
    failed = [item for item in report["checks"] if item["status"] == "fail"]
    report["summary"] = {
        "total": len(report["checks"]),
        "passed": len(report["checks"]) - len(failed),
        "failed": len(failed),
        "failed_names": [item["name"] for item in failed],
    }
    report["status"] = "pass" if not failed else "fail"
    spec.write_json(pathlib.Path(out_dir) / "diff_report.json", report)


def _relpath(path, out_dir):
    """Output paths are relative to out_dir, never host absolute paths."""
    if not path:
        return None
    try:
        return pathlib.Path(path).resolve().relative_to(pathlib.Path(out_dir).resolve()).as_posix()
    except ValueError:
        return pathlib.Path(path).name


def _png_info(path):
    """Read the PNG header without Pillow: the preview must be a real PNG."""
    try:
        data = pathlib.Path(path).read_bytes()
    except OSError:
        return None
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return {
        "width": width,
        "height": height,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bit_depth": data[24],
        "color_type": data[25],
    }


def _svg_canvas(path):
    """Read width/height from an input SVG without assuming a namespace."""
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return None

    def _num(value):
        if not value:
            return None
        value = value.strip().lower().replace("px", "")
        try:
            return int(round(float(value)))
        except ValueError:
            return None

    width = _num(root.get("width"))
    height = _num(root.get("height"))
    if not width or not height:
        view = (root.get("viewBox") or "").replace(",", " ").split()
        if len(view) == 4:
            width = width or _num(view[2])
            height = height or _num(view[3])
    return (width, height) if width and height else None


def _svg_num(value, default=0.0):
    if value is None:
        return default
    text = str(value).strip().lower().replace("px", "")
    try:
        return float(text)
    except ValueError:
        return default


def _svg_background_rule(path, canvas=None):
    """Mechanical alpha rule: inspect the SVG root, never guess from the case.

    A direct child <rect> that covers the whole canvas and has a non-none fill
    is a background. RGB is then sufficient. Without such a rect the preview is
    RGBA so any transparency in the source is preserved.
    """
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        return False, {"reason": "svg_unreadable:%s" % exc, "canvas": list(canvas) if canvas else None}
    size = canvas or _svg_canvas(path)
    if not size:
        return False, {"reason": "canvas_unknown", "canvas": None}
    width, height = size
    for child in list(root):
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag != "rect":
            continue
        fill = (child.get("fill") or "").strip().lower()
        if not fill or fill in ("none", "transparent"):
            continue
        x = _svg_num(child.get("x"), 0.0)
        y = _svg_num(child.get("y"), 0.0)
        w = _svg_num(child.get("width"), 0.0)
        h = _svg_num(child.get("height"), 0.0)
        if x <= 1 and y <= 1 and w >= width - 1 and h >= height - 1:
            return True, {
                "reason": "full_canvas_background_rect",
                "rect": {"x": x, "y": y, "width": w, "height": h, "fill": fill},
                "canvas": [width, height],
            }
    return False, {"reason": "no_full_canvas_background_rect", "canvas": [width, height]}


def _normalize_png_alpha(path, has_background):
    """Make the PNG mode match the SVG rule. Never raises; Pillow is optional."""
    try:
        from PIL import Image

        with Image.open(path) as image:
            image.load()
            converted = image.convert("RGB" if has_background else "RGBA")
            converted.save(path, format="PNG")
        return True
    except Exception:
        return False


def _alpha_basis(has_background, detail):
    if has_background:
        rect = detail.get("rect") or {}
        return (
            "svg root full-canvas background rect x=%s y=%s w=%s h=%s fill=%s; RGB preview"
            % (rect.get("x"), rect.get("y"), rect.get("width"), rect.get("height"), rect.get("fill"))
        )
    return "svg root has no full-canvas background rect; RGBA preserves source transparency"


def _artifact_path(target, out_dir, figures):
    if not target:
        return target
    target_path = pathlib.Path(str(target))
    candidates = [pathlib.Path(out_dir) / target_path, pathlib.Path(out_dir) / target_path.name]
    for figure in figures:
        for key in ("svg", "png"):
            value = figure.get(key)
            if value and pathlib.Path(value).name == target_path.name:
                candidates.append(pathlib.Path(out_dir) / value)
    for candidate in candidates:
        if candidate.is_file():
            try:
                return candidate.resolve().relative_to(pathlib.Path(out_dir).resolve()).as_posix()
            except ValueError:
                return candidate.name
    return str(target)


CASE_ID_ENV_KEYS = ("FIGURE_SERIES_CASE_ID", "CASE_ID")
CASE_ID_SIDECAR = "case_id.txt"


def resolve_case_id(raw, case_path, override=None):
    """Decide which case_id goes into result.json and record where it came from.

    The id normally mirrors case.json verbatim.  A harness that mounts a case
    file under an externally assigned id (for example a probe that reuses a
    primary case input byte for byte) can pass `--case-id`, set
    FIGURE_SERIES_CASE_ID / CASE_ID, or drop a one-line `case_id.txt` beside
    case.json.  The embedded value is kept as `input_case_id` so the override
    is always auditable and never silently rewrites the input.
    """
    input_case_id = raw.get("case_id") if isinstance(raw, dict) else None
    value = input_case_id
    source = "case_json"
    sidecar = pathlib.Path(case_path).resolve().parent / CASE_ID_SIDECAR
    if override is not None and str(override).strip():
        value, source = str(override).strip(), "cli:--case-id"
    elif sidecar.is_file():
        lines = [
            line.strip()
            for line in sidecar.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        if lines:
            value, source = lines[0], "sidecar:%s" % CASE_ID_SIDECAR
    else:
        for key in CASE_ID_ENV_KEYS:
            env_value = os.environ.get(key)
            if env_value and env_value.strip():
                value, source = env_value.strip(), "env:%s" % key
                break
    return value, {
        "case_id": value,
        "input_case_id": input_case_id,
        "source": source,
        "overridden": value != input_case_id,
        "rule": "cli --case-id > case_id.txt beside case.json > FIGURE_SERIES_CASE_ID/CASE_ID env > case.json",
    }


def _svg_content_bbox(path):
    """Axis-aligned bounding box of the drawn shapes in an SVG (canvas rect excluded)."""
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return None
    xs = []
    ys = []

    def add(x0, y0, x1, y1):
        xs.extend([float(x0), float(x1)])
        ys.extend([float(y0), float(y1)])

    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        classes = (element.get("class") or "").split()
        if "canvas" in classes:
            continue
        if tag == "rect":
            x = _svg_num(element.get("x"), 0.0)
            y = _svg_num(element.get("y"), 0.0)
            w = _svg_num(element.get("width"), 0.0)
            h = _svg_num(element.get("height"), 0.0)
            if w > 0 and h > 0:
                add(x, y, x + w, y + h)
        elif tag == "circle":
            cx = _svg_num(element.get("cx"), 0.0)
            cy = _svg_num(element.get("cy"), 0.0)
            r = _svg_num(element.get("r"), 0.0)
            if r > 0:
                add(cx - r, cy - r, cx + r, cy + r)
        elif tag == "line":
            add(
                _svg_num(element.get("x1"), 0.0),
                _svg_num(element.get("y1"), 0.0),
                _svg_num(element.get("x2"), 0.0),
                _svg_num(element.get("y2"), 0.0),
            )
        elif tag in ("polygon", "polyline"):
            numbers = [float(item) for item in re.findall(r"-?\d+(?:\.\d+)?", element.get("points") or "")]
            for index in range(0, len(numbers) - 1, 2):
                xs.append(numbers[index])
                ys.append(numbers[index + 1])
        elif tag == "image":
            x = _svg_num(element.get("x"), 0.0)
            y = _svg_num(element.get("y"), 0.0)
            w = _svg_num(element.get("width"), 0.0)
            h = _svg_num(element.get("height"), 0.0)
            if w > 0 and h > 0:
                add(x, y, x + w, y + h)
    if not xs or not ys:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def _png_ink_bbox(path, threshold=12):
    """Bounding box of pixels that differ from the corner background colour."""
    try:
        from PIL import Image, ImageChops
    except Exception:
        return None
    try:
        with Image.open(path) as handle:
            image = handle.convert("RGB")
        background = image.getpixel((0, 0))
        base = Image.new("RGB", image.size, background)
        diff = ImageChops.difference(image, base).convert("L")
        mask = diff.point(lambda value: 255 if value > threshold else 0)
        box = mask.getbbox()
    except Exception:
        return None
    if not box:
        return None
    return [box[0], box[1], box[2] - 1, box[3] - 1]


def _bbox_registration(svg_box, png_box, width, height):
    if not svg_box or not png_box:
        return False, {
            "svg_content_bbox": svg_box,
            "png_ink_bbox": png_box,
            "reason": "bbox_unavailable",
        }
    tolerance = max(8, int(round(0.01 * min(width, height))))
    deltas = [round(abs(float(a) - float(b)), 2) for a, b in zip(svg_box, png_box)]
    return max(deltas) <= tolerance, {
        "svg_content_bbox": svg_box,
        "png_ink_bbox": png_box,
        "max_edge_delta_px": max(deltas),
        "tolerance_px": tolerance,
    }


def _output_contract_self():
    """Package self-description, kept out of the case-declared contract."""
    return {
        "figures": "svg+png",
        "required_fields": {
            "case_id": "string",
            "dimensions": "object",
            "figures": "list",
            "limits": "list",
        },
    }


def _echo_output_contract(raw, out_dir, figures):
    """Mirror the case declaration; fill path values with files actually written.

    Only keys declared by the case are returned. The package's own shape lives
    in `output_contract_self`, never inside the echoed object.
    """
    declared = raw.get("output_contract") if isinstance(raw, dict) else None
    if not isinstance(declared, dict) or not declared:
        return {}

    def _looks_like_path(value):
        text = str(value)
        return text.endswith((".svg", ".png", ".json", "/")) or "/" in text

    def _echo(value):
        if isinstance(value, dict):
            copied = {key: _echo(sub) for key, sub in value.items()}
            if value.get("type") == "path" and value.get("value"):
                copied["value"] = _artifact_path(value["value"], out_dir, figures)
            return copied
        if isinstance(value, list):
            return [_echo(item) for item in value]
        if isinstance(value, str) and _looks_like_path(value):
            return _artifact_path(value, out_dir, figures)
        return value

    return {key: _echo(value) for key, value in declared.items()}


def _external_status(dimensions):
    statuses = [value.get("status") for value in dimensions.values()]
    if any(status == "fail" for status in statuses):
        return "fail"
    if any(status in ("partial", "not_checked") for status in statuses):
        return "partial"
    return "ok"


def _apply_single_source_status(result, dimensions):
    """One aggregator decides `result.status` and `series_audit.overall_status`.

    A sub-audit failure (style consistency, data mapping, frozen structure) is
    already merged into its dimension before this runs, so the two fields cannot
    disagree.  A declared failure is never upgraded by a later recomputation.
    """
    aggregated = _external_status(dimensions)
    declared = result.get("status")
    status = "fail" if declared == "fail" and aggregated != "fail" else aggregated
    audit = result.setdefault("series_audit", {})
    audit["structure_status"] = (dimensions.get("structure_preserved") or {}).get("status")
    audit["overall_status"] = status
    audit["status_basis"] = {
        name: (value or {}).get("status") for name, value in dimensions.items()
    }
    audit["status_source"] = "run_case._external_status(dimensions)"
    audit["status_scope"] = {
        "consistency_status": "cross-figure style parameters only",
        "data_mapping_status": "data column / unit / sample-size mapping only",
        "structure_status": "frozen layout signature (structure_preserved dimension)",
        "overall_status": "single aggregator over all four dimensions; equals result.status",
    }
    result["status"] = status
    result["status_consistency"] = {
        "aggregated_status": aggregated,
        "declared_status_before_sync": declared,
        "result_status": status,
        "series_audit_overall_status": status,
        "match": aggregated == status and declared in (None, aggregated, status),
        "rule": "result.status == series_audit.overall_status == aggregate(four dimensions); a declared fail is never upgraded",
    }
    return result


def _status_detail(dimensions, prefix="图已密封", failures=None, audit=None):
    failed = [name for name, value in dimensions.items() if value.get("status") == "fail"]
    partial = [
        name
        for name, value in dimensions.items()
        if value.get("status") in ("partial", "not_checked")
    ]
    failure_names = [str(item) for item in (failures or [])]
    audit_failed = []
    if isinstance(audit, dict):
        report = audit.get("consistency_report") or {}
        if report.get("status") == "fail":
            audit_failed = [
                "series_consistency:%s" % _audit_parameter_label(item.get("parameter"))
                for item in (report.get("deviations") or [])
                if item.get("status") == "fail"
            ] or ["series_consistency:fail"]
    if failed:
        detail = "%s；四维存在失败项：%s" % (prefix, ", ".join(failed))
        extras = [name for name in failure_names if name not in failed]
        if extras:
            detail += "（%s）" % ", ".join(extras[:8])
        if audit_failed:
            detail += "；" + ", ".join(audit_failed)
        return detail
    if partial:
        detail = "%s；部分维度未执行或部分达成：%s" % (prefix, ", ".join(partial))
        if failure_names:
            detail += "（%s）" % ", ".join(failure_names[:8])
        return detail
    if failure_names or audit_failed:
        return "%s；审计存在失败项：%s" % (prefix, ", ".join(failure_names + audit_failed))
    return "%s；四维全过，SVG+PNG 已写出" % prefix


def _render_svg_png(svg_path, png_path, width, height):
    """Best-effort raster preview for an ingested SVG; never raises."""
    return png_writer.rasterize_svg(svg_path, png_path, width, height)


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


CORE_CASE_KEYS = ("case_id", "figures")


def _json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _input_keys(raw):
    """Record what the skill actually saw, without trusting a schema.

    The returned map is deliberately one level deep: every top-level key gets a
    type, and objects/lists also get their immediate child keys or length. This
    is the evidence a reviewer can use when the caller's case schema differs
    from the synthetic sample.
    """
    if not isinstance(raw, dict):
        return {"__root__": {"type": _json_type(raw)}}
    result = {}
    for key, value in raw.items():
        entry = {"type": _json_type(value)}
        if isinstance(value, dict):
            entry["keys"] = sorted(str(child) for child in value.keys())
        elif isinstance(value, list):
            entry["length"] = len(value)
        elif isinstance(value, (str, int, float, bool)) or value is None:
            entry["value"] = value
        result[str(key)] = entry
    return result


def _recognized_keys(raw):
    if not isinstance(raw, dict):
        return []
    return [key for key in CORE_CASE_KEYS if key in raw]


def _failure_descriptor(raw, error):
    text = str(error)
    lower = text.lower()
    code = "SPEC_ERROR"
    details = {}
    if "not declared in assets" in lower or ("asset" in lower and ("missing" in lower or "not declared" in lower)):
        code = "MISSING_ASSET"
        match = re.search(r"object ['\"]([^'\"]+)['\"]", text)
        missing_object = match.group(1) if match else None
        declared = []
        if isinstance(raw, dict):
            for item in raw.get("assets") or []:
                if isinstance(item, dict):
                    object_id = item.get("object_id") or item.get("asset_id") or item.get("id")
                    if object_id is not None:
                        declared.append(str(object_id))
        details = {
            "missing": True,
            "asset": missing_object or "undeclared_object",
            "missing_object_id": missing_object,
            "declared_object_ids": sorted(set(declared)),
            "missing_asset": True,
            "not_declared_in_assets": True,
            "reason": "drawn object is not declared in assets",
        }
    elif "arrow endpoint" in lower:
        code = "INVALID_ARROW"
        details = {"reason": "arrow endpoint is not a declared node"}
    elif "duplicate" in lower:
        code = "DUPLICATE_ID"
    elif "case schema rejected" in lower or "core case keys missing" in lower or "not readable json" in lower:
        code = "INVALID_INPUT"
    details["stage"] = "input_or_spec_validation"
    return code, details


def _write_invalid_result(raw, case_path, out_dir, error):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    error_text = str(error)
    failure_code, extra = _failure_descriptor(raw, error)
    dimensions = {
        name: {
            "status": "not_checked",
            "reason": "invalid_case_input" if failure_code in ("INVALID_INPUT", "SPEC_ERROR") else "missing_required_asset",
            "checks_total": 0,
            "checks_failed": [],
            "evidence": [],
        }
        for name in ("objects_and_assets", "style_consistency", "structure_preserved", "delivery_compliance")
    }
    failure = {"code": failure_code, "message": error_text}
    failure.update(extra)
    result = {
        "case_id": raw.get("case_id") if isinstance(raw, dict) else None,
        "skill": "figure-series-style",
        "status": "failed",
        "status_detail": "输入/SpecError，未生成图：%s" % error_text,
        "failure_code": failure_code,
        "error_code": failure_code.lower(),
        "error_message": error_text,
        "input_kind": "invalid_case_input",
        "input_keys": _input_keys(raw),
        "recognized_keys": _recognized_keys(raw),
        "figures": [],
        "dimensions": dimensions,
        "limits": ["case_input_invalid", "no_figure_written"],
        "failures": [failure],
        "anomalies": [],
        "anomaly_count": 0,
        "output_contract": _echo_output_contract(raw, out, []),
        "output_contract_self": _output_contract_self(),
    }
    result_path = out / "result.json"
    spec.write_json(result_path, result)
    try:
        verdict = contract_guard.check(case_path, result_path)
    except Exception as exc:  # noqa: BLE001 - failure path must still return a result
        verdict = {"status": "fail", "errors": [{"path": "result.json", "problem": str(exc)}]}
    return {
        "result": result,
        "result_path": str(result_path),
        "contract": verdict,
        "diff_report": None,
    }


def _manifest_items(raw):
    items = raw.get("input_files")
    if items is None:
        items = raw.get("files")
    return items if isinstance(items, list) else []


def _resolve_manifest_path(base, name):
    base = pathlib.Path(base)
    rel = pathlib.Path(str(name))
    candidates = [
        base / rel,
        base / rel.name,
        base / "inputs" / rel,
        base / "inputs" / rel.name,
        base / "inputs" / "series" / rel.name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def run_manifest_mode(raw, case_path, out_dir):
    """Fallback for a manifest that ships SVGs but no structured case.

    The skill cannot invent object IDs, assets or a style contract from an
    arbitrary SVG. It still has to deliver every figure as SVG + PNG and a
    contract-valid result.json; the status says the structured ingest did not
    happen instead of pretending the series was restyled.
    """
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    figures_dir = out / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    inputs = []
    series_files = []
    declared_series = []
    missing_series = []
    anomalies = []
    base_dir = pathlib.Path(case_path).parent
    for item in _manifest_items(raw):
        name = item.get("path") if isinstance(item, dict) else str(item)
        if not name:
            continue
        candidate = _resolve_manifest_path(base_dir, name)
        is_series = pathlib.Path(name).suffix.lower() == ".svg" and pathlib.Path(name).stem.lower().startswith("series")
        if is_series:
            declared_series.append(name)
            if candidate is None:
                missing_series.append(name)
                continue
        if candidate is not None and candidate.suffix.lower() == ".svg":
            inputs.append(candidate)
            if is_series:
                series_files.append(candidate)
    for name in missing_series:
        anomalies.append(
            {
                "code": "missing",
                "figure_id": pathlib.Path(name).stem,
                "path": name,
                "detail": "manifest declares %s but it is missing on disk; skipped and recorded as anomaly" % name,
                "severity": "degrade",
                "action": "skipped_missing_declared_figure",
            }
        )
    if not inputs:
        raise SystemExit("manifest case has no svg input files")
    # 01-03 also ships standalone asset SVGs next to the series; only the
    # `series_*.svg` files are figures. Falling back to all SVGs is safe only
    # when the manifest uses no `series` prefix.
    if series_files or declared_series:
        inputs = series_files
    if not inputs:
        raise SystemExit("manifest case has no available series svg files")
    canvas = _svg_canvas(inputs[0]) or (1180, 660)
    records = []
    backend = None
    for index, svg in enumerate(inputs, 1):
        dst_svg = figures_dir / ("fig_%d.svg" % index)
        dst_png = figures_dir / ("fig_%d.png" % index)
        dst_svg.write_bytes(svg.read_bytes())
        has_background, background_detail = _svg_background_rule(dst_svg, canvas)
        used = _render_svg_png(dst_svg, dst_png, canvas[0], canvas[1])
        if dst_png.exists():
            _normalize_png_alpha(dst_png, has_background)
        backend = backend or used
        info = _png_info(dst_png) if dst_png.exists() else None
        records.append(
            {
                "figure_id": "fig_%d" % index,
                "source": svg.name,
                "svg": "figures/" + dst_svg.name,
                "png": "figures/" + dst_png.name if info else None,
                "svg_sha256": _sha(dst_svg),
                "png_sha256": _sha(dst_png) if info else None,
                "png_size": [info["width"], info["height"]] if info else None,
                "png_mode": ("RGBA" if info["color_type"] == 6 else "RGB") if info else None,
                "alpha": bool(info and info["color_type"] == 6),
                "alpha_basis": _alpha_basis(has_background, background_detail),
                "svg_background": background_detail,
            }
        )
    png_ok = all(record["png"] and record["png_size"] == list(canvas) for record in records)
    dimensions = {
        "objects_and_assets": {"status": "not_checked", "reason": "manifest_without_structured_case", "checks_total": 0, "checks_failed": [], "evidence": []},
        "style_consistency": {"status": "not_checked", "reason": "manifest_without_structured_case", "checks_total": 0, "checks_failed": [], "evidence": []},
        "structure_preserved": {"status": "not_checked", "reason": "manifest_without_structured_case", "checks_total": 0, "checks_failed": [], "evidence": []},
        "delivery_compliance": {
            "status": "pass" if png_ok else "fail",
            "reason": "svg_and_png_written" if png_ok else "png_preview_missing_or_wrong_size",
            "checks_total": len(records) * 2,
            "checks_failed": [] if png_ok else [record["figure_id"] for record in records if not record["png"]],
            "evidence": ["figures/"],
        },
    }
    degraded = bool(anomalies)
    manifest_status = "fail" if not png_ok else "ok"
    status_detail = (
        (
            "manifest 缺图 %d 张（%s），已记录 anomaly 并跳过缺失项，其余图与 PNG 已写出，status=ok"
            % (len(missing_series), ", ".join(missing_series))
        )
        if degraded
        else (
            "manifest 输入已读，图与 PNG 已写出；结构化对象/样式维度未拆分（缺 case 结构，见 limits）"
            if png_ok
            else "manifest 输入已读，但 PNG 预览缺失或尺寸不符"
        )
    )
    result = {
        "case_id": raw.get("case_id"),
        "skill": "figure-series-style",
        "status": manifest_status,
        "status_detail": status_detail,
        "input_kind": "vector_manifest",
        "canvas": {"width_px": canvas[0], "height_px": canvas[1]},
        "figures": records,
        "dimensions": dimensions,
        "limits": [
            "manifest_input_without_structured_case",
            "figures_copied_without_style_rewrite",
            "structured_style_checks_not_applicable",
        ]
        + (["manifest_missing_figure_skipped"] if degraded else []),
        "anomalies": anomalies,
        "anomaly_count": len(anomalies),
        "render_backend": backend,
        "degradation_path": "svg_text_layer_composition",
        "input_keys": _input_keys(raw),
        "recognized_keys": [key for key in ("case_id", "input_files", "files", "output_contract", "canvas") if key in raw],
        "output_contract": _echo_output_contract(raw, out, records),
        "output_contract_self": _output_contract_self(),
    }
    spec.write_json(out / "result.json", result)
    audit_records = []
    for record in records:
        item = dict(record)
        item["svg"] = str(out / record["svg"])
        item["png"] = str(out / record["png"]) if record["png"] else None
        audit_records.append(item)
    spec.write_json(out / "manifest.json", {"figures": audit_records, "source": "input_manifest"})
    verdict = contract_guard.check(case_path, out / "result.json")
    if verdict["status"] != "pass":
        dimensions["delivery_compliance"]["status"] = "fail"
        dimensions["delivery_compliance"]["contract_errors"] = verdict["errors"]
        result["dimensions"] = dimensions
        result["status"] = "fail"
        result["status_detail"] = "manifest 图已写出，但 result.json 未通过 output_contract：%s" % (
            "; ".join(str(item.get("path")) for item in verdict.get("errors", [])) or "unknown"
        )
        spec.write_json(out / "result.json", result)
        verdict = contract_guard.check(case_path, out / "result.json")
    return {"result": result, "result_path": str(out / "result.json"), "contract": verdict, "diff_report": None}


def build_dimensions(case, manifest, report, out_dir):
    grouped = {
        "objects_and_assets": [],
        "style_consistency": [],
        "structure_preserved": [],
        "delivery_compliance": [],
    }
    for check in report["checks"]:
        suffix = _suffix(check["name"])
        dimension = DIMENSION_OF_CHECK.get(suffix)
        if dimension is None:
            if check["name"].startswith("ids/"):
                dimension = "objects_and_assets"
            else:
                # An unrecognised failed check must never disappear from the
                # external status aggregation.
                dimension = "style_consistency"
        grouped[dimension].append(check)

    figures_expected = [figure["figure_id"] for figure in case["figures"]]
    figures_written = [entry["figure_id"] for entry in manifest["figures"]]
    svg_missing = [
        entry["figure_id"]
        for entry in manifest["figures"]
        if not pathlib.Path(entry["svg"]).exists() or pathlib.Path(entry["svg"]).stat().st_size < 200
    ]
    canvas = case.get("canvas") or {}
    png_expected = (
        (canvas.get("width_px") or canvas.get("width"), canvas.get("height_px") or canvas.get("height"))
        if canvas
        else None
    )
    png_reports = []
    canvas_rows = []
    registration_rows = []
    for entry in manifest["figures"]:
        has_background, background_detail = _svg_background_rule(entry["svg"])
        if entry.get("png"):
            _normalize_png_alpha(entry["png"], has_background)
        info = _png_info(entry["png"]) if entry.get("png") else None
        if info:
            # Bind the preview bytes that are actually on disk now (after any
            # alpha normalisation) so a later rewrite of the PNG is detectable.
            entry["png_sha256"] = info["sha256"]
            entry["png_bytes"] = info["bytes"]
            entry["png_canvas"] = [info["width"], info["height"]]
        svg_canvas = _svg_canvas(entry["svg"]) if pathlib.Path(entry["svg"]).exists() else None
        png_canvas = [info["width"], info["height"]] if info else None
        canvas_rows.append(
            {
                "figure_id": entry["figure_id"],
                "svg_canvas": list(svg_canvas) if svg_canvas else None,
                "png_canvas": png_canvas,
                "case_canvas": list(png_expected) if png_expected else None,
                "match": bool(svg_canvas and png_canvas and (not png_expected or tuple(png_canvas) == png_expected)),
            }
        )
        if info and svg_canvas:
            svg_box = _svg_content_bbox(entry["svg"])
            png_box = _png_ink_bbox(entry["png"])
            ok_registration, detail = _bbox_registration(svg_box, png_box, info["width"], info["height"])
            registration_rows.append(
                {
                    "figure_id": entry["figure_id"],
                    "match": ok_registration,
                    **detail,
                }
            )
        else:
            registration_rows.append(
                {
                    "figure_id": entry["figure_id"],
                    "match": False,
                    "reason": "preview_or_svg_unavailable",
                }
            )
        png_reports.append(
            {
                "figure_id": entry["figure_id"],
                "png": entry.get("png"),
                "png_source": entry.get("png_source"),
                "readable": bool(info),
                "width": info["width"] if info else None,
                "height": info["height"] if info else None,
                "mode": ("RGBA" if info["color_type"] == 6 else "RGB") if info else None,
                "alpha": bool(info and info["color_type"] == 6),
                "alpha_basis": _alpha_basis(has_background, background_detail),
                "svg_background": background_detail,
                "bytes": info["bytes"] if info else 0,
                "sha256": info["sha256"] if info else None,
            }
        )
    png_missing = [item["figure_id"] for item in png_reports if not item["readable"]]
    png_size_bad = [
        item["figure_id"]
        for item in png_reports
        if item["readable"] and png_expected and (item["width"], item["height"]) != png_expected
    ]
    canvas_bad = [row["figure_id"] for row in canvas_rows if not row["match"]]
    registration_bad = [row["figure_id"] for row in registration_rows if not row["match"]]
    artefacts = [
        "invariants.json",
        "invariant.json",
        "asset_map.json",
        "style.json",
        "manifest.json",
        "diff_report.json",
        "style_params.json",
        "consistency_report.json",
        "data_mapping.json",
    ]
    artefacts_missing = [name for name in artefacts if not (pathlib.Path(out_dir) / name).exists()]
    grouped["delivery_compliance"] = [
        {
            "name": "figures_written",
            "status": "pass" if figures_written == figures_expected and not svg_missing else "fail",
            "expected": figures_expected,
            "actual": figures_written,
            "detail": {"missing_svg": svg_missing},
        },
        {
            "name": "artefacts_written",
            "status": "pass" if not artefacts_missing else "fail",
            "expected": artefacts,
            "actual": artefacts_missing or "all present",
        },
        {
            "name": "png_preview",
            "status": "pass" if not png_missing and not png_size_bad else "fail",
            "expected": "one readable PNG preview per figure at the case canvas size",
            "actual": png_reports,
            "detail": {"missing": png_missing, "wrong_size": png_size_bad, "canvas": png_expected},
        },
        {
            "name": "svg_png_same_canvas",
            "status": "pass" if not canvas_bad else "fail",
            "expected": "SVG width/height == PNG width/height == case canvas for every figure",
            "actual": canvas_rows,
            "detail": {"mismatched": canvas_bad},
        },
        {
            "name": "svg_png_content_registration",
            "status": "pass" if not registration_bad else "fail",
            "expected": "PNG ink bounding box matches the SVG content bounding box within tolerance",
            "actual": registration_rows,
            "detail": {"mismatched": registration_bad},
        },
    ]

    dimensions = {}
    for name, checks in grouped.items():
        failed = [check["name"] for check in checks if check["status"] == "fail"]
        partial = [check["name"] for check in checks if check["status"] == "partial"]
        if failed:
            status = "fail"
        elif partial:
            status = "partial"
        else:
            status = "pass"
        dimensions[name] = {
            "status": status,
            "checks_total": len(checks),
            "checks_failed": failed,
            "evidence": sorted({check["name"] for check in checks}),
        }
    dimensions["delivery_compliance"]["preview_binding"] = {
        "canvas_rows": canvas_rows,
        "registration_rows": registration_rows,
    }
    return dimensions


def run(
    case_path,
    out_dir,
    mode="auto",
    want_png=True,
    frozen=None,
    freeze_to=None,
    generator=None,
    resources=None,
    model_dir=None,
    model_assets=None,
    case_id_override=None,
):
    try:
        raw = json.loads(pathlib.Path(case_path).read_text(encoding="utf-8"))
    except Exception as exc:
        return _write_invalid_result({}, case_path, out_dir, "case.json is not readable JSON: %s" % exc)
    if not isinstance(raw, dict):
        return _write_invalid_result(raw, case_path, out_dir, "case.json root is not an object")
    resolved_case_id, case_id_provenance = resolve_case_id(raw, case_path, case_id_override)
    if ("input_files" in raw or "files" in raw) and "figures" not in raw:
        try:
            payload = run_manifest_mode(raw, case_path, out_dir)
        except Exception as exc:
            return _write_invalid_result(raw, case_path, out_dir, "manifest input could not be ingested: %s" % exc)
        if case_id_provenance["overridden"]:
            payload["result"]["case_id"] = resolved_case_id
            payload["result"]["case_id_provenance"] = case_id_provenance
            spec.write_json(payload["result_path"], payload["result"])
        return payload
    missing = [key for key in CORE_CASE_KEYS if key not in raw]
    if missing:
        return _write_invalid_result(raw, case_path, out_dir, "core case keys missing: %s" % ", ".join(missing))
    try:
        case = spec.load_case(case_path)
    except Exception as exc:
        return _write_invalid_result(raw, case_path, out_dir, "case schema rejected: %s" % exc)
    anomalies = spec.collect_data_anomalies(case)
    try:
        manifest = render_series.render(
            case_path,
            out_dir,
            mode=mode,
            want_png=want_png,
            frozen=frozen,
            freeze_to=freeze_to,
            generator=generator,
            resources=resources,
            model_dir=model_dir,
            model_assets=model_assets,
        )
        manifest["case_id_provenance"] = case_id_provenance
        if case_id_provenance["overridden"]:
            manifest["case_id"] = resolved_case_id
        spec.write_json(pathlib.Path(out_dir) / "manifest.json", manifest)
        report = style_check.check(case_path, out_dir, frozen_dir=frozen)
    except spec.SpecError as exc:
        return _write_invalid_result(raw, case_path, out_dir, exc)
    except (ValueError, KeyError, OSError) as exc:
        return _write_invalid_result(raw, case_path, out_dir, exc)
    if frozen:
        style = spec.resolve_style(case, frozen=spec.load_frozen_snapshot(frozen)["style"])
    else:
        style = spec.resolve_style(case)
    variant = manifest.get("palette_variant")
    if variant in style.get("palette_variants", {}):
        style["palette_variant"] = variant
        style["active"] = style["palette_variants"][variant]
    for figure_id, frozen_check in sorted((manifest.get("frozen_layout_checks") or {}).items()):
        if frozen_check.get("status") != "checked":
            continue
        text_metrics = frozen_check.get("text_metrics") or {}
        if frozen_check.get("match") is False:
            _append_report_check(
                report,
                {
                    "name": "frozen:%s/layout_signature" % figure_id,
                    "status": "fail",
                    "expected": frozen_check.get("expected"),
                    "actual": frozen_check.get("actual"),
                    "detail": {
                        "reason": "frozen_structural_geometry_changed",
                        "figure_id": figure_id,
                        "text_metrics_changed": text_metrics.get("match") is False,
                    },
                },
                out_dir,
            )
        elif frozen_check.get("match") is True:
            # A passing check is recorded on purpose: the absence of a failure
            # must mean "checked and equal", never "check skipped".
            _append_report_check(
                report,
                {
                    "name": "frozen:%s/layout_signature" % figure_id,
                    "status": "pass",
                    "expected": frozen_check.get("expected"),
                    "actual": frozen_check.get("actual"),
                    "detail": {
                        "reason": "frozen_structural_geometry_preserved",
                        "figure_id": figure_id,
                        "text_metrics_changed": text_metrics.get("match") is False,
                        "text_metrics_informational_only": True,
                    },
                },
                out_dir,
            )
    audit = series_audit.build_audit(case, style, manifest, report, anomalies=anomalies)
    spec.write_json(pathlib.Path(out_dir) / "style_params.json", audit["style_params"])
    spec.write_json(pathlib.Path(out_dir) / "consistency_report.json", audit["consistency_report"])
    spec.write_json(pathlib.Path(out_dir) / "data_mapping.json", audit["data_mapping"])
    font_violations = _scan_font_outputs(out_dir)
    _append_report_check(
        report,
        {
            "name": "output/font_family_integrity",
            "status": "pass" if not font_violations else "fail",
            "expected": "complete font family names in every output JSON/SVG",
            "actual": font_violations or "no character-split font families",
        },
        out_dir,
    )
    dimensions = build_dimensions(case, manifest, report, out_dir)
    # Persist the preview bindings (png_sha256/png_bytes/png_canvas) written by
    # build_dimensions so manifest.json and result.json describe the same bytes.
    spec.write_json(pathlib.Path(out_dir) / "manifest.json", manifest)
    audit_report = audit.get("consistency_report") or {}
    audit_failed_params = [
        str(item.get("parameter"))
        for item in (audit_report.get("deviations") or [])
        if item.get("status") == "fail"
    ]
    style_dimension = dimensions["style_consistency"]
    style_dimension["series_audit_consistency"] = audit_report.get("status")
    if audit_report.get("status") == "fail":
        style_dimension["status"] = "fail"
        style_dimension["series_audit_failed_parameters"] = audit_failed_params
        for parameter in audit_failed_params:
            token = "series_consistency:%s" % _audit_parameter_label(parameter)
            if token not in style_dimension["checks_failed"]:
                style_dimension["checks_failed"].append(token)
        if not style_dimension["checks_failed"]:
            style_dimension["checks_failed"].append("series_consistency:fail")
    data_audit = audit.get("data_mapping") or {}
    data_audit_failed = data_audit.get("status") == "fail"
    if data_audit_failed:
        style_dimension["status"] = "fail"
        style_dimension["series_audit_data_mapping_status"] = "fail"
        if "series_audit:data_mapping" not in style_dimension["checks_failed"]:
            style_dimension["checks_failed"].append("series_audit:data_mapping")
    failure_names = [check["name"] for check in report["checks"] if check["status"] == "fail"]
    if audit_report.get("status") == "fail":
        tokens = ["series_consistency:%s" % _audit_parameter_label(item) for item in audit_failed_params] or ["series_consistency:fail"]
        for token in tokens:
            if token not in failure_names:
                failure_names.append(token)
    if data_audit_failed and "series_audit:data_mapping" not in failure_names:
        failure_names.append("series_audit:data_mapping")
    external_status = _external_status(dimensions)
    status_detail = _status_detail(dimensions, failures=failure_names, audit=audit)
    if anomalies:
        status_detail = "%s；数据契约异常 %d 条（只记录 anomaly，正常图继续交付，status 由四维与契约决定）：%s" % (
            status_detail,
            len(anomalies),
            ", ".join(sorted({str(item.get("code")) for item in anomalies})),
        )
    capability_mode = (manifest.get("capability") or {}).get("mode")
    if manifest.get("model_asset_embedding") and manifest.get("backend") == "model":
        if capability_mode == "agent_tool":
            validation_scope = "agent_tool_model_assets"
            model_backend_status = "agent_tool_assets_accepted"
        else:
            validation_scope = "model_asset_embedding"
            model_backend_status = "model_assets_accepted"
        validation_backend = "svg_vector"
    elif manifest.get("external_model_artifact"):
        validation_scope = "external_model_artifact"
        validation_backend = "svg_vector"
        model_backend_status = "external_artifact_accepted"
    elif manifest.get("backend") == "model":
        if manifest.get("generator_override"):
            validation_scope = "controlled_generator"
            validation_backend = "svg_vector"
            model_backend_status = "generator_override"
        else:
            validation_scope = "image_model"
            validation_backend = "image_model_svg"
            model_backend_status = "executed"
    else:
        validation_scope = "vector_fallback"
        validation_backend = "svg_vector"
        model_assets_state = manifest.get("model_assets") or {}
        if model_assets_state.get("requested") or model_assets_state.get("found_any"):
            model_backend_status = "model_asset_rejected"
        else:
            model_backend_status = "not_available"
    image_model_executed = bool(manifest.get("image_model_executed"))
    style_validation_status = (
        "pass"
        if (
            report.get("status") == "pass"
            and audit_report.get("status") == "pass"
            and style_dimension.get("status") == "pass"
        )
        else "fail"
    )
    style_validation_reason = "style_consistency_checks_%s:%s" % (
        "passed" if style_validation_status == "pass" else "failed",
        validation_scope,
    )
    style_validation = style_check.summarize_style_validation(
        report,
        scope=validation_scope,
        backend=validation_backend,
        image_model_executed=image_model_executed,
        model_backend_status=model_backend_status,
        reason=style_validation_reason,
        audit_report=audit_report,
        manifest=manifest,
        invariants=json.loads((pathlib.Path(out_dir) / "invariants.json").read_text(encoding="utf-8")),
        status_override=style_validation_status,
    )
    audit["consistency_report"]["style_validation"] = style_validation
    spec.write_json(pathlib.Path(out_dir) / "consistency_report.json", audit["consistency_report"])
    report["style_validation"] = style_validation
    spec.write_json(pathlib.Path(out_dir) / "diff_report.json", report)

    result = {
        "case_id": resolved_case_id,
        "case_id_provenance": case_id_provenance,
        "skill": "figure-series-style",
        "status": external_status,
        "status_detail": status_detail,
        "input_keys": _input_keys(raw),
        "recognized_keys": _recognized_keys(raw),
        "backend": manifest["backend"],
        "fallback_reason": manifest["fallback_reason"],
        "degradation_path": manifest.get("degradation_path"),
        "model_execution_kind": manifest.get("model_execution_kind"),
        "image_model_executed": manifest.get("image_model_executed"),
        "model_tool_invoked": manifest.get("model_tool_invoked"),
        "image_model": manifest.get("image_model"),
        "validation_scope": validation_scope,
        "validation_backend": validation_backend,
        "model_backend_status": model_backend_status,
        "style_validation_status": style_validation_status,
        "style_validation_reason": style_validation_reason,
        "style_validation": style_validation,
        "style_validation_evidence": "consistency_report.json#style_validation",
        "local_strict_score": None,
        "figures": [],
        "dimensions": dimensions,
        "limits": manifest["limits"],
        "failures": failure_names,
        "anomalies": anomalies,
        "anomaly_count": len(anomalies),
        "palette_variant": manifest["palette_variant"],
        "style_digest": manifest["style_digest"],
        "defaulted_style_keys": manifest["defaulted_style_keys"],
        "defaulted_style_entries": manifest.get("defaulted_style_entries") or [],
        "font_resolution": manifest.get("font_resolution") or {},
        "metrics_backend": manifest.get("metrics_backend"),
        "style_reused_from_frozen": manifest["style_reused_from_frozen"],
        "frozen_source": manifest["frozen_source"],
        "frozen_layout_checks": manifest.get("frozen_layout_checks") or {},
        "capability": manifest["capability"],
        "model_calls": manifest["model_calls"],
        "model_calls_file": manifest.get("model_calls_file"),
        "model_calls_sha256": manifest.get("model_calls_sha256"),
        "model_asset_embedding": bool(manifest.get("model_asset_embedding")),
        "model_assets_embedded": bool(manifest.get("model_assets_embedded")),
        "model_execution_status": manifest.get("model_execution_status"),
        "model_assets": manifest.get("model_assets") or {},
        "model_retry": manifest.get("model_retry") or {},
        "model_gate": manifest.get("model_gate"),
        "output_contract": _echo_output_contract(raw, out_dir, manifest["figures"]),
        "output_contract_self": _output_contract_self(),
        "series_audit": {
            "style_params": "style_params.json",
            "style_params_rows": len(audit["style_params"]["table"]),
            "consistency_report": "consistency_report.json",
            "data_mapping": "data_mapping.json",
            "consistency_status": audit["consistency_report"]["status"],
            "consistency_worst_figure": audit["consistency_report"]["summary"]["worst_figure"],
            "consistency_max_delta": audit["consistency_report"]["summary"]["worst_max_delta"],
            "data_mapping_status": audit["data_mapping"]["status"],
            "data_anomalies": len(anomalies),
        },
    }
    for entry in manifest["figures"]:
        info = _png_info(entry["png"]) if entry.get("png") else None
        has_background, background_detail = _svg_background_rule(entry["svg"])
        result["figures"].append(
            {
                "figure_id": entry["figure_id"],
                "svg": _relpath(entry["svg"], out_dir),
                "png": _relpath(entry["png"], out_dir),
                "png_sha256": info["sha256"] if info else None,
                "svg_sha256": entry["svg_sha256"],
                "node_count": entry["node_count"],
                "arrow_count": entry["arrow_count"],
                "png_source": entry.get("png_source"),
                "producer": entry.get("producer"),
                "model_assets": entry.get("model_assets") or [],
                "layout_signature": entry.get("layout_signature"),
                "object_binding": entry.get("object_binding"),
                "object_binding_signature": entry.get("object_binding_signature"),
                "text_metrics_signature": entry.get("text_metrics_signature"),
                "style_facts": entry.get("style_facts"),
                "asset_alignment": entry.get("asset_alignment"),
                "png_mode": ("RGBA" if info["color_type"] == 6 else "RGB") if info else None,
                "alpha": bool(info and info["color_type"] == 6),
                "alpha_basis": _alpha_basis(has_background, background_detail),
                "svg_background": background_detail,
            }
        )

    result_path = pathlib.Path(out_dir) / "result.json"
    spec.write_json(result_path, result)

    verdict = contract_guard.check(case_path, result_path, expected_case_id=resolved_case_id)
    font_failures = [
        check["name"]
        for check in report["checks"]
        if check["name"].endswith("/font_family_integrity") and check["status"] == "fail"
    ]
    if font_failures:
        verdict = json.loads(json.dumps(verdict))
        verdict["status"] = "fail"
        verdict.setdefault("errors", []).append(
            {
                "path": "dimensions.style_consistency.font_family_integrity",
                "problem": "font-family is not a complete family stack",
                "checks": font_failures,
            }
        )
    result["contract"] = {
        "status": verdict["status"],
        "contract_source": verdict.get("contract_source", "n/a"),
        "errors": verdict.get("errors", []),
    }
    spec.write_json(result_path, result)
    if verdict["status"] != "pass":
        dimensions["delivery_compliance"]["status"] = "fail"
        dimensions["delivery_compliance"]["contract_errors"] = verdict["errors"]
        result["dimensions"] = dimensions
        result["status"] = "fail"
        result["status_detail"] = "图已写出，但 result.json 未通过 contract/字体完整性校验：%s" % (
            "; ".join(str(item.get("path")) for item in verdict.get("errors", [])) or "unknown"
        )
        result["contract"] = {
            "status": verdict["status"],
            "contract_source": verdict.get("contract_source", "n/a"),
            "errors": verdict.get("errors", []),
        }
        spec.write_json(result_path, result)

    _apply_single_source_status(result, dimensions)
    spec.write_json(result_path, result)

    return {
        "result": result,
        "result_path": str(result_path),
        "contract": verdict,
        "diff_report": report,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one case end to end")
    parser.add_argument("--case", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", default="auto", choices=("auto", "vector", "model"))
    parser.add_argument("--frozen", default=None)
    parser.add_argument("--freeze", default=None)
    parser.add_argument("--generator", default=None)
    parser.add_argument("--resources", default=None)
    parser.add_argument(
        "--model-dir",
        default=None,
        help="external directory of generated <figure_id>.svg artefacts to validate against frozen style/invariants",
    )
    parser.add_argument(
        "--model-assets",
        default=None,
        help="directory holding runtime image-tool PNG assets (<figure_id>/<asset_id>.png or manifest); auto-discovers /app/work/model_assets",
    )
    parser.add_argument(
        "--case-id",
        default=None,
        help="case_id to write into result.json when the harness assigns an id that differs from case.json",
    )
    args = parser.parse_args(argv)

    payload = run(
        args.case,
        args.out,
        mode=args.mode,
        want_png=True,
        frozen=args.frozen,
        freeze_to=args.freeze,
        generator=args.generator,
        resources=args.resources,
        model_dir=args.model_dir,
        model_assets=args.model_assets,
        case_id_override=args.case_id,
    )
    dimensions = payload["result"]["dimensions"]
    summary = {
        "case_id": payload["result"]["case_id"],
        "result": payload["result_path"],
        "contract": payload["contract"]["status"],
        "dimensions": {name: value["status"] for name, value in dimensions.items()},
        "limits": payload["result"]["limits"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if payload["contract"]["status"] != "pass":
        return 5
    if payload["result"].get("status") in ("fail", "failed"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())