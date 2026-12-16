#!/usr/bin/env python3
"""Tests for the global style layer (no shared objects required) and its negatives.

Baseline: two figures with disjoint object sets must still be checked, by the
global layer. Negatives: 12 -> 12.5 pt drift on the second figure, a font-family
alias, and a non-adjacent fill change (fig 1 and fig 3 drift, fig 2 untouched).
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

DEFAULT_REPORT = pathlib.Path(tempfile.gettempdir()) / "figure-series-style_selftest" / "global_style_report.json"

SVG_NS = "http://www.w3.org/2000/svg"


def render(case, out):
    subprocess.run(
        [sys.executable, str(PACKAGE_ROOT / "run_case.py"), "--case", str(case), "--out", str(out)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads((pathlib.Path(out) / "manifest.json").read_text(encoding="utf-8"))


def check(case, out):
    report = pathlib.Path(out) / "diff_report.json"
    subprocess.run(
        [
            sys.executable,
            str(PACKAGE_ROOT / "style_check.py"),
            "--case",
            str(case),
            "--out",
            str(out),
            "--report",
            str(report),
        ],
        capture_output=True,
        text=True,
    )
    return json.loads(report.read_text(encoding="utf-8"))


def repoint(manifest_path):
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in payload["figures"]:
        for key in ("svg", "png"):
            if entry.get(key):
                entry[key] = str(manifest_path.parent / "figures" / pathlib.Path(entry[key]).name)
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def mutate_font_size(svg_path, value):
    tree = ET.parse(str(svg_path))
    touched = 0
    for element in tree.getroot().iter():
        if "label" in (element.get("class") or "").split() and element.get("font-size") is not None:
            element.set("font-size", str(value))
            touched += 1
    tree.write(str(svg_path), encoding="utf-8")
    return "font-size=%s on %d labels" % (value, touched)


def mutate_font_family(svg_path, value):
    tree = ET.parse(str(svg_path))
    touched = 0
    for element in tree.getroot().iter():
        if "label" in (element.get("class") or "").split() and element.get("font-family") is not None:
            element.set("font-family", value)
            touched += 1
    tree.write(str(svg_path), encoding="utf-8")
    return "font-family=%r on %d labels" % (value, touched)


def mutate_fill(svg_path, object_id, value):
    tree = ET.parse(str(svg_path))
    touched = 0
    for element in tree.getroot().iter():
        if "node" in (element.get("class") or "").split() and element.get("data-object-id") == object_id:
            element.set("fill", value)
            touched += 1
    tree.write(str(svg_path), encoding="utf-8")
    return "fill=%s on %d nodes of %s" % (value, touched, object_id)


def run_case_mutations(tmp, name, case, figure_mutations, expected_prefix, base_name="base"):
    out = tmp / name
    shutil.copytree(tmp / base_name, out)
    manifest = out / "manifest.json"
    repoint(manifest)
    descriptions = []
    for figure_id, mutator in figure_mutations:
        svg = out / "figures" / ("%s.svg" % figure_id)
        descriptions.append(mutator(svg))
    report = check(case, out)
    caught = [item for item in report["summary"]["failed_names"] if item.startswith(expected_prefix)]
    return {
        "id": name,
        "mutations": descriptions,
        "failed": report["summary"]["failed_names"],
        "expected_prefix": expected_prefix,
        "caught": caught,
        "verdict": "pass" if report["status"] == "fail" and caught else "fail",
    }


def run_style_variant_probe(tmp):
    """A case spelling change is not a style drift.

    `Arial` and `arial` are the same CSS font family.  The case still uses the
    shipped style variant (single font string, custom palette, 10.5 pt node
    size); only the rendered family's letter case changes.  The check must pass,
    while a different family alias still fails in `font_family_alias` below.
    """
    case = PACKAGE_ROOT / "examples" / "example_series_variant.json"
    out = tmp / "style_variant"
    render(case, out)
    touched = []
    for svg in sorted((out / "figures").glob("*.svg")):
        touched.append(mutate_font_family(svg, "arial"))
    report = check(case, out)
    return {
        "id": "font_family_case_insensitive",
        "case": str(case),
        "mutations": touched,
        "status": report["status"],
        "failed": report["summary"]["failed_names"],
        "expected": "pass",
        "verdict": "pass" if report["status"] == "pass" else "fail",
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    disjoint = PACKAGE_ROOT / "selftest" / "cases" / "mock_disjoint_2fig.json"
    four = PACKAGE_ROOT / "selftest" / "cases" / "mock_4fig.json"
    results = []

    with tempfile.TemporaryDirectory() as raw:
        tmp = pathlib.Path(raw)
        base = tmp / "base"
        manifest = render(disjoint, base)
        baseline = check(disjoint, base)
        results.append(
            {
                "id": "baseline_disjoint",
                "status": baseline["status"],
                "failed": baseline["summary"]["failed_names"],
                "global_checks": [item["name"] for item in baseline["checks"] if item["name"].startswith("global/")],
                "shared_objects": [
                    item["actual"] for item in baseline["checks"] if item["name"] == "series/shared_objects"
                ],
            }
        )

        fig2 = [entry["figure_id"] for entry in manifest["figures"]][1]
        results.append(
            run_case_mutations(
                tmp,
                "font_size_12_to_12_5",
                disjoint,
                [(fig2, lambda path: mutate_font_size(path, 16.67))],
                "global/font_size_set",
            )
        )
        results.append(
            run_case_mutations(
                tmp,
                "font_family_alias",
                disjoint,
                [(fig2, lambda path: mutate_font_family(path, "Microsoft YaHei UI"))],
                "global/font_family_set",
            )
        )

        base4 = tmp / "base_four"
        render(four, base4)
        figures = [entry["figure_id"] for entry in json.loads((base4 / "manifest.json").read_text(encoding="utf-8"))["figures"]]
        results.append(
            run_case_mutations(
                tmp,
                "non_adjacent_fill",
                four,
                [
                    (figures[0], lambda path: mutate_fill(path, "process", "#FAFCFE")),
                    (figures[2], lambda path: mutate_fill(path, "process", "#FAFCFE")),
                ],
                "series/object:process/fill",
                base_name="base_four",
            )
        )
        results.append(run_style_variant_probe(tmp))

    ok = results[0]["status"] == "pass" and all(item.get("verdict", "pass") == "pass" for item in results[1:])
    payload = {
        "case_disjoint": str(disjoint),
        "case_four": str(four),
        "results": results,
        "summary": {"tests": len(results) - 1, "status": "pass" if ok else "fail"},
    }
    path = pathlib.Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in results:
        print("%-22s %-6s %s" % (item["id"], item.get("status", item.get("verdict")), item.get("failed", "")))
    print(json.dumps({"summary": payload["summary"], "report": str(path)}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

