#!/usr/bin/env python3
"""Mutation tests for the cross-figure and id-alignment checks.

Each case renders one series, then edits a single attribute in one shipped SVG and
re-runs `style_check.py`. The edit must be caught: a check that cannot fail on a
deliberate defect is not evidence. Baseline (unmutated) must pass.

Usage:
    python selftest/run_mutation_tests.py [--report <path outside package>]
"""

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE_ROOT))

DEFAULT_REPORT = pathlib.Path(tempfile.gettempdir()) / "figure-series-style_selftest" / "mutation_report.json"

SVG_NS = "http://www.w3.org/2000/svg"


def _render(case_path, out_dir):
    command = [sys.executable, str(PACKAGE_ROOT / "run_case.py"), "--case", str(case_path), "--out", str(out_dir)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit("render failed: %s\n%s" % (case_path, result.stderr))


def _check(case_path, out_dir):
    report_path = pathlib.Path(out_dir) / "diff_report.json"
    command = [
        sys.executable,
        str(PACKAGE_ROOT / "style_check.py"),
        "--case",
        str(case_path),
        "--out",
        str(out_dir),
        "--report",
        str(report_path),
    ]
    subprocess.run(command, capture_output=True, text=True)
    return json.loads(report_path.read_text(encoding="utf-8"))


def _load(svg_path):
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xml", "http://www.w3.org/XML/1998/namespace")
    return ET.parse(str(svg_path))


def _save(tree, svg_path):
    tree.write(str(svg_path), encoding="utf-8", xml_declaration=False)


def _classes(element):
    return (element.get("class") or "").split()


def mutate_stroke_width(svg_path, value):
    tree = _load(svg_path)
    touched = 0
    for element in tree.getroot().iter():
        if "node" in _classes(element) and element.get("stroke-width") is not None:
            element.set("stroke-width", str(value))
            touched += 1
    _save(tree, svg_path)
    return "set stroke-width=%s on %d node rect(s)" % (value, touched)


def mutate_fill(svg_path, node_id, value):
    tree = _load(svg_path)
    touched = 0
    for element in tree.getroot().iter():
        if "node" in _classes(element) and (node_id is None or element.get("data-node-id") == node_id):
            if touched == 0:
                node_id = element.get("data-node-id")
            element.set("fill", value)
            touched += 1
    _save(tree, svg_path)
    return "set fill=%s on node %s (%d rect)" % (value, node_id, touched)


def mutate_font_size(svg_path, value):
    tree = _load(svg_path)
    touched = 0
    for element in tree.getroot().iter():
        if "label" in _classes(element) and element.get("font-size") is not None:
            element.set("font-size", str(value))
            touched += 1
    _save(tree, svg_path)
    return "set font-size=%s on %d label(s)" % (value, touched)


def swap_object_ids(svg_path, node_a, node_b):
    """Move node A's material to node B's slot: identities travel, symbols stay."""
    tree = _load(svg_path)
    ids = []
    seen = {}
    for element in tree.getroot().iter():
        if "node" in _classes(element) and element.get("data-node-id"):
            object_id = element.get("data-object-id")
            if object_id not in seen:
                seen[object_id] = element.get("data-node-id")
                ids.append(element.get("data-node-id"))
    node_a = node_a or (ids[0] if len(ids) > 0 else None)
    node_b = node_b or (ids[1] if len(ids) > 1 else None)
    if not node_a or not node_b:
        return "swap skipped: fewer than two nodes"
    identities = {}
    for element in tree.getroot().iter():
        node_id = element.get("data-node-id")
        if node_id in (node_a, node_b) and element.get("data-object-id") is not None:
            identities[node_id] = element.get("data-object-id")
    mapping = {node_a: node_b, node_b: node_a}
    for element in tree.getroot().iter():
        node_id = element.get("data-node-id")
        if node_id in mapping and element.get("data-object-id") is not None:
            element.set("data-object-id", identities[mapping[node_id]])
    _save(tree, svg_path)
    return "swapped data-object-id of %s and %s, symbols untouched" % (node_a, node_b)


def run(case_path, report_path):
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        base_out = tmp / "baseline"
        _render(case_path, base_out)
        baseline = _check(case_path, base_out)
        manifest = json.loads((base_out / "manifest.json").read_text(encoding="utf-8"))
        figure_ids = [entry["figure_id"] for entry in manifest["figures"]]
        results.append(
            {
                "id": "baseline",
                "mutation": "none",
                "status": baseline["status"],
                "failed": baseline["summary"]["failed_names"],
                "expected": "pass",
            }
        )

        mutations = [
            ("M1_stroke_drift", figure_ids[1], lambda p: mutate_stroke_width(p, 1.6), "series/object:"),
            ("M2_near_colour_fill", figure_ids[2], lambda p: mutate_fill(p, None, "#EAF1F7"), "series/object:"),
            ("M3_object_swap", figure_ids[0], lambda p: swap_object_ids(p, None, None), "ids/"),
            ("M4_font_size_drift", figure_ids[1], lambda p: mutate_font_size(p, 14.4), "series/object:"),
        ]

        for name, figure, mutate, expected_prefix in mutations:
            out_dir = tmp / name
            shutil.copytree(base_out, out_dir)
            # manifests carry absolute paths; repoint them at the copy, otherwise the
            # checker would silently re-read the untouched baseline figures.
            manifest_path = out_dir / "manifest.json"
            copied = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in copied["figures"]:
                for key in ("svg", "png"):
                    if entry.get(key):
                        entry[key] = str(out_dir / "figures" / pathlib.Path(entry[key]).name)
            manifest_path.write_text(json.dumps(copied, ensure_ascii=False, indent=2), encoding="utf-8")
            svg_path = out_dir / "figures" / ("%s.svg" % figure)
            description = mutate(svg_path) if svg_path.exists() else "figure missing: %s" % svg_path
            report = _check(case_path, out_dir)
            caught = [item for item in report["summary"]["failed_names"] if item.startswith(expected_prefix)]
            results.append(
                {
                    "id": name,
                    "figure": figure,
                    "mutation": description,
                    "status": report["status"],
                    "failed": report["summary"]["failed_names"],
                    "expected_prefix": expected_prefix,
                    "caught": caught,
                    "verdict": "pass" if report["status"] == "fail" and caught else "fail",
                }
            )

    ok = results[0]["status"] == "pass" and all(item.get("verdict", "pass") == "pass" for item in results)
    report = {
        "case": str(case_path),
        "results": results,
        "summary": {"mutations": len(results) - 1, "status": "pass" if ok else "fail"},
    }
    report_path = pathlib.Path(report_path) if report_path else DEFAULT_REPORT
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, report_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mutation tests for cross-figure and alignment checks")
    parser.add_argument("--case", default=str(PACKAGE_ROOT / "selftest" / "cases" / "mock_4fig.json"))
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)

    report, path = run(args.case, args.report)
    for item in report["results"]:
        print("%-22s %-6s %s" % (item["id"], item["status"], item.get("mutation", "")))
    print(json.dumps({"summary": report["summary"], "report": str(path)}, ensure_ascii=False, indent=2))
    return 0 if report["summary"]["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())