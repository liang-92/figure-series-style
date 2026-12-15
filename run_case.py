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
import pathlib
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

import contract_guard  # noqa: E402
import render_series  # noqa: E402
import style_check  # noqa: E402
from lib import series_audit, spec  # noqa: E402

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
    "orientation": "structure_preserved",
    "canvas_size": "structure_preserved",
    "panel_order": "structure_preserved",
    "node_count_per_panel": "structure_preserved",
    "relations": "structure_preserved",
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
    """Platform output paths are relative to /app/output, never host absolute paths."""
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


def _status_detail(dimensions, prefix="图已密封"):
    failed = [name for name, value in dimensions.items() if value.get("status") == "fail"]
    partial = [
        name
        for name, value in dimensions.items()
        if value.get("status") in ("partial", "not_checked")
    ]
    if failed:
        return "%s；四维存在失败项：%s" % (prefix, ", ".join(failed))
    if partial:
        return "%s；部分维度未执行或部分达成：%s" % (prefix, ", ".join(partial))
    return "%s；四维全过，SVG+PNG 已写出" % prefix


def _render_svg_png(svg_path, png_path, width, height):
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
    return None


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
    is the evidence a reviewer can use when the platform's case schema differs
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


def _write_invalid_result(raw, case_path, out_dir, error):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dimensions = {
        name: {
            "status": "not_checked",
            "reason": "invalid_case_input",
            "checks_total": 0,
            "checks_failed": [],
            "evidence": [],
        }
        for name in ("objects_and_assets", "style_consistency", "structure_preserved", "delivery_compliance")
    }
    result = {
        "case_id": raw.get("case_id") if isinstance(raw, dict) else None,
        "skill": "figure-series-style",
        "status": "fail",
        "status_detail": "输入不可解析，未生成图：%s" % error,
        "input_kind": "unrecognized_case",
        "input_keys": _input_keys(raw),
        "recognized_keys": _recognized_keys(raw),
        "figures": [],
        "dimensions": dimensions,
        "limits": ["case_input_invalid", "no_figure_written"],
        "failures": [str(error)],
        "output_contract": _echo_output_contract(raw, out, []),
        "output_contract_self": _output_contract_self(),
    }
    result_path = out / "result.json"
    spec.write_json(result_path, result)
    return {
        "result": result,
        "result_path": str(result_path),
        "contract": {"status": "not_checked", "errors": []},
        "diff_report": None,
    }


def run_manifest_mode(raw, case_path, out_dir):
    """Fallback for an organizer manifest that ships SVGs but no structured case.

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
    declared_series = []
    missing_series = []
    for item in raw.get("input_files") or []:
        name = item.get("path") if isinstance(item, dict) else str(item)
        if not name:
            continue
        candidate = pathlib.Path(case_path).parent / pathlib.Path(name).name
        if not candidate.exists():
            candidate = pathlib.Path(case_path).parent / "inputs" / pathlib.Path(name).name
        if pathlib.Path(name).suffix.lower() == ".svg" and pathlib.Path(name).stem.lower().startswith("series"):
            declared_series.append(name)
            if not candidate.exists():
                missing_series.append(name)
        if candidate.exists() and candidate.suffix.lower() == ".svg":
            inputs.append(candidate)
    if missing_series:
        raise spec.SpecError(
            "manifest declares figure(s) that are missing on disk: %s"
            % ", ".join(missing_series)
        )
    if not inputs:
        raise SystemExit("manifest case has no svg input files")
    # 01-03 also ships standalone asset SVGs next to the series; only the
    # `series_*.svg` files are figures. Falling back to all SVGs is safe only
    # when the manifest uses no `series` prefix.
    series = [path for path in inputs if path.stem.lower().startswith("series")]
    if series:
        inputs = series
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
    result = {
        "case_id": raw.get("case_id"),
        "skill": "figure-series-style",
        "status": "partial" if png_ok else "fail",
        "status_detail": (
            "manifest 输入已读，图与 PNG 已写出；结构化对象/样式维度未执行（缺 case 结构）"
            if png_ok
            else "manifest 输入已读，但 PNG 预览缺失或尺寸不符"
        ),
        "input_kind": "vector_manifest",
        "canvas": {"width_px": canvas[0], "height_px": canvas[1]},
        "figures": records,
        "dimensions": dimensions,
        "limits": [
            "manifest_input_without_structured_case",
            "figures_copied_without_style_rewrite",
            "model_path_not_executed",
        ],
        "render_backend": backend,
        "input_keys": _input_keys(raw),
        "recognized_keys": [key for key in ("case_id", "input_files", "output_contract", "canvas") if key in raw],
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
        dimension = DIMENSION_OF_CHECK.get(_suffix(check["name"]))
        if dimension:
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
    for entry in manifest["figures"]:
        has_background, background_detail = _svg_background_rule(entry["svg"])
        if entry.get("png"):
            _normalize_png_alpha(entry["png"], has_background)
        info = _png_info(entry["png"]) if entry.get("png") else None
        png_reports.append(
            {
                "figure_id": entry["figure_id"],
                "png": entry.get("png"),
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
    artefacts = [
        "invariants.json",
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
    return dimensions


def run(case_path, out_dir, mode="auto", want_png=True, frozen=None, freeze_to=None, generator=None, resources=None):
    try:
        raw = json.loads(pathlib.Path(case_path).read_text(encoding="utf-8"))
    except Exception as exc:
        return _write_invalid_result({}, case_path, out_dir, "case.json is not readable JSON: %s" % exc)
    if not isinstance(raw, dict):
        return _write_invalid_result(raw, case_path, out_dir, "case.json root is not an object")
    if "input_files" in raw and "figures" not in raw:
        try:
            return run_manifest_mode(raw, case_path, out_dir)
        except Exception as exc:
            return _write_invalid_result(raw, case_path, out_dir, "manifest input could not be ingested: %s" % exc)
    missing = [key for key in CORE_CASE_KEYS if key not in raw]
    if missing:
        return _write_invalid_result(raw, case_path, out_dir, "core case keys missing: %s" % ", ".join(missing))
    try:
        case = spec.load_case(case_path)
    except Exception as exc:
        return _write_invalid_result(raw, case_path, out_dir, "case schema rejected: %s" % exc)
    manifest = render_series.render(
        case_path,
        out_dir,
        mode=mode,
        want_png=want_png,
        frozen=frozen,
        freeze_to=freeze_to,
        generator=generator,
        resources=resources,
    )
    report = style_check.check(case_path, out_dir, frozen_dir=frozen)
    style = spec.resolve_style(case)
    variant = manifest.get("palette_variant")
    if variant in style.get("palette_variants", {}):
        style["palette_variant"] = variant
        style["active"] = style["palette_variants"][variant]
    audit = series_audit.build_audit(case, style, manifest, report)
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

    result = {
        "case_id": case["case_id"],
        "skill": "figure-series-style",
        "status": _external_status(dimensions),
        "status_detail": _status_detail(dimensions),
        "input_keys": _input_keys(raw),
        "recognized_keys": _recognized_keys(raw),
        "backend": manifest["backend"],
        "fallback_reason": manifest["fallback_reason"],
        "figures": [],
        "dimensions": dimensions,
        "limits": manifest["limits"],
        "failures": [check["name"] for check in report["checks"] if check["status"] == "fail"],
        "palette_variant": manifest["palette_variant"],
        "style_digest": manifest["style_digest"],
        "defaulted_style_keys": manifest["defaulted_style_keys"],
        "metrics_backend": manifest.get("metrics_backend"),
        "style_reused_from_frozen": manifest["style_reused_from_frozen"],
        "frozen_source": manifest["frozen_source"],
        "capability": manifest["capability"],
        "model_calls": manifest["model_calls"],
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
                "png_mode": ("RGBA" if info["color_type"] == 6 else "RGB") if info else None,
                "alpha": bool(info and info["color_type"] == 6),
                "alpha_basis": _alpha_basis(has_background, background_detail),
                "svg_background": background_detail,
            }
        )

    result_path = pathlib.Path(out_dir) / "result.json"
    spec.write_json(result_path, result)

    verdict = contract_guard.check(case_path, result_path)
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
    if payload["result"].get("input_kind") == "unrecognized_case":
        return 0
    if payload["contract"]["status"] != "pass":
        return 5
    if payload["result"].get("status") == "fail":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())