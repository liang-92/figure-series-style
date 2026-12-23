#!/usr/bin/env python3
"""Self test: three mock cases x three runs, plus the negative fixtures.

Each run executes the real pipeline (freeze -> render -> style_check ->
result.json -> contract_guard) in a temporary directory outside the package.
The JSON report is written outside the package too, so running the test never
rewrites a file that ships in the submission.

Usage:
    python selftest/run_selftest.py [--runs 3] [--report <path outside package>]

The default report path is under the system temporary directory:
    <temp>/figure-series-style_selftest/test_report.json

Exit codes:
    0  all runs passed and every negative fixture failed for the expected reason
    1  at least one run or fixture behaved unexpectedly
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from datetime import datetime, timezone

SELFTEST_DIR = pathlib.Path(__file__).resolve().parent
PACKAGE_ROOT = SELFTEST_DIR.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT))

REPORT_ROOT = pathlib.Path(tempfile.gettempdir()) / "figure-series-style_selftest"
DEFAULT_REPORT = REPORT_ROOT / "test_report.json"

import render_series  # noqa: E402
import run_case  # noqa: E402
import style_check  # noqa: E402
from lib import spec, textmetrics  # noqa: E402

POSITIVE_CASES = ("mock_2fig.json", "mock_4fig.json", "mock_long_label.json")
NEGATIVE_CASES = (
    ("negative_missing_asset.json", "asset"),
    ("negative_duplicate_node.json", "duplicate node_id"),
)


def run_positive(case_path, workdir, runs):
    case = spec.load_case(case_path)
    results = []
    hashes = []
    for index in range(runs):
        out_dir = workdir / ("run_%d" % (index + 1))
        payload = run_case.run(case_path, out_dir)
        svg_hashes = {
            entry["figure_id"]: entry["svg_sha256"] for entry in payload["result"]["figures"]
        }
        hashes.append(svg_hashes)
        results.append(
            {
                "run": index + 1,
                "contract": payload["contract"]["status"],
                "result_status": payload["result"].get("status"),
                "dimensions": {name: value["status"] for name, value in payload["result"]["dimensions"].items()},
                "failed_checks": payload["result"]["failures"],
                "limits": payload["result"]["limits"],
                "svg_hashes": svg_hashes,
                "series_audit": payload["result"].get("series_audit", {}),
            }
        )
        shutil.rmtree(out_dir, ignore_errors=True)

    deterministic = all(entry == hashes[0] for entry in hashes)
    passed = all(
        entry["contract"] == "pass"
        and entry.get("result_status") == "ok"
        and not entry["failed_checks"]
        and all(status != "fail" for status in entry["dimensions"].values())
        for entry in results
    )
    return {
        "case_id": case["case_id"],
        "figures": len(case["figures"]),
        "runs": results,
        "deterministic": deterministic,
        "status": "pass" if passed and deterministic else "fail",
    }


def run_negative(case_path, expected_fragment, work_root):
    workdir = work_root / "_neg"
    try:
        render_series.render(str(case_path), str(workdir))
    except spec.SpecError as exc:
        matched = expected_fragment in str(exc)
        return {
            "case": case_path.name,
            "expected": expected_fragment,
            "raised": str(exc),
            "status": "pass" if matched else "fail",
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return {
        "case": case_path.name,
        "expected": expected_fragment,
        "raised": "no error",
        "status": "fail",
    }


def _base_failure_case(case_id, columns_a, columns_b, units_a=None, units_b=None):
    def figure(figure_id, columns, units):
        return {
            "figure_id": figure_id,
            "data_source": {
                "schema_id": "failure-shared",
                "table": "data/shared.csv",
                "columns": columns,
                "units": units or {},
                "sample_size": 30,
            },
            "panels": [
                {
                    "panel_id": "a",
                    "nodes": [
                        {
                            "node_id": figure_id + "_n1",
                            "object_id": "cell",
                            "label": "Cell",
                            "data": {"column": columns[0]},
                        }
                    ],
                    "arrows": [],
                }
            ],
        }

    return {
        "case_id": case_id,
        "figures": [figure("fig_1", columns_a, units_a), figure("fig_2", columns_b, units_b)],
        "assets": [
            {
                "asset_id": "A_CELL",
                "object_id": "cell",
                "kind": "cell",
                "symbol": "cell",
                "count": 2,
            }
        ],
        "output_contract": {
            "required_fields": {
                "case_id": "string",
                "figures": "list",
                "dimensions": "object",
                "limits": "list",
            }
        },
    }


def run_failure_case(name, payload, expected_fragment, files=None, work_root=None, expected_figures=2):
    """An anomaly must be recorded, status stays ok, and every usable figure lands."""
    work_root = pathlib.Path(work_root or tempfile.gettempdir())
    root = work_root / ("_failure_" + name)
    out_dir = root / "out"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    case_path = root / "case.json"
    case_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for filename, text in (files or {}).items():
        (root / filename).write_text(text, encoding="utf-8")
    command = [
        sys.executable,
        "-B",
        "run_case.py",
        "--case",
        str(case_path),
        "--out",
        str(out_dir),
    ]
    completed = subprocess.run(
        command,
        cwd=str(PACKAGE_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    result = {}
    result_path = out_dir / "result.json"
    if result_path.is_file():
        result = json.loads(result_path.read_text(encoding="utf-8"))
    anomalies = result.get("anomalies") or []
    anomaly_text = json.dumps(anomalies, ensure_ascii=False)
    figure_count = len(result.get("figures") or [])
    contract_status = (result.get("contract") or {}).get("status")
    observed = " ".join(
        [
            str(result.get("status_detail", "")),
            anomaly_text,
            " ".join(str(item) for item in result.get("failures") or []),
            completed.stdout,
            completed.stderr,
        ]
    )
    matched = (
        expected_fragment in anomaly_text
        and result.get("status") == "ok"
        and figure_count == expected_figures
        and completed.returncode == 0
        and (name == "missing_figure" or contract_status == "pass")
    )
    output_files = sorted(path.relative_to(out_dir).as_posix() for path in out_dir.rglob("*") if path.is_file())
    record = {
        "case": name,
        "command": " ".join(command),
        "exit_code": completed.returncode,
        "expected": expected_fragment,
        "observed": observed.strip()[-1200:],
        "result_status": result.get("status"),
        "figure_count": figure_count,
        "anomaly_count": len(anomalies),
        "anomaly_codes": [item.get("code") for item in anomalies],
        "output_files": output_files,
        "result_failures": result.get("failures"),
        "result_path": str(result_path) if result_path.is_file() else None,
        "status": "pass" if matched else "fail",
    }
    shutil.rmtree(root, ignore_errors=True)
    return record


def run_failure_cases(work_root):
    missing = {
        "case_id": "failure-missing-figure",
        "input_files": [
            {"path": "series_a.svg"},
            {"path": "series_b.svg"},
            {"path": "series_c.svg"},
        ],
        "output_contract": {
            "required_fields": {
                "case_id": "string",
                "figures": "list",
                "dimensions": "object",
                "limits": "list",
            }
        },
    }
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100" fill="#fff"/></svg>'
    columns = _base_failure_case(
        "failure-columns",
        ["treatment", "response"],
        ["treatment", "value"],
        {"response": "a.u."},
        {"value": "a.u."},
    )
    units = _base_failure_case(
        "failure-units",
        ["treatment", "response"],
        ["treatment", "response"],
        {"response": "mg/L"},
        {"response": "µg/mL"},
    )
    return [
        run_failure_case(
            "missing_figure",
            missing,
            "missing",
            {"series_a.svg": svg, "series_b.svg": svg},
            work_root,
        ),
        run_failure_case("data_column_mismatch", columns, "data_column_mismatch", work_root=work_root),
        run_failure_case("data_unit_mismatch", units, "data_unit_mismatch", work_root=work_root),
    ]


def run_asset_variation_probe(work_root):
    """Extra and missing asset declarations must land on the intended side.

    Extra-but-unused assets are metadata, not a structural error: the case must
    still render and pass. A drawn object without an asset declaration must stop
    with a specific SpecError instead of silently inventing a symbol.
    """
    base = json.loads((SELFTEST_DIR / "cases" / "mock_2fig.json").read_text(encoding="utf-8"))
    extra = json.loads(json.dumps(base))
    extra["case_id"] = "asset-extra"
    extra["assets"].append(
        {"asset_id": "A_UNUSED", "object_id": "unused_marker", "symbol": "data", "count": 1, "role": "unused metadata"}
    )
    extra_path = work_root / "asset_extra.json"
    extra_out = work_root / "asset_extra_out"
    spec.write_json(extra_path, extra)
    extra_payload = run_case.run(str(extra_path), extra_out)
    extra_status = extra_payload["result"].get("status")
    extra_ok = extra_status == "ok" and extra_payload["contract"]["status"] == "pass"
    shutil.rmtree(extra_out, ignore_errors=True)

    missing = json.loads(json.dumps(base))
    missing["case_id"] = "asset-missing"
    missing["assets"] = [asset for asset in missing["assets"] if asset.get("object_id") != "device"]
    missing_path = work_root / "asset_missing.json"
    missing_out = work_root / "asset_missing_out"
    spec.write_json(missing_path, missing)
    missing_error = None
    try:
        missing_payload = run_case.run(str(missing_path), missing_out)
        missing_status = missing_payload["result"].get("status")
        detail = " ".join(
            [str(missing_payload["result"].get("status_detail", ""))]
            + [str(item) for item in missing_payload["result"].get("failures") or []]
        )
    except spec.SpecError as exc:
        missing_status = "fail"
        missing_error = str(exc)
        detail = missing_error
        missing_payload = None
    missing_ok = (
        missing_status in ("fail", "failed")
        and "device" in detail
        and "not declared" in detail
    )
    shutil.rmtree(missing_out, ignore_errors=True)
    return {
        "extra_asset": {"status": extra_status, "contract": extra_payload["contract"]["status"], "pass": extra_ok},
        "missing_asset": {"status": missing_status, "detail": detail[-500:], "pass": missing_ok},
        "status": "pass" if extra_ok and missing_ok else "fail",
    }


def run_example_suite(work_root):
    """Run the shipped examples: 2-figure, 3-figure and style-variant cases.

    The examples are user-facing runnable cases, not screenshots.  The 3-figure
    case changes the series count; the variant case carries a single font-family
    string, a custom palette and a non-default font size.
    """
    records = []
    paths = (
        PACKAGE_ROOT / "examples" / "example_series_case.json",
        PACKAGE_ROOT / "examples" / "example_series_3fig.json",
        PACKAGE_ROOT / "examples" / "example_series_variant.json",
    )
    for case_path in paths:
        out_dir = work_root / ("example_" + case_path.stem)
        try:
            payload = run_case.run(str(case_path), out_dir)
            result = payload["result"]
            record = {
                "case_id": result["case_id"],
                "figures": len(result.get("figures") or []),
                "result_status": result.get("status"),
                "contract": payload["contract"]["status"],
                "dimensions": {name: value["status"] for name, value in result["dimensions"].items()},
                "failures": result.get("failures") or [],
                "status": "pass"
                if payload["contract"]["status"] == "pass"
                and result.get("status") == "ok"
                and not (result.get("failures") or [])
                and all(value["status"] != "fail" for value in result["dimensions"].values())
                else "fail",
            }
        except (spec.SpecError, OSError, ValueError, KeyError) as exc:
            record = {
                "case_id": case_path.stem,
                "figures": 0,
                "contract": "error",
                "dimensions": {},
                "failures": [str(exc)],
                "status": "fail",
            }
        shutil.rmtree(out_dir, ignore_errors=True)
        records.append(record)
    return {
        "cases": records,
        "status": "pass" if all(entry["status"] == "pass" for entry in records) else "fail",
    }


def _sha256_file(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _with_ids(obj, **updates):
    clone = json.loads(json.dumps(obj, ensure_ascii=False))
    clone.update(updates)
    return clone


def _declared_counts(assets, figures):
    occurrences = {}
    for figure in figures:
        for panel in figure.get("panels") or []:
            for node in panel.get("nodes") or []:
                occurrences[node["object_id"]] = occurrences.get(node["object_id"], 0) + 1
    output = []
    for asset in assets:
        item = json.loads(json.dumps(asset, ensure_ascii=False))
        if item.get("object_id") in occurrences:
            item["count"] = occurrences[item.get("object_id")]
        output.append(item)
    return output


def _build_add_full_case():
    base = json.loads((SELFTEST_DIR / "cases" / "series_base_3fig.json").read_text(encoding="utf-8"))
    extra = json.loads((SELFTEST_DIR / "cases" / "series_add_4th.json").read_text(encoding="utf-8"))
    figures = list(base["figures"]) + list(extra["figures"])
    assets = list(base["assets"])
    used = {asset.get("object_id") for asset in assets}
    for asset in extra["assets"]:
        if asset.get("object_id") not in used:
            assets.append(asset)
            used.add(asset.get("object_id"))
    return {
        "case_id": "series-add-full",
        "task": "series_unify",
        "canvas": base["canvas"],
        "figures": figures,
        "assets": _declared_counts(assets, figures),
        "style_ref": base.get("style_ref") or {},
        "output_contract": base.get("output_contract"),
    }


def _build_replace_case():
    base = json.loads((SELFTEST_DIR / "cases" / "series_base_3fig.json").read_text(encoding="utf-8"))
    clone = json.loads(json.dumps(base, ensure_ascii=False))
    clone["case_id"] = "series-replace-fig-c"
    replacement = {
        "c1": "T cell",
        "c2": "Nest",
        "c3": "Nest",
        "c4": "Death",
    }
    replaced_labels = {}
    for figure in clone["figures"]:
        if figure["figure_id"] == "fig_c":
            for panel in figure["panels"]:
                for node in panel.get("nodes") or []:
                    if node.get("node_id") in replacement:
                        replaced_labels[node["node_id"]] = {
                            "from": node.get("label"),
                            "to": replacement[node["node_id"]],
                        }
                        node["label"] = replacement[node["node_id"]]
    return clone, replaced_labels


def _run_cli_case(case_path, out_dir, extra_args=None):
    command = [
        sys.executable,
        "-B",
        str(PACKAGE_ROOT / "run_case.py"),
        "--case",
        str(case_path),
        "--out",
        str(out_dir),
    ] + list(extra_args or [])
    completed = subprocess.run(
        command,
        cwd=str(PACKAGE_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    result_path = pathlib.Path(out_dir) / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    return {
        "command": " ".join('"%s"' % part if " " in part else part for part in command),
        "exit_code": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
        "result": result,
        "result_path": str(result_path),
    }


def _required_output_check(out_dir):
    out = pathlib.Path(out_dir)
    required = [
        "invariants.json",
        "invariant.json",
        "asset_map.json",
        "style.json",
        "manifest.json",
        "diff_report.json",
        "result.json",
        "style_params.json",
        "consistency_report.json",
        "data_mapping.json",
    ]
    present = {name: (out / name).is_file() for name in required}
    files = sorted(path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file())
    return {
        "all_present": all(present.values()),
        "present": present,
        "output_count": len(files),
        "files": files,
    }


def run_series_reuse_probe(work_root):
    root = pathlib.Path(work_root) / "series_reuse"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    base_path = SELFTEST_DIR / "cases" / "series_base_3fig.json"
    add_case = _build_add_full_case()
    add_path = root / "series_add_full.json"
    add_path.write_text(json.dumps(add_case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    replace_case, replaced_labels = _build_replace_case()
    replace_path = root / "series_replace_fig_c.json"
    replace_path.write_text(json.dumps(replace_case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    add_snapshot = root / "add_frozen"
    replace_snapshot = root / "replace_frozen"
    add_base_out = root / "add_base_out"
    add_out = root / "add_out"
    replace_base_out = root / "replace_base_out"
    replace_out = root / "replace_out"

    add_base_run = _run_cli_case(base_path, add_base_out, ["--freeze", str(add_snapshot)])
    add_run = _run_cli_case(add_path, add_out, ["--frozen", str(add_snapshot)])
    replace_base_run = _run_cli_case(base_path, replace_base_out, ["--freeze", str(replace_snapshot)])
    replace_run = _run_cli_case(replace_path, replace_out, ["--frozen", str(replace_snapshot)])

    add_base_result = add_base_run["result"]
    add_result = add_run["result"]
    replace_base_result = replace_base_run["result"]
    replace_result = replace_run["result"]
    add_files = _required_output_check(add_out)
    replace_files = _required_output_check(replace_out)

    base_hashes = {item["figure_id"]: item["svg_sha256"] for item in add_base_result.get("figures") or []}
    add_hashes = {item["figure_id"]: item["svg_sha256"] for item in add_result.get("figures") or []}
    add_asset_map = json.loads((add_out / "asset_map.json").read_text(encoding="utf-8"))
    add_frozen_asset_map = json.loads((add_snapshot / "asset_map.json").read_text(encoding="utf-8"))
    frozen_entries = {entry["object_id"]: entry for entry in add_frozen_asset_map["entries"]}
    add_entries = {entry["object_id"]: entry for entry in add_asset_map["entries"]}
    reuse_ok_add = all(
        add_entries[object_id].get("origin") == "frozen"
        and add_entries[object_id].get("asset_id") == frozen_entries[object_id].get("asset_id")
        and add_entries[object_id].get("symbol") == frozen_entries[object_id].get("symbol")
        and add_entries[object_id].get("scientific_role") == frozen_entries[object_id].get("scientific_role")
        for object_id in frozen_entries
    )
    new_ok_add = (
        add_entries.get("reagent", {}).get("origin") == "new"
        and add_entries.get("reagent", {}).get("asset_id") == "A_REAGENT"
    )
    add_existing_svg_unchanged = all(add_hashes.get(fid) == base_hashes.get(fid) for fid in base_hashes)
    add_manifest = json.loads((add_out / "manifest.json").read_text(encoding="utf-8"))
    add_invariants = json.loads((add_out / "invariant.json").read_text(encoding="utf-8"))
    add_layout_checks = add_manifest.get("frozen_layout_checks") or {}
    add_layout_ok = all(
        add_layout_checks.get(fid, {}).get("match") is True for fid in ("fig_a", "fig_b", "fig_c")
    ) and add_layout_checks.get("fig_e", {}).get("status") == "new_figure"
    add_ok = (
        add_run["exit_code"] == 0
        and add_base_run["exit_code"] == 0
        and add_result.get("status") == "ok"
        and (add_result.get("contract") or {}).get("status") == "pass"
        and len(add_result.get("figures") or []) == 4
        and add_result.get("style_reused_from_frozen") is True
        and add_files["all_present"]
        and reuse_ok_add
        and new_ok_add
        and add_existing_svg_unchanged
        and add_layout_ok
        and len(add_invariants.get("figures") or []) == 4
    )

    replace_hashes = {item["figure_id"]: item["svg_sha256"] for item in replace_result.get("figures") or []}
    replace_base_hashes = {
        item["figure_id"]: item["svg_sha256"] for item in replace_base_result.get("figures") or []
    }
    replace_asset_map = json.loads((replace_out / "asset_map.json").read_text(encoding="utf-8"))
    replace_frozen_asset_map = json.loads((replace_snapshot / "asset_map.json").read_text(encoding="utf-8"))
    replace_entries = {entry["object_id"]: entry for entry in replace_asset_map["entries"]}
    replace_frozen_entries = {entry["object_id"]: entry for entry in replace_frozen_asset_map["entries"]}
    reuse_ok_replace = all(
        replace_entries[object_id].get("origin") == "frozen"
        and replace_entries[object_id].get("asset_id") == replace_frozen_entries[object_id].get("asset_id")
        and replace_entries[object_id].get("symbol") == replace_frozen_entries[object_id].get("symbol")
        and replace_entries[object_id].get("scientific_role")
        == replace_frozen_entries[object_id].get("scientific_role")
        for object_id in replace_frozen_entries
    )
    replace_unchanged_others = all(
        replace_hashes.get(fid) == replace_base_hashes.get(fid) for fid in ("fig_a", "fig_b")
    )
    replace_changed_fig_c = replace_hashes.get("fig_c") != replace_base_hashes.get("fig_c")
    replace_manifest = json.loads((replace_out / "manifest.json").read_text(encoding="utf-8"))
    replace_invariants = json.loads((replace_out / "invariant.json").read_text(encoding="utf-8"))
    replace_base_invariants = json.loads((replace_base_out / "invariant.json").read_text(encoding="utf-8"))
    replace_layout_checks = replace_manifest.get("frozen_layout_checks") or {}
    replace_layout_ok = all(
        replace_layout_checks.get(fid, {}).get("match") is True
        for fid in ("fig_a", "fig_b", "fig_c")
    )
    replace_fig_c_inv = next(
        entry for entry in replace_invariants["figures"] if entry["figure_id"] == "fig_c"
    )
    base_fig_c_inv = next(
        entry for entry in replace_base_invariants["figures"] if entry["figure_id"] == "fig_c"
    )
    structure_same = (
        replace_fig_c_inv.get("panel_order") == base_fig_c_inv.get("panel_order")
        and replace_fig_c_inv.get("node_count") == base_fig_c_inv.get("node_count")
        and replace_fig_c_inv.get("arrow_count") == base_fig_c_inv.get("arrow_count")
        and replace_fig_c_inv.get("panel_node_counts") == base_fig_c_inv.get("panel_node_counts")
        and replace_fig_c_inv.get("relation_set") == base_fig_c_inv.get("relation_set")
        and replace_fig_c_inv.get("layout_signature") == base_fig_c_inv.get("layout_signature")
    )
    replace_ok = (
        replace_run["exit_code"] == 0
        and replace_base_run["exit_code"] == 0
        and replace_result.get("status") == "ok"
        and (replace_result.get("contract") or {}).get("status") == "pass"
        and len(replace_result.get("figures") or []) == 3
        and replace_result.get("style_reused_from_frozen") is True
        and replace_files["all_present"]
        and reuse_ok_replace
        and replace_unchanged_others
        and replace_changed_fig_c
        and replace_layout_ok
        and structure_same
    )
    return {
        "add": {
            "command": add_run["command"],
            "freeze_command": add_base_run["command"],
            "exit_code": add_run["exit_code"],
            "base_exit_code": add_base_run["exit_code"],
            "case_id": add_result.get("case_id"),
            "status": add_result.get("status"),
            "contract": (add_result.get("contract") or {}).get("status"),
            "figure_count": len(add_result.get("figures") or []),
            "style_reused_from_frozen": add_result.get("style_reused_from_frozen"),
            "existing_svg_hashes_unchanged": add_existing_svg_unchanged,
            "asset_map_reuse": reuse_ok_add,
            "new_asset_origin": new_ok_add,
            "frozen_layout_checks": add_layout_checks,
            "files": add_files,
            "pass": add_ok,
        },
        "replace": {
            "command": replace_run["command"],
            "freeze_command": replace_base_run["command"],
            "exit_code": replace_run["exit_code"],
            "base_exit_code": replace_base_run["exit_code"],
            "case_id": replace_result.get("case_id"),
            "status": replace_result.get("status"),
            "contract": (replace_result.get("contract") or {}).get("status"),
            "figure_count": len(replace_result.get("figures") or []),
            "style_reused_from_frozen": replace_result.get("style_reused_from_frozen"),
            "replaced_labels": replaced_labels,
            "replaced_figure_content_changed": replace_changed_fig_c,
            "other_figures_svg_unchanged": replace_unchanged_others,
            "asset_map_reuse": reuse_ok_replace,
            "frozen_layout_checks": replace_layout_checks,
            "structure_same_as_base": structure_same,
            "files": replace_files,
            "pass": replace_ok,
        },
        "status": "pass" if add_ok and replace_ok else "fail",
    }


def run_figure_count_probe(work_root):
    root = pathlib.Path(work_root) / "figure_count"
    root.mkdir(parents=True, exist_ok=True)
    base = json.loads((SELFTEST_DIR / "cases" / "series_base_3fig.json").read_text(encoding="utf-8"))
    figures = list(base["figures"])
    template = json.loads(json.dumps(base["figures"][0], ensure_ascii=False))
    for new_id in ("fig_d", "fig_e"):
        duplicate = json.loads(json.dumps(template, ensure_ascii=False))
        duplicate["figure_id"] = new_id
        figures.append(duplicate)
    payload = {
        "case_id": "five-figures",
        "task": "series_unify",
        "canvas": base["canvas"],
        "figures": figures,
        "assets": _declared_counts(base["assets"], figures),
        "style_ref": base.get("style_ref") or {},
        "output_contract": base.get("output_contract"),
    }
    case_path = root / "five_figures.json"
    case_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_dir = root / "out"
    record = _run_cli_case(case_path, out_dir)
    result = record["result"]
    files = _required_output_check(out_dir)
    figure_ids = [item["figure_id"] for item in result.get("figures") or []]
    svg_count = len(list((out_dir / "figures").glob("*.svg")))
    png_count = len(list((out_dir / "figures").glob("*.png")))
    ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and len(figure_ids) == 5
        and figure_ids == ["fig_a", "fig_b", "fig_c", "fig_d", "fig_e"]
        and svg_count == 5
        and png_count == 5
        and files["all_present"]
        and all(item.get("layout_signature") for item in result.get("figures") or [])
    )
    return {
        "command": record["command"],
        "exit_code": record["exit_code"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "figures": figure_ids,
        "svg_count": svg_count,
        "png_count": png_count,
        "output_files": files["output_count"],
        "status_result": "pass" if ok else "fail",
    }


def run_dynamic_id_probe(work_root):
    root = pathlib.Path(work_root) / "dynamic_ids"
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "case_id": "dynamic-ids",
        "canvas": {"width_px": 900, "height_px": 520, "orientation": "landscape"},
        "figures": [
            {
                "figure_id": "plate_07",
                "panels": [
                    {
                        "panel_id": "only",
                        "nodes": [
                            {"node_id": "n_custom", "object_id": "obj_lab_77", "label": "Sample A"},
                            {"node_id": "n_device", "object_id": "obj_dev_42", "label": "Scanner"},
                        ],
                        "arrows": [{"from": "n_custom", "to": "n_device", "relation": "scan"}],
                    }
                ],
            }
        ],
        "assets": [
            {"asset_id": "AST-77", "object_id": "obj_lab_77", "symbol": "cell", "count": 1, "role": "custom cell"},
            {"asset_id": "AST-42", "object_id": "obj_dev_42", "kind": "device", "count": 1, "role": "custom scanner"},
        ],
        "style_ref": {"font_family": "Arial"},
    }
    case_path = root / "case.json"
    case_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_dir = root / "out"
    record = _run_cli_case(case_path, out_dir)
    result = record["result"]
    asset_map = json.loads((out_dir / "asset_map.json").read_text(encoding="utf-8"))
    entries = {entry["object_id"]: entry for entry in asset_map["entries"]}
    svg_text = (out_dir / "figures" / "plate_07.svg").read_text(encoding="utf-8")
    ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and entries.get("obj_lab_77", {}).get("asset_id") == "AST-77"
        and entries.get("obj_dev_42", {}).get("asset_id") == "AST-42"
        and entries.get("obj_lab_77", {}).get("symbol") == "cell"
        and entries.get("obj_dev_42", {}).get("symbol") == "device"
        and 'data-object-id="obj_lab_77"' in svg_text
        and 'data-object-id="obj_dev_42"' in svg_text
        and 'data-node-id="n_custom"' in svg_text
        and 'data-node-id="n_device"' in svg_text
    )
    return {
        "command": record["command"],
        "exit_code": record["exit_code"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "asset_entries": [
            {"asset_id": item.get("asset_id"), "object_id": item.get("object_id"), "symbol": item.get("symbol")}
            for item in asset_map["entries"]
        ],
        "status_result": "pass" if ok else "fail",
    }


def run_style_provenance_probe(work_root):
    root = pathlib.Path(work_root) / "style_provenance"
    root.mkdir(parents=True, exist_ok=True)
    case = json.loads((SELFTEST_DIR / "cases" / "mock_2fig.json").read_text(encoding="utf-8"))
    case["case_id"] = "style-provenance"
    case["style_ref"] = {"font_family": "Arial", "font_scale_pt": {"node": 10.5}}
    case_path = root / "case.json"
    case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_dir = root / "out"
    record = _run_cli_case(case_path, out_dir)
    result = record["result"]
    style = json.loads((out_dir / "style.json").read_text(encoding="utf-8"))
    style_params = json.loads((out_dir / "style_params.json").read_text(encoding="utf-8"))
    entries = {entry["key"]: entry for entry in style.get("defaulted_entries") or []}
    rows = {row["parameter"]: row for row in style_params.get("table") or []}
    ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and len(style_params.get("table") or []) == 20
        and "font_scale_pt.title" in entries
        and "palette.primary" in entries
        and "stroke_width_px.panel" in entries
        and all(
            entry.get("value") is not None
            and entry.get("source") == "configs/style_default.json"
            and "configs/style_default.json" in str(entry.get("basis", ""))
            for entry in entries.values()
        )
        and rows["typography.node"]["source"] == "style_ref.font_scale_pt"
        and rows["typography.node"]["defaulted"] is False
        and rows["typography.title"]["source"] == "package_default"
        and rows["typography.title"]["defaulted"] is True
        and rows["typography.title"].get("default_value") is not None
        and "configs/style_default.json" in rows["typography.title"].get("basis", "")
        and rows["legend.position"]["source"] == "package_default"
        and rows["legend.position"]["defaulted"] is True
        and rows["palette.primary"]["source"] == "package_default"
        and rows["palette.primary"].get("default_value") is not None
        and len(result.get("defaulted_style_entries") or []) == len(entries)
    )
    return {
        "command": record["command"],
        "exit_code": record["exit_code"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "defaulted_entry_count": len(entries),
        "sample_entries": [
            entries.get("font_scale_pt.title"),
            entries.get("palette.primary"),
            entries.get("stroke_width_px.panel"),
        ],
        "sample_rows": [
            rows.get("typography.node"),
            rows.get("typography.title"),
            rows.get("legend.position"),
            rows.get("palette.primary"),
        ],
        "status_result": "pass" if ok else "fail",
    }


def run_font_fallback_probe(work_root):
    root = pathlib.Path(work_root) / "font_fallback"
    root.mkdir(parents=True, exist_ok=True)
    case = json.loads((SELFTEST_DIR / "cases" / "mock_2fig.json").read_text(encoding="utf-8"))
    case["case_id"] = "font-fallback"
    case["style_ref"] = {
        "palette_variant": "cvd",
        "font_family": "NoSuchFontFamily9000, AlsoMissingFont",
    }
    case_path = root / "case.json"
    case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_dir = root / "out"
    record = _run_cli_case(case_path, out_dir)
    result = record["result"]
    resolution = result.get("font_resolution") or {}
    first_svg = (result.get("figures") or [{}])[0].get("svg") or ""
    svg_text = (out_dir / first_svg).read_text(encoding="utf-8") if first_svg else ""
    resolved_family = resolution.get("resolved_family") or ""
    cli_ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and resolution.get("fallback_level") == "package_fallback"
        and str(resolution.get("resolved_path") or "") != ""
        and resolution.get("requested_stack") == ["NoSuchFontFamily9000", "AlsoMissingFont"]
        and str(result.get("metrics_backend") or "").startswith("freetype:")
        and resolved_family
        and resolved_family in svg_text
    )
    original_candidates = textmetrics.FONT_CANDIDATES
    original_fallback = textmetrics.FALLBACK_FONTS
    try:
        textmetrics.FONT_CANDIDATES = {}
        textmetrics.FALLBACK_FONTS = []
        info = textmetrics.configure(["NoFontAtAll"])
        table_resolution = info.get("resolution") or {}
    finally:
        textmetrics.FONT_CANDIDATES = original_candidates
        textmetrics.FALLBACK_FONTS = original_fallback
    table_ok = (
        info.get("backend") == "table:builtin"
        and table_resolution.get("fallback_level") == "table_builtin"
        and table_resolution.get("resolved_path") is None
    )
    return {
        "command": record["command"],
        "exit_code": record["exit_code"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "font_resolution": resolution,
        "metrics_backend": result.get("metrics_backend"),
        "table_fallback": {"backend": info.get("backend"), "resolution": table_resolution},
        "status_result": "pass" if cli_ok and table_ok else "fail",
    }


def _write_fixture_generator(work_root):
    script = pathlib.Path(work_root) / "fixture_generator.py"
    script.write_text(
        "import argparse\n"
        "import json\n"
        "import pathlib\n"
        "import shutil\n"
        "import struct\n"
        "import time\n"
        "import xml.etree.ElementTree as ET\n"
        "import zlib\n"
        "\n"
        "\n"
        "def remove_one_node(src, dst):\n"
        "    tree = ET.parse(str(src))\n"
        "    root = tree.getroot()\n"
        "    removed = False\n"
        "    for parent in root.iter():\n"
        "        for child in list(parent):\n"
        "            classes = (child.get('class') or '').split()\n"
        "            if 'node' in classes:\n"
        "                parent.remove(child)\n"
        "                removed = True\n"
        "                break\n"
        "        if removed:\n"
        "            break\n"
        "    tree.write(str(dst), encoding='utf-8', xml_declaration=True)\n"
        "\n"
        "\n"
        "def break_png_size(src, dst):\n"
        "    data = bytearray(pathlib.Path(src).read_bytes())\n"
        "    width, height = struct.unpack('>II', bytes(data[16:24]))\n"
        "    data[16:24] = struct.pack('>II', max(1, width // 2), max(1, height // 2))\n"
        "    data[29:33] = struct.pack('>I', zlib.crc32(bytes(data[12:29])) & 0xFFFFFFFF)\n"
        "    pathlib.Path(dst).write_bytes(bytes(data))\n"
        "\n"
        "\n"
        "def main():\n"
        "    parser = argparse.ArgumentParser()\n"
        "    parser.add_argument('mode')\n"
        "    parser.add_argument('expected_dir')\n"
        "    parser.add_argument('state_path')\n"
        "    parser.add_argument('bad_fid')\n"
        "    parser.add_argument('--prompt-file', default=None)\n"
        "    parser.add_argument('--out', required=True)\n"
        "    args = parser.parse_args()\n"
        "    out = pathlib.Path(args.out)\n"
        "    expected_dir = pathlib.Path(args.expected_dir)\n"
        "    state_path = pathlib.Path(args.state_path)\n"
        "    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}\n"
        "    fid = out.stem\n"
        "    count = int(state.get(fid, 0)) + 1\n"
        "    state[fid] = count\n"
        "    state_path.write_text(json.dumps(state), encoding='utf-8')\n"
        "    expected_svg = expected_dir / (fid + '.svg')\n"
        "    expected_png = expected_dir / (fid + '.png')\n"
        "    out.parent.mkdir(parents=True, exist_ok=True)\n"
        "    if args.mode == 'malformed':\n"
        "        out.write_bytes(\n"
        "            b\"<svg xmlns='http://www.w3.org/2000/svg'><g class='panel'><rect class='node' \"\n"
        "            + b'x' * 400\n"
        "        )\n"
        "        return\n"
        "    if args.mode == 'timeout':\n"
        "        time.sleep(6)\n"
        "        shutil.copyfile(expected_svg, out)\n"
        "        return\n"
        "    bad = (args.mode == 'always_bad' and fid == args.bad_fid) or (\n"
        "        args.mode == 'retry_good' and fid == args.bad_fid and count == 1\n"
        "    )\n"
        "    if bad:\n"
        "        remove_one_node(expected_svg, out)\n"
        "    else:\n"
        "        shutil.copyfile(expected_svg, out)\n"
        "    if args.mode == 'svg_only':\n"
        "        return\n"
        "    if expected_png.exists():\n"
        "        if args.mode == 'wrong_png':\n"
        "            break_png_size(expected_png, out.with_suffix('.png'))\n"
        "        else:\n"
        "            shutil.copyfile(expected_png, out.with_suffix('.png'))\n"
        "\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    main()\n",
        encoding="utf-8",
    )
    return script


def _posix_path(path):
    return str(path).replace("\\", "/")


def run_model_retry_probe(work_root):
    root = pathlib.Path(work_root) / "model_retry"
    root.mkdir(parents=True, exist_ok=True)
    base_case = SELFTEST_DIR / "cases" / "mock_2fig.json"
    expected_root = root / "expected"
    render_series.render(str(base_case), str(expected_root), mode="vector")
    expected_dir = expected_root / "figures"
    case = json.loads(base_case.read_text(encoding="utf-8"))
    bad_fid = case["figures"][0]["figure_id"]
    script = _write_fixture_generator(root)
    resources = root / "resources.yaml"
    resources.write_text("image_generator: python\n", encoding="utf-8")

    def run_mode(tag, mode):
        out_dir = root / ("%s_out" % tag)
        state = root / ("%s_state.json" % tag)
        generator = "python %s %s %s %s %s" % (
            _posix_path(script),
            mode,
            _posix_path(expected_dir),
            _posix_path(state),
            bad_fid,
        )
        payload = run_case.run(
            str(base_case),
            out_dir,
            mode="model",
            resources=str(resources),
            generator=generator,
        )
        return {
            "out_dir": out_dir,
            "payload": payload,
            "generator": generator,
            "result": payload["result"],
        }

    retry_good = run_mode("retry_good", "retry_good")
    always_bad = run_mode("always_bad", "always_bad")
    good_result = retry_good["result"]
    bad_result = always_bad["result"]
    good_files = _required_output_check(retry_good["out_dir"])
    bad_files = _required_output_check(always_bad["out_dir"])
    good_calls = good_result.get("model_calls") or []
    bad_calls = bad_result.get("model_calls") or []
    bad_svg_ok = all(
        (retry_good["out_dir"] / "figures" / ("%s.svg" % entry["figure_id"])).stat().st_size > 200
        for entry in good_result.get("figures") or []
    )
    good_ok = (
        good_result.get("status") == "ok"
        and (good_result.get("contract") or {}).get("status") == "pass"
        and good_result.get("backend") == "model"
        and (good_result.get("model_retry") or {}).get("status") == "passed_after_retry"
        and len(good_calls) == 3
        and [call.get("attempt") for call in good_calls] == [1, 1, 2]
        and good_calls[-1].get("retry_for") == bad_fid
        and good_files["all_present"]
        and len(good_result.get("figures") or []) == 2
        and bad_svg_ok
    )
    bad_prompt_locked = True
    for out in (retry_good["out_dir"], always_bad["out_dir"]):
        for prompt_file in sorted((out / "figures").glob("*.prompt.txt")):
            text = prompt_file.read_text(encoding="utf-8")
            if "schematic scientific illustration" not in text or "no photorealistic textures" not in text:
                bad_prompt_locked = False
    bad_ok = (
        bad_result.get("status") == "ok"
        and (bad_result.get("contract") or {}).get("status") == "pass"
        and bad_result.get("backend") == "vector_fallback"
        and "object_count_mismatch_after_retry" in str(bad_result.get("fallback_reason") or "")
        and "object_count_mismatch_after_retry" in (bad_result.get("limits") or [])
        and (bad_result.get("model_retry") or {}).get("status") == "failed_after_retry"
        and len(bad_calls) == 3
        and [call.get("attempt") for call in bad_calls] == [1, 1, 2]
        and bad_files["all_present"]
        and len(bad_result.get("figures") or []) == 2
        and all(entry.get("layout_signature") for entry in bad_result.get("figures") or [])
        and bad_result.get("degradation_path") == "svg_text_layer_composition"
    )
    return {
        "fixture_generator": _posix_path(script),
        "retry_good": {
            "generator": retry_good["generator"],
            "status": good_result.get("status"),
            "contract": (good_result.get("contract") or {}).get("status"),
            "backend": good_result.get("backend"),
            "fallback_reason": good_result.get("fallback_reason"),
            "model_retry": good_result.get("model_retry"),
            "model_calls": good_calls,
            "files": good_files,
            "pass": good_ok and bad_prompt_locked,
        },
        "always_bad": {
            "generator": always_bad["generator"],
            "status": bad_result.get("status"),
            "contract": (bad_result.get("contract") or {}).get("status"),
            "backend": bad_result.get("backend"),
            "fallback_reason": bad_result.get("fallback_reason"),
            "limits": bad_result.get("limits"),
            "degradation_path": bad_result.get("degradation_path"),
            "model_retry": bad_result.get("model_retry"),
            "model_calls": bad_calls,
            "files": bad_files,
            "pass": bad_ok,
        },
        "status_result": "pass" if good_ok and bad_ok and bad_prompt_locked else "fail",
    }


def run_no_tool_probe(work_root):
    root = pathlib.Path(work_root) / "no_tool"
    root.mkdir(parents=True, exist_ok=True)
    resources = root / "resources.yaml"
    resources.write_text("image_generator: definitely_missing_image_tool_xyz\n", encoding="utf-8")
    case_path = SELFTEST_DIR / "cases" / "mock_2fig.json"
    out_dir = root / "out"
    record = _run_cli_case(
        case_path,
        out_dir,
        ["--mode", "model", "--resources", str(resources)],
    )
    result = record["result"]
    files = _required_output_check(out_dir)
    svg_count = len(list((out_dir / "figures").glob("*.svg")))
    png_count = len(list((out_dir / "figures").glob("*.png")))
    ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and result.get("backend") == "vector_fallback"
        and "no_image_tool" in str(result.get("fallback_reason") or "")
        and any(str(item).startswith("model_backend_unavailable") for item in (result.get("limits") or []))
        and result.get("degradation_path") == "svg_text_layer_composition"
        and files["all_present"]
        and svg_count == 2
        and png_count == 2
        and len(result.get("figures") or []) == 2
    )
    return {
        "command": record["command"],
        "exit_code": record["exit_code"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "backend": result.get("backend"),
        "fallback_reason": result.get("fallback_reason"),
        "degradation_path": result.get("degradation_path"),
        "limits": result.get("limits"),
        "svg_count": svg_count,
        "png_count": png_count,
        "files": files,
        "status_result": "pass" if ok else "fail",
    }


def run_model_gate_probe(work_root):
    """Model-path failure modes: malformed XML, timeout, missing/wrong PNG, PNG tamper."""
    root = (pathlib.Path(work_root) / "model_gate").resolve()
    root.mkdir(parents=True, exist_ok=True)
    base_case = SELFTEST_DIR / "cases" / "mock_2fig.json"
    expected_root = root / "expected"
    render_series.render(str(base_case), str(expected_root), mode="vector")
    expected_manifest = json.loads((expected_root / "manifest.json").read_text(encoding="utf-8"))
    expected_by_id = {item["figure_id"]: item for item in expected_manifest["figures"]}
    case = json.loads(base_case.read_text(encoding="utf-8"))
    bad_fid = case["figures"][0]["figure_id"]
    script = _write_fixture_generator(root)
    resources = root / "resources.yaml"
    resources.write_text("image_generator: python3\nimage_model: test-generator\n", encoding="utf-8")

    def generator(mode, tag):
        state = root / ("%s_state.json" % tag)
        return "python3 %s %s %s %s %s" % (
            _posix_path(script),
            mode,
            _posix_path(expected_root / "figures"),
            _posix_path(state),
            bad_fid,
        )

    def invoke(tag, mode, env=None):
        out_dir = root / ("%s_out" % tag)
        previous = {}
        for key, value in (env or {}).items():
            previous[key] = os.environ.get(key)
            os.environ[key] = value
        try:
            payload = run_case.run(
                str(base_case),
                out_dir,
                mode="model",
                resources=str(resources),
                generator=generator(mode, tag),
            )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        return out_dir, payload["result"]

    malformed_out, malformed = invoke("malformed", "malformed")
    malformed_figs = malformed.get("figures") or []
    malformed_ok = (
        malformed.get("status") == "ok"
        and (malformed.get("contract") or {}).get("status") == "pass"
        and malformed.get("backend") == "vector_fallback"
        and str(malformed.get("fallback_reason") or "").startswith("model_output_malformed")
        and "model_output_malformed" in (malformed.get("limits") or [])
        and (malformed.get("model_retry") or {}).get("status") == "failed_after_retry"
        and [call.get("attempt") for call in malformed.get("model_calls") or []] == [1, 1, 2, 2]
        and malformed.get("image_model_executed") is False
        and malformed.get("model_tool_invoked") is True
        and len(malformed_figs) == 2
        and all(
            entry.get("layout_signature") == expected_by_id[entry["figure_id"]]["layout_signature"]
            for entry in malformed_figs
        )
    )

    timeout_out, timeout = invoke("timeout", "timeout", env={"FIGURE_MODEL_TIMEOUT_SEC": "1"})
    timeout_ok = (
        timeout.get("status") == "ok"
        and (timeout.get("contract") or {}).get("status") == "pass"
        and timeout.get("backend") == "vector_fallback"
        and "tool_timeout" in str(timeout.get("fallback_reason") or "")
        and any(str(item).startswith("model_call_timeout") for item in (timeout.get("limits") or []))
        and timeout.get("image_model_executed") is False
        and len(timeout.get("figures") or []) == 2
    )

    svg_only_out, svg_only = invoke("svg_only", "svg_only")
    svg_only_figs = svg_only.get("figures") or []
    svg_only_binding = ((svg_only.get("dimensions") or {}).get("delivery_compliance") or {}).get(
        "preview_binding"
    ) or {}
    svg_only_audit = subprocess.run(
        [
            sys.executable,
            "-B",
            str(PACKAGE_ROOT / "png_audit.py"),
            "--out",
            str(svg_only_out),
            "--report",
            str(root / "svg_only_png_audit.json"),
        ],
        capture_output=True,
        text=True,
    )
    svg_only_ok = (
        svg_only.get("status") == "ok"
        and (svg_only.get("contract") or {}).get("status") == "pass"
        and svg_only.get("backend") == "model"
        and (svg_only.get("model_retry") or {}).get("status") == "not_needed"
        and svg_only.get("image_model_executed") is False
        and svg_only.get("model_tool_invoked") is True
        and (svg_only.get("image_model") or {}).get("model") == "test-generator"
        and (svg_only.get("image_model") or {}).get("execution_kind") == "generator_override"
        and any(str(item).startswith("png_preview_rendered_from_svg") for item in (svg_only.get("limits") or []))
        and len(svg_only_figs) == 2
        and all(entry.get("png_source") == "rendered_from_svg" for entry in svg_only_figs)
        and all(
            entry.get("layout_signature") == expected_by_id[entry["figure_id"]]["layout_signature"]
            for entry in svg_only_figs
        )
        and all(
            entry.get("text_metrics_signature") == expected_by_id[entry["figure_id"]]["text_metrics_signature"]
            for entry in svg_only_figs
        )
        and all(entry.get("style_facts") == expected_by_id[entry["figure_id"]]["style_facts"] for entry in svg_only_figs)
        and all((entry.get("asset_alignment") or {}).get("match") is True for entry in svg_only_figs)
        and all(
            call.get("output_sha256") == expected_by_id[call["figure_id"]]["svg_sha256"]
            for call in svg_only.get("model_calls") or []
        )
        and all(row.get("match") is True for row in svg_only_binding.get("canvas_rows") or [])
        and all(row.get("match") is True for row in svg_only_binding.get("registration_rows") or [])
        and svg_only_audit.returncode == 0
    )

    wrong_out, wrong = invoke("wrong_png", "wrong_png")
    wrong_delivery = (wrong.get("dimensions") or {}).get("delivery_compliance") or {}
    wrong_failed_checks = [str(item) for item in (wrong_delivery.get("checks_failed") or [])]
    wrong_ok = (
        wrong.get("status") == "fail"
        and wrong.get("backend") == "model"
        and wrong_delivery.get("status") == "fail"
        and "png_preview" in wrong_failed_checks
        and "svg_png_same_canvas" in wrong_failed_checks
        and any(
            row.get("match") is False
            for row in (wrong_delivery.get("preview_binding") or {}).get("canvas_rows") or []
        )
    )

    from PIL import Image, ImageDraw

    tamper_dir = root / "tamper_out"
    shutil.rmtree(tamper_dir, ignore_errors=True)
    shutil.copytree(svg_only_out, tamper_dir)
    # The copied manifest/result still point at the original output directory;
    # rewrite them so the audit reads the tampered copy.
    for name in ("manifest.json", "result.json"):
        copied = tamper_dir / name
        payload_text = copied.read_text(encoding="utf-8")
        copied.write_text(payload_text.replace(str(svg_only_out), str(tamper_dir)), encoding="utf-8")
    tamper_png = tamper_dir / "figures" / ("%s.png" % bad_fid)
    with Image.open(tamper_png) as handle:
        tampered = handle.convert("RGB")
    draw = ImageDraw.Draw(tampered)
    draw.rectangle([tampered.size[0] - 6, 0, tampered.size[0], 6], fill=(0, 0, 0))
    tampered.save(tamper_png, format="PNG")
    tamper_audit = subprocess.run(
        [
            sys.executable,
            "-B",
            str(PACKAGE_ROOT / "png_audit.py"),
            "--out",
            str(tamper_dir),
            "--report",
            str(root / "tamper_png_audit.json"),
        ],
        capture_output=True,
        text=True,
    )
    tamper_report = json.loads((root / "tamper_png_audit.json").read_text(encoding="utf-8"))
    tamper_failed_checks = {}
    for row in tamper_report.get("rows") or []:
        if row.get("figure_id") == bad_fid:
            tamper_failed_checks = {key: value for key, value in (row.get("checks") or {}).items() if not value}
    tamper_ok = (
        tamper_audit.returncode == 1
        and tamper_report.get("status") == "fail"
        and "result_png_sha256" in tamper_failed_checks
        and "png_registration" in tamper_failed_checks
    )

    return {
        "malformed": {
            "status": malformed.get("status"),
            "contract": (malformed.get("contract") or {}).get("status"),
            "backend": malformed.get("backend"),
            "fallback_reason": malformed.get("fallback_reason"),
            "limits": malformed.get("limits"),
            "model_retry": malformed.get("model_retry"),
            "model_calls": len(malformed.get("model_calls") or []),
            "image_model_executed": malformed.get("image_model_executed"),
            "pass": malformed_ok,
        },
        "timeout": {
            "status": timeout.get("status"),
            "contract": (timeout.get("contract") or {}).get("status"),
            "backend": timeout.get("backend"),
            "fallback_reason": timeout.get("fallback_reason"),
            "limits": timeout.get("limits"),
            "image_model_executed": timeout.get("image_model_executed"),
            "pass": timeout_ok,
        },
        "svg_only_model_success": {
            "status": svg_only.get("status"),
            "contract": (svg_only.get("contract") or {}).get("status"),
            "backend": svg_only.get("backend"),
            "model_retry": (svg_only.get("model_retry") or {}).get("status"),
            "image_model": svg_only.get("image_model"),
            "limits": svg_only.get("limits"),
            "layout_signatures_equal_vector": [
                entry.get("layout_signature") == expected_by_id[entry["figure_id"]]["layout_signature"]
                for entry in svg_only_figs
            ],
            "preview_binding": svg_only_binding,
            "png_audit_exit": svg_only_audit.returncode,
            "pass": svg_only_ok,
        },
        "wrong_png_canvas": {
            "status": wrong.get("status"),
            "failures": wrong.get("failures"),
            "delivery_status": wrong_delivery.get("status"),
            "preview_binding": wrong_delivery.get("preview_binding"),
            "pass": wrong_ok,
        },
        "png_tamper_rejected": {
            "png_audit_exit": tamper_audit.returncode,
            "audit_status": tamper_report.get("status"),
            "failed_checks": tamper_failed_checks,
            "registration": next(
                (row.get("registration") for row in tamper_report.get("rows") or [] if row.get("figure_id") == bad_fid),
                None,
            ),
            "pass": tamper_ok,
        },
        "status_result": "pass" if all((malformed_ok, timeout_ok, svg_only_ok, wrong_ok, tamper_ok)) else "fail",
    }


def run_long_label_probe(work_root):
    """A 96-character label must re-wrap without moving the structural signature."""
    root = (pathlib.Path(work_root) / "long_label").resolve()
    root.mkdir(parents=True, exist_ok=True)
    base_path = SELFTEST_DIR / "cases" / "mock_2fig.json"
    base = json.loads(base_path.read_text(encoding="utf-8"))
    long_case = json.loads(json.dumps(base, ensure_ascii=False))
    long_case["case_id"] = "long-label"
    long_text = (
        "Intratumoural CD8+ effector T lymphocyte with exhausted PD-1 high phenotype and clonal expansion"
    )
    for figure in long_case["figures"]:
        for panel in figure.get("panels") or []:
            for node in panel.get("nodes") or []:
                # Every figure sharing the "cell" object gets the same long label,
                # otherwise the cross-figure font-size consistency check (rightly)
                # reports that the same object is drawn with two label sizes.
                if "cell" in str(node.get("label") or "").lower():
                    node["label"] = long_text
    long_path = root / "long_case.json"
    long_path.write_text(json.dumps(long_case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    frozen_dir = root / "frozen"
    base_out = root / "base_out"
    long_out = root / "long_out"
    base_run = _run_cli_case(base_path, base_out, ["--freeze", str(frozen_dir)])
    long_run = _run_cli_case(long_path, long_out, ["--frozen", str(frozen_dir)])
    base_result = base_run["result"]
    long_result = long_run["result"]
    base_by_id = {entry["figure_id"]: entry for entry in base_result.get("figures") or []}
    long_by_id = {entry["figure_id"]: entry for entry in long_result.get("figures") or []}
    checks = {
        entry["name"]: entry
        for entry in (json.loads((long_out / "diff_report.json").read_text(encoding="utf-8")).get("checks") or [])
    }
    label_fit_ok = all(
        checks.get("figure:%s/label_fit" % fid, {}).get("status") == "pass" for fid in ("fig_1", "fig_2")
    )
    structure_stable = all(
        base_by_id[fid].get("layout_signature") == long_by_id[fid].get("layout_signature")
        for fid in ("fig_1", "fig_2")
    )
    text_changed = any(
        base_by_id[fid].get("text_metrics_signature") != long_by_id[fid].get("text_metrics_signature")
        for fid in ("fig_1", "fig_2")
    )
    long_manifest = json.loads((long_out / "manifest.json").read_text(encoding="utf-8"))
    manifest_by_id = {entry["figure_id"]: entry for entry in long_manifest.get("figures") or []}
    wrapped_present = all(
        bool(entry.get("wrapped_nodes")) for entry in manifest_by_id.values()
    )
    ok = (
        base_run["exit_code"] == 0
        and long_run["exit_code"] == 0
        and long_result.get("status") == "ok"
        and (long_result.get("contract") or {}).get("status") == "pass"
        and long_result.get("style_reused_from_frozen") is True
        and label_fit_ok
        and structure_stable
        and text_changed
        and wrapped_present
    )
    return {
        "command": long_run["command"],
        "freeze_command": base_run["command"],
        "status": long_result.get("status"),
        "contract": (long_result.get("contract") or {}).get("status"),
        "style_reused_from_frozen": long_result.get("style_reused_from_frozen"),
        "label_fit_ok": label_fit_ok,
        "structure_stable": structure_stable,
        "text_metrics_changed": text_changed,
        "wrapped_nodes": {fid: entry.get("wrapped_nodes") for fid, entry in manifest_by_id.items()},
        "frozen_layout_checks": {
            fid: (entry or {}).get("match")
            for fid, entry in (long_manifest.get("frozen_layout_checks") or {}).items()
        },
        "status_result": "pass" if ok else "fail",
    }


def _write_synthetic_png(path, width=32, height=32, rgba=(196, 36, 36, 255)):
    """Write a small valid RGBA PNG with the standard library only."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = b"\x00" + bytes(rgba) * width
    raw = row * height

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    blob = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(blob)
    return path


def run_agent_tool_probe(work_root):
    """resources.yaml with a non-CLI Agent tool name must probe as mode=agent_tool."""
    from lib import capabilities, model_adapter

    root = pathlib.Path(work_root) / "agent_tool"
    root.mkdir(parents=True, exist_ok=True)
    nested = root / "resources_nested.yaml"
    nested.write_text(
        "tools:\n  image_generation:\n    type: tool\n    name: image_generation\n  note: runtime\n",
        encoding="utf-8",
    )
    scalar = root / "resources_scalar.yaml"
    scalar.write_text("image_tool: generate_image\n", encoding="utf-8")
    flow = root / "resources_flow.yaml"
    flow.write_text("agent:\n  image_generation: {type: tool, name: image_generation}\n", encoding="utf-8")
    cli = root / "resources_cli.yaml"
    cli.write_text("image_generator: python3\nimage_model: test-generator\n", encoding="utf-8")
    missing = root / "resources_missing.yaml"
    missing.write_text("image_generator: definitely_missing_image_tool_xyz\n", encoding="utf-8")

    nested_state = capabilities.probe(str(nested))
    scalar_state = capabilities.probe(str(scalar))
    flow_state = capabilities.probe(str(flow))
    adapter_state = model_adapter.probe(str(nested))
    cli_state = capabilities.probe(str(cli))
    missing_state = capabilities.probe(str(missing))
    probe_ok = (
        nested_state.get("available") is True
        and nested_state.get("mode") == "agent_tool"
        and nested_state.get("tool") == "image_generation"
        and nested_state.get("source") == str(nested)
        and nested_state.get("reason") == "ok"
        and scalar_state.get("mode") == "agent_tool"
        and scalar_state.get("tool") == "generate_image"
        and flow_state.get("mode") == "agent_tool"
        and flow_state.get("tool") == "image_generation"
        and adapter_state.get("available") is True
        and adapter_state.get("mode") == "agent_tool"
        and adapter_state.get("tool") == "image_generation"
        and cli_state.get("available") is True
        and cli_state.get("mode") == "cli"
        and cli_state.get("tool") in ("python3", shutil.which("python3"))
        and missing_state.get("available") is False
        and missing_state.get("reason") == "resources_yaml_has_no_runnable_image_tool"
    )
    case_path = SELFTEST_DIR / "cases" / "mock_2fig.json"
    out_dir = root / "out_no_assets"
    payload = run_case.run(str(case_path), out_dir, mode="model", resources=str(nested))
    result = payload["result"]
    no_assets_ok = (
        payload["contract"]["status"] == "pass"
        and result.get("status") == "ok"
        and result.get("backend") == "vector_fallback"
        and str(result.get("fallback_reason") or "").startswith("agent_tool_not_invoked")
        and (result.get("capability") or {}).get("mode") == "agent_tool"
        and result.get("validation_scope") == "vector_fallback"
        and result.get("image_model_executed") is False
        and result.get("style_validation_status") == "pass"
        and any(str(item).startswith("agent_tool_requires_runtime_assets") for item in result.get("limits") or [])
    )
    ok = probe_ok and no_assets_ok
    return {
        "nested": {key: nested_state.get(key) for key in ("available", "mode", "tool", "source", "reason")},
        "scalar": {key: scalar_state.get(key) for key in ("available", "mode", "tool")},
        "flow": {key: flow_state.get(key) for key in ("available", "mode", "tool")},
        "adapter": {key: adapter_state.get(key) for key in ("available", "mode", "tool")},
        "cli_precedence": {key: cli_state.get(key) for key in ("available", "mode", "tool")},
        "missing_cli": {key: missing_state.get(key) for key in ("available", "reason")},
        "no_assets_run": {
            "status": result.get("status"),
            "backend": result.get("backend"),
            "fallback_reason": result.get("fallback_reason"),
            "validation_scope": result.get("validation_scope"),
            "limits": result.get("limits"),
            "pass": no_assets_ok,
        },
        "status_result": "pass" if ok else "fail",
    }


def run_model_asset_probe(work_root):
    """A valid runtime PNG is embedded as <image> while vector nodes/arrows/text stay editable."""
    from lib import svg_probe

    root = (pathlib.Path(work_root) / "model_assets").resolve()
    root.mkdir(parents=True, exist_ok=True)
    case_path = SELFTEST_DIR / "cases" / "mock_2fig.json"
    resources = root / "resources.yaml"
    resources.write_text(
        "tools:\n  image_generation:\n    type: tool\n    name: image_generation\n",
        encoding="utf-8",
    )
    baseline_out = root / "baseline"
    baseline = run_case.run(str(case_path), baseline_out, mode="vector")
    baseline_result = baseline["result"]
    baseline_by_id = {entry["figure_id"]: entry for entry in baseline_result.get("figures") or []}
    baseline_style = json.loads((baseline_out / "style.json").read_text(encoding="utf-8"))
    baseline_invariants = json.loads((baseline_out / "invariants.json").read_text(encoding="utf-8"))

    assets_dir = root / "assets"
    cell_png = _write_synthetic_png(assets_dir / "fig_1" / "A_CELL.png", rgba=(196, 36, 36, 255))
    cluster_png = _write_synthetic_png(assets_dir / "fig_2" / "A_CLUSTER.png", rgba=(36, 120, 196, 255))
    out_dir = root / "out"
    record = _run_cli_case(
        case_path,
        out_dir,
        [
            "--mode",
            "model",
            "--resources",
            str(resources),
            "--model-assets",
            str(assets_dir),
        ],
    )
    result = record["result"]
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    calls_payload = json.loads((out_dir / "model_calls.json").read_text(encoding="utf-8"))
    calls = calls_payload.get("calls") or []
    manifest_calls = manifest.get("model_calls") or []
    out_style = json.loads((out_dir / "style.json").read_text(encoding="utf-8"))
    out_invariants = json.loads((out_dir / "invariants.json").read_text(encoding="utf-8"))

    svg_facts = {}
    svg_ok = True
    for entry in result.get("figures") or []:
        fid = entry["figure_id"]
        svg_path = out_dir / entry["svg"]
        text = svg_path.read_text(encoding="utf-8")
        probe = svg_probe.probe(svg_path)
        facts = {
            "image_tags": text.count("<image "),
            "text_tags": text.count("<text "),
            "polyline_tags": text.count("<polyline "),
            "path_tags": text.count("<path "),
            "node_tags": text.count('class="node"'),
            "href_ok": 'href="assets/model/%s/' % fid in text,
            "nodes": len(probe["nodes"]),
            "arrows": len(probe["arrows"]),
            "symbols_by_node": {key: sorted(value) for key, value in probe["symbols_by_node"].items()},
        }
        svg_facts[fid] = facts
        if not (
            facts["image_tags"] >= 1
            and facts["text_tags"] >= 1
            and (facts["polyline_tags"] >= 1 or facts["path_tags"] >= 1)
            and facts["node_tags"] == facts["nodes"]
            and facts["href_ok"]
            and facts["nodes"] == baseline_by_id[fid]["node_count"]
            and facts["arrows"] == baseline_by_id[fid]["arrow_count"]
        ):
            svg_ok = False
    call_ok = (
        len(calls) == 2
        and len(manifest_calls) == 2
        and calls_payload.get("image_model_executed") is False
        and calls_payload.get("model_tool_invoked") is False
        and calls_payload.get("model_assets_embedded") is True
        and calls_payload.get("model_execution_status") == "not_executed_assets_supplied"
        and all(
            isinstance(call.get("sha256"), str)
            and len(call["sha256"]) == 64
            and call.get("tool") == "image_generation"
            and call.get("call_index") in (1, 2)
            and call.get("saved_path")
            and pathlib.Path(call["saved_path"]).is_file()
            and hashlib.sha256(pathlib.Path(call["saved_path"]).read_bytes()).hexdigest() == call["sha256"]
            and call.get("status") == "accepted"
            for call in calls
        )
        and all(call.get("sha256") in (calls[0].get("sha256"), calls[1].get("sha256")) for call in manifest_calls)
        and calls[0].get("sha256") == hashlib.sha256(cell_png.read_bytes()).hexdigest()
        and calls[1].get("sha256") == hashlib.sha256(cluster_png.read_bytes()).hexdigest()
    )
    structure_ok = (
        out_style == baseline_style
        and out_invariants == baseline_invariants
        and all(
            entry.get("layout_signature") == baseline_by_id[entry["figure_id"]].get("layout_signature")
            and entry.get("style_facts", {}).get("object_counts") == baseline_by_id[entry["figure_id"]]["style_facts"]["object_counts"]
            for entry in result.get("figures") or []
        )
    )
    audit_out = root / "png_audit_asset.json"
    audit = subprocess.run(
        [sys.executable, "-B", str(PACKAGE_ROOT / "png_audit.py"), "--out", str(out_dir), "--report", str(audit_out)],
        cwd=str(PACKAGE_ROOT),
        capture_output=True,
        text=True,
    )
    png_audit_ok = audit.returncode == 0 and json.loads(audit_out.read_text(encoding="utf-8")).get("status") == "pass"
    result_ok = (
        record["exit_code"] == 0
        and result.get("status") == "ok"
        and (result.get("contract") or {}).get("status") == "pass"
        and result.get("backend") == "model"
        and result.get("model_execution_kind") == "agent_tool_asset_embedding"
        and result.get("degradation_path") == "agent_tool_model_asset_svg"
        and result.get("image_model_executed") is False
        and result.get("model_tool_invoked") is False
        and result.get("model_assets_embedded") is True
        and result.get("model_execution_status") == "not_executed_assets_supplied"
        and (result.get("image_model") or {}).get("executed") is False
        and (result.get("image_model") or {}).get("assets_embedded") is True
        and (result.get("image_model") or {}).get("execution_status") == "not_executed_assets_supplied"
        and result.get("validation_scope") == "agent_tool_model_assets"
        and result.get("validation_backend") == "svg_vector"
        and result.get("model_backend_status") == "agent_tool_assets_accepted"
        and result.get("style_validation_status") == "pass"
        and (result.get("style_validation") or {}).get("image_model_executed") is False
        and (result.get("model_gate") or {}).get("status") == "pass"
        and (result.get("model_assets") or {}).get("accepted") is True
        and (result.get("capability") or {}).get("mode") == "agent_tool"
        and not result.get("limits")
        and result.get("model_calls_file") == "model_calls.json"
        and all(entry.get("producer") == "model_asset_embedding" for entry in result.get("figures") or [])
    )
    # Deterministic rerun: same SVG bytes with the same asset directory.
    out_second = root / "out_second"
    record_second = _run_cli_case(
        case_path,
        out_second,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(assets_dir)],
    )
    deterministic = all(
        (out_dir / "figures" / ("%s.svg" % entry["figure_id"])).read_bytes()
        == (out_second / "figures" / ("%s.svg" % entry["figure_id"])).read_bytes()
        for entry in result.get("figures") or []
    ) and record_second["result"].get("style_validation_status") == "pass"

    # Manifest-selected single asset + partial embedding (other figure stays vector).
    partial_dir = root / "partial_assets"
    partial_dir.mkdir(parents=True, exist_ok=True)
    _write_synthetic_png(partial_dir / "fig_1" / "A_CELL.png", rgba=(120, 36, 196, 255))
    partial_sha = hashlib.sha256((partial_dir / "fig_1" / "A_CELL.png").read_bytes()).hexdigest()
    (partial_dir / "manifest.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "figure_id": "fig_1",
                        "asset_id": "A_CELL",
                        "png": "fig_1/A_CELL.png",
                        "sha256": partial_sha,
                        "tool": "runtime_image_tool",
                        "call_index": 7,
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    partial_out = root / "partial_out"
    partial_record = _run_cli_case(
        case_path,
        partial_out,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(partial_dir)],
    )
    partial_result = partial_record["result"]
    partial_calls = partial_result.get("model_calls") or []
    partial_svgs = {
        "fig_1": (partial_out / "figures" / "fig_1.svg").read_text(encoding="utf-8"),
        "fig_2": (partial_out / "figures" / "fig_2.svg").read_text(encoding="utf-8"),
    }
    partial_ok = (
        partial_record["exit_code"] == 0
        and partial_result.get("status") == "ok"
        and partial_result.get("backend") == "model"
        and partial_result.get("image_model_executed") is False
        and partial_result.get("model_assets_embedded") is True
        and partial_result.get("model_execution_status") == "not_executed_assets_supplied"
        and partial_result.get("style_validation_status") == "pass"
        and len(partial_calls) == 1
        and partial_calls[0].get("asset_id") == "A_CELL"
        and partial_calls[0].get("tool") == "runtime_image_tool"
        and partial_calls[0].get("call_index") == 7
        and partial_calls[0].get("sha256") == partial_sha
        and "<image " in partial_svgs["fig_1"]
        and "<image " not in partial_svgs["fig_2"]
        and 'class="node"' in partial_svgs["fig_2"]
    )

    # Hash mismatch and missing asset must degrade to pure vector with limits, without crashing.
    bad_dir = root / "bad_hash"
    bad_dir.mkdir(parents=True, exist_ok=True)
    _write_synthetic_png(bad_dir / "fig_1" / "A_CELL.png")
    (bad_dir / "manifest.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "figure_id": "fig_1",
                        "asset_id": "A_CELL",
                        "sha256": "0" * 64,
                        "tool": "image_generation",
                        "call_index": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    bad_out = root / "bad_hash_out"
    bad_record = _run_cli_case(
        case_path,
        bad_out,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(bad_dir)],
    )
    bad_result = bad_record["result"]
    bad_ok = (
        bad_record["exit_code"] == 0
        and bad_result.get("status") == "ok"
        and (bad_result.get("contract") or {}).get("status") == "pass"
        and bad_result.get("backend") == "vector_fallback"
        and "model_asset_hash_mismatch" in str(bad_result.get("fallback_reason") or "")
        and any(str(item).startswith("model_asset_hash_mismatch") for item in bad_result.get("limits") or [])
        and bad_result.get("validation_scope") == "vector_fallback"
        and bad_result.get("model_backend_status") == "model_asset_rejected"
        and bad_result.get("image_model_executed") is False
        and bad_result.get("model_tool_invoked") is False
        and bad_result.get("model_assets_embedded") is False
        and bad_result.get("model_execution_status") == "not_executed_vector_fallback"
        and bad_result.get("style_validation_status") == "pass"
        and all("<image " not in svg.read_text(encoding="utf-8") for svg in (bad_out / "figures").glob("*.svg"))
    )
    missing_dir = root / "missing_asset"
    missing_dir.mkdir(parents=True, exist_ok=True)
    (missing_dir / "manifest.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "figure_id": "fig_1",
                        "asset_id": "A_CELL",
                        "sha256": "0" * 64,
                        "tool": "image_generation",
                        "call_index": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    missing_out = root / "missing_out"
    missing_record = _run_cli_case(
        case_path,
        missing_out,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(missing_dir)],
    )
    missing_result = missing_record["result"]
    missing_ok = (
        missing_record["exit_code"] == 0
        and missing_result.get("status") == "ok"
        and missing_result.get("backend") == "vector_fallback"
        and any(str(item).startswith("model_asset_missing") for item in missing_result.get("limits") or [])
        and missing_result.get("image_model_executed") is False
        and missing_result.get("model_assets_embedded") is False
        and missing_result.get("model_execution_status") == "not_executed_vector_fallback"
        and missing_result.get("style_validation_status") == "pass"
        and all("<image " not in svg.read_text(encoding="utf-8") for svg in (missing_out / "figures").glob("*.svg"))
    )

    # Frozen snapshot: model asset run reuses frozen style and keeps structural signatures.
    frozen_dir = root / "frozen"
    freeze_out = root / "freeze_out"
    freeze_record = _run_cli_case(
        case_path,
        freeze_out,
        ["--mode", "vector", "--freeze", str(frozen_dir)],
    )
    frozen_out = root / "frozen_out"
    frozen_record = _run_cli_case(
        case_path,
        frozen_out,
        [
            "--mode",
            "model",
            "--resources",
            str(resources),
            "--model-assets",
            str(assets_dir),
            "--frozen",
            str(frozen_dir),
        ],
    )
    frozen_result = frozen_record["result"]
    frozen_ok = (
        freeze_record["exit_code"] == 0
        and frozen_record["exit_code"] == 0
        and frozen_result.get("status") == "ok"
        and frozen_result.get("backend") == "model"
        and frozen_result.get("style_reused_from_frozen") is True
        and frozen_result.get("style_validation_status") == "pass"
        and all(
            (entry or {}).get("match") is True
            for entry in (json.loads((frozen_out / "manifest.json").read_text(encoding="utf-8")).get("frozen_layout_checks") or {}).values()
        )
    )

    # Unknown asset slot and invalid PNG must degrade to pure vector without crashing.
    unknown_dir = root / "unknown_slot_assets"
    unknown_dir.mkdir(parents=True, exist_ok=True)
    unknown_png = _write_synthetic_png(unknown_dir / "fig_1" / "A_CELL.png", rgba=(60, 140, 60, 255))
    unknown_sha = hashlib.sha256(unknown_png.read_bytes()).hexdigest()
    (unknown_dir / "manifest.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "figure_id": "fig_1",
                        "asset_id": "A_CELL_UNKNOWN",
                        "png": "fig_1/A_CELL.png",
                        "sha256": unknown_sha,
                        "tool": "image_generation",
                        "call_index": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    unknown_out = root / "unknown_slot_out"
    unknown_record = _run_cli_case(
        case_path,
        unknown_out,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(unknown_dir)],
    )
    unknown_result = unknown_record["result"]
    unknown_ok = (
        unknown_record["exit_code"] == 0
        and unknown_result.get("status") == "ok"
        and (unknown_result.get("contract") or {}).get("status") == "pass"
        and unknown_result.get("backend") == "vector_fallback"
        and "model_asset_unknown_asset" in str(unknown_result.get("fallback_reason") or "")
        and any(str(item).startswith("model_asset_unknown_asset") for item in unknown_result.get("limits") or [])
        and unknown_result.get("image_model_executed") is False
        and unknown_result.get("model_tool_invoked") is False
        and unknown_result.get("model_assets_embedded") is False
        and unknown_result.get("model_execution_status") == "not_executed_vector_fallback"
        and unknown_result.get("style_validation_status") == "pass"
        and all("<image " not in svg.read_text(encoding="utf-8") for svg in (unknown_out / "figures").glob("*.svg"))
    )

    invalid_dir = root / "invalid_png_assets"
    invalid_dir.mkdir(parents=True, exist_ok=True)
    invalid_png = invalid_dir / "fig_1" / "A_CELL.png"
    invalid_png.parent.mkdir(parents=True, exist_ok=True)
    invalid_png.write_bytes(b"not a valid png payload for p4d")
    invalid_sha = hashlib.sha256(invalid_png.read_bytes()).hexdigest()
    (invalid_dir / "manifest.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "figure_id": "fig_1",
                        "asset_id": "A_CELL",
                        "png": "fig_1/A_CELL.png",
                        "sha256": invalid_sha,
                        "tool": "image_generation",
                        "call_index": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    invalid_out = root / "invalid_png_out"
    invalid_record = _run_cli_case(
        case_path,
        invalid_out,
        ["--mode", "model", "--resources", str(resources), "--model-assets", str(invalid_dir)],
    )
    invalid_result = invalid_record["result"]
    invalid_ok = (
        invalid_record["exit_code"] == 0
        and invalid_result.get("status") == "ok"
        and (invalid_result.get("contract") or {}).get("status") == "pass"
        and invalid_result.get("backend") == "vector_fallback"
        and "model_asset_invalid_png" in str(invalid_result.get("fallback_reason") or "")
        and any(str(item).startswith("model_asset_invalid_png") for item in invalid_result.get("limits") or [])
        and invalid_result.get("image_model_executed") is False
        and invalid_result.get("model_tool_invoked") is False
        and invalid_result.get("model_assets_embedded") is False
        and invalid_result.get("model_execution_status") == "not_executed_vector_fallback"
        and invalid_result.get("style_validation_status") == "pass"
        and all("<image " not in svg.read_text(encoding="utf-8") for svg in (invalid_out / "figures").glob("*.svg"))
    )

    # Copied output directory PNG audit: --out is the root; stale absolute manifest/result paths
    # are rebased under --out and never allowed to point back at the original directory.
    def run_copy_audit(out_path, tag):
        report_path = root / ("png_audit_%s.json" % tag)
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(PACKAGE_ROOT / "png_audit.py"),
                "--out",
                str(out_path),
                "--report",
                str(report_path),
            ],
            cwd=str(PACKAGE_ROOT),
            capture_output=True,
            text=True,
        )
        return proc, json.loads(report_path.read_text(encoding="utf-8"))

    def resolved_values(report):
        values = []
        for item in (report.get("resolved_paths") or {}).values():
            if isinstance(item, dict):
                values.extend(str(value) for value in item.values() if isinstance(value, str))
        return values

    copied_clean = root / "copied_clean"
    shutil.copytree(out_dir, copied_clean)
    clean_copy_proc, clean_copy_report = run_copy_audit(copied_clean, "copied_clean")
    clean_copy_audited = [str(item) for item in clean_copy_report.get("audited_files") or []]
    clean_copy_values = resolved_values(clean_copy_report)
    clean_copy_ok = (
        clean_copy_proc.returncode == 0
        and clean_copy_report.get("status") == "pass"
        and not (clean_copy_report.get("summary") or {}).get("failed")
        and len(clean_copy_audited) == 2
        and all(str(copied_clean) in item for item in clean_copy_audited)
        and clean_copy_values
        and all(str(copied_clean) in item for item in clean_copy_values)
        and not any(str(out_dir) in item for item in clean_copy_audited + clean_copy_values)
    )

    copied_tamper = root / "copied_tamper"
    shutil.copytree(out_dir, copied_tamper)
    tamper_png = copied_tamper / "figures" / "fig_1.png"
    from PIL import Image, ImageDraw

    with Image.open(tamper_png) as handle:
        tampered_image = handle.convert("RGB")
    ImageDraw.Draw(tampered_image).rectangle([tampered_image.size[0] - 8, 0, tampered_image.size[0], 8], fill=(0, 0, 0))
    tampered_image.save(tamper_png, format="PNG")
    tamper_actual = hashlib.sha256(tamper_png.read_bytes()).hexdigest()
    orig_result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    tamper_expected = next(
        entry.get("png_sha256") for entry in orig_result.get("figures") or [] if entry.get("figure_id") == "fig_1"
    )
    tamper_proc, tamper_copy_report = run_copy_audit(copied_tamper, "copied_tamper")
    tamper_copy_row = next((r for r in tamper_copy_report.get("rows") or [] if r.get("figure_id") == "fig_1"), {})
    tamper_copy_failure = next((f for f in tamper_copy_report.get("failures") or [] if f.get("figure_id") == "fig_1"), {})
    tamper_copy_audited = [str(item) for item in tamper_copy_report.get("audited_files") or []]
    tamper_copy_values = resolved_values(tamper_copy_report)
    tamper_copy_ok = (
        tamper_proc.returncode == 1
        and tamper_copy_report.get("status") == "fail"
        and "fig_1" in (tamper_copy_report.get("summary") or {}).get("failed", [])
        and tamper_copy_row.get("status") == "fail"
        and tamper_copy_row.get("failure_reason") == "result_png_sha256 mismatch"
        and "result_png_sha256" in (tamper_copy_row.get("failed_checks") or [])
        and tamper_copy_failure.get("reason") == "result_png_sha256 mismatch"
        and tamper_copy_failure.get("expected_sha256") == tamper_expected
        and tamper_copy_failure.get("actual_sha256") == tamper_actual
        and tamper_copy_failure.get("resolved_path") == str(tamper_png)
        and str(tamper_png) in tamper_copy_audited
        and any(str(copied_tamper) in item for item in tamper_copy_values)
        and not any(str(out_dir) in item for item in tamper_copy_audited + tamper_copy_values)
    )

    copied_missing = root / "copied_missing"
    shutil.copytree(out_dir, copied_missing)
    missing_copy_png = copied_missing / "figures" / "fig_2.png"
    missing_copy_png.unlink()
    missing_copy_proc, missing_copy_report = run_copy_audit(copied_missing, "copied_missing")
    missing_copy_failure = next((f for f in missing_copy_report.get("failures") or [] if f.get("figure_id") == "fig_2"), {})
    missing_copy_ok = (
        missing_copy_proc.returncode == 1
        and missing_copy_report.get("status") == "fail"
        and "fig_2" in (missing_copy_report.get("summary") or {}).get("failed", [])
        and missing_copy_failure.get("reason") == "preview_missing"
        and missing_copy_failure.get("resolved_path") == str(missing_copy_png)
        and any(str(copied_missing) in item for item in resolved_values(missing_copy_report))
    )

    copied_other = root / "copied_other_paths"
    shutil.copytree(out_dir, copied_other)
    stale_prefix = "/stale/elsewhere/output"
    for name in ("manifest.json", "result.json"):
        json_path = copied_other / name
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        for figure_entry in payload.get("figures") or []:
            for key in ("svg", "png"):
                value = figure_entry.get(key)
                if isinstance(value, str) and value.startswith(str(out_dir)):
                    figure_entry[key] = stale_prefix + value[len(str(out_dir)):]
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    other_proc, other_report = run_copy_audit(copied_other, "copied_other_paths")
    other_audited = [str(item) for item in other_report.get("audited_files") or []]
    other_values = resolved_values(other_report)
    other_paths_ok = (
        other_proc.returncode == 0
        and other_report.get("status") == "pass"
        and not (other_report.get("summary") or {}).get("failed")
        and len(other_audited) == 2
        and all(str(copied_other) in item for item in other_audited)
        and all(str(copied_other) in item for item in other_values)
        and not any(stale_prefix in item for item in other_audited + other_values)
    )

    copied_relative = root / "copied_relative"
    shutil.copytree(out_dir, copied_relative)
    for name in ("manifest.json", "result.json"):
        json_path = copied_relative / name
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        for figure_entry in payload.get("figures") or []:
            for key in ("svg", "png"):
                value = figure_entry.get(key)
                if isinstance(value, str):
                    marker = "/%s/" % ("figures")
                    if marker in value:
                        figure_entry[key] = value.split(marker, 1)[1]
                        figure_entry[key] = "figures/" + figure_entry[key]
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    relative_proc, relative_report = run_copy_audit(copied_relative, "copied_relative")
    relative_audited = [str(item) for item in relative_report.get("audited_files") or []]
    relative_values = resolved_values(relative_report)
    relative_ok = (
        relative_proc.returncode == 0
        and relative_report.get("status") == "pass"
        and not (relative_report.get("summary") or {}).get("failed")
        and len(relative_audited) == 2
        and all(str(copied_relative) in item for item in relative_audited)
        and all(str(copied_relative) in item for item in relative_values)
        and sorted(pathlib.Path(item).name for item in relative_audited)
        == sorted(pathlib.Path(item).name for item in clean_copy_audited)
        and relative_report.get("status") == clean_copy_report.get("status")
        and relative_report.get("summary", {}).get("failed") == clean_copy_report.get("summary", {}).get("failed")
    )

    copied_conflict = root / "copied_manifest_conflict"
    shutil.copytree(out_dir, copied_conflict)
    conflict_manifest_path = copied_conflict / "manifest.json"
    conflict_manifest = json.loads(conflict_manifest_path.read_text(encoding="utf-8"))
    for figure_entry in conflict_manifest.get("figures") or []:
        if figure_entry.get("figure_id") == "fig_1":
            figure_entry["png_sha256"] = "0" * 64
    conflict_manifest_path.write_text(json.dumps(conflict_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    conflict_proc, conflict_report = run_copy_audit(copied_conflict, "copied_manifest_conflict")
    conflict_failure = next((f for f in conflict_report.get("failures") or [] if f.get("figure_id") == "fig_1"), {})
    conflict_ok = (
        conflict_proc.returncode == 1
        and conflict_report.get("status") == "fail"
        and "fig_1" in (conflict_report.get("summary") or {}).get("failed", [])
        and conflict_failure.get("reason") == "manifest_png_sha256 mismatch"
        and "png_sha256_expectations_consistent" in (conflict_failure.get("failed_checks") or [])
        and conflict_failure.get("resolved_path") == str(copied_conflict / "figures" / "fig_1.png")
    )
    copy_audit_ok = (
        clean_copy_ok
        and tamper_copy_ok
        and missing_copy_ok
        and other_paths_ok
        and relative_ok
        and conflict_ok
    )

    ok = (
        svg_ok
        and call_ok
        and structure_ok
        and png_audit_ok
        and result_ok
        and deterministic
        and partial_ok
        and bad_ok
        and missing_ok
        and unknown_ok
        and invalid_ok
        and copy_audit_ok
        and frozen_ok
    )
    return {
        "command": record["command"],
        "status": result.get("status"),
        "contract": (result.get("contract") or {}).get("status"),
        "backend": result.get("backend"),
        "model_execution_kind": result.get("model_execution_kind"),
        "validation_scope": result.get("validation_scope"),
        "validation_backend": result.get("validation_backend"),
        "model_backend_status": result.get("model_backend_status"),
        "image_model_executed": result.get("image_model_executed"),
        "model_tool_invoked": result.get("model_tool_invoked"),
        "model_assets_embedded": result.get("model_assets_embedded"),
        "model_execution_status": result.get("model_execution_status"),
        "style_validation_status": result.get("style_validation_status"),
        "model_calls_count": len(calls),
        "model_calls_file_sha256": result.get("model_calls_sha256"),
        "svg_facts": svg_facts,
        "structure_unchanged": structure_ok,
        "model_calls_have_sha256": call_ok,
        "png_audit_exit": audit.returncode,
        "png_audit_pass": png_audit_ok,
        "result_checks_pass": result_ok,
        "deterministic": deterministic,
        "manifest_single_asset": {
            "status": partial_result.get("status"),
            "backend": partial_result.get("backend"),
            "calls": [
                {
                    "asset_id": call.get("asset_id"),
                    "tool": call.get("tool"),
                    "call_index": call.get("call_index"),
                    "sha256": call.get("sha256"),
                }
                for call in partial_calls
            ],
            "pass": partial_ok,
        },
        "hash_mismatch_fallback": {
            "status": bad_result.get("status"),
            "backend": bad_result.get("backend"),
            "fallback_reason": bad_result.get("fallback_reason"),
            "validation_scope": bad_result.get("validation_scope"),
            "model_backend_status": bad_result.get("model_backend_status"),
            "limits": bad_result.get("limits"),
            "pass": bad_ok,
        },
        "missing_asset_fallback": {
            "status": missing_result.get("status"),
            "backend": missing_result.get("backend"),
            "limits": missing_result.get("limits"),
            "pass": missing_ok,
        },
        "unknown_slot_fallback": {
            "status": unknown_result.get("status"),
            "backend": unknown_result.get("backend"),
            "fallback_reason": unknown_result.get("fallback_reason"),
            "limits": unknown_result.get("limits"),
            "image_model_executed": unknown_result.get("image_model_executed"),
            "model_assets_embedded": unknown_result.get("model_assets_embedded"),
            "pass": unknown_ok,
        },
        "invalid_png_fallback": {
            "status": invalid_result.get("status"),
            "backend": invalid_result.get("backend"),
            "fallback_reason": invalid_result.get("fallback_reason"),
            "limits": invalid_result.get("limits"),
            "image_model_executed": invalid_result.get("image_model_executed"),
            "model_assets_embedded": invalid_result.get("model_assets_embedded"),
            "pass": invalid_ok,
        },
        "copied_dir_png_audit": {
            "clean_copy_rc": clean_copy_proc.returncode,
            "clean_copy_status": clean_copy_report.get("status"),
            "clean_copy_audited": clean_copy_audited,
            "tamper_rc": tamper_proc.returncode,
            "tamper_status": tamper_copy_report.get("status"),
            "tamper_failed": (tamper_copy_report.get("summary") or {}).get("failed"),
            "tamper_reason": tamper_copy_failure.get("reason"),
            "tamper_expected_sha256": tamper_copy_failure.get("expected_sha256"),
            "tamper_actual_sha256": tamper_copy_failure.get("actual_sha256"),
            "tamper_resolved_path": tamper_copy_failure.get("resolved_path"),
            "tamper_audited": tamper_copy_audited,
            "missing_rc": missing_copy_proc.returncode,
            "missing_status": missing_copy_report.get("status"),
            "missing_failed": (missing_copy_report.get("summary") or {}).get("failed"),
            "missing_reason": missing_copy_failure.get("reason"),
            "other_paths_rc": other_proc.returncode,
            "other_paths_status": other_report.get("status"),
            "other_paths_audited": other_audited,
            "relative_rc": relative_proc.returncode,
            "relative_status": relative_report.get("status"),
            "relative_audited": relative_audited,
            "manifest_conflict_rc": conflict_proc.returncode,
            "manifest_conflict_status": conflict_report.get("status"),
            "manifest_conflict_reason": conflict_failure.get("reason"),
            "all_pass": copy_audit_ok,
        },
        "frozen_reuse": {
            "status": frozen_result.get("status"),
            "backend": frozen_result.get("backend"),
            "style_reused_from_frozen": frozen_result.get("style_reused_from_frozen"),
            "style_validation_status": frozen_result.get("style_validation_status"),
            "pass": frozen_ok,
        },
        "svg_checks_pass": svg_ok,
        "status_result": "pass" if ok else "fail",
    }


def run_hidden_risk_probes(work_root):
    series_reuse = run_series_reuse_probe(work_root)
    figure_count = run_figure_count_probe(work_root)
    dynamic_ids = run_dynamic_id_probe(work_root)
    style_provenance = run_style_provenance_probe(work_root)
    font_fallback = run_font_fallback_probe(work_root)
    model_retry = run_model_retry_probe(work_root)
    no_tool = run_no_tool_probe(work_root)
    model_gate = run_model_gate_probe(work_root)
    long_label = run_long_label_probe(work_root)
    style_validation = run_style_validation_probe(work_root)
    agent_tool = run_agent_tool_probe(work_root)
    model_asset = run_model_asset_probe(work_root)
    probes = {
        "series_reuse": series_reuse,
        "figure_count_5": figure_count,
        "dynamic_ids": dynamic_ids,
        "style_default_provenance": style_provenance,
        "font_fallback_chain": font_fallback,
        "model_object_count_retry": model_retry,
        "no_image_tool_fallback": no_tool,
        "model_gate_failures": model_gate,
        "long_label_stability": long_label,
        "style_validation_and_external_model": style_validation,
        "agent_tool_capability": agent_tool,
        "model_asset_embedding": model_asset,
    }
    statuses = [
        series_reuse["status"],
        figure_count["status_result"],
        dynamic_ids["status_result"],
        style_provenance["status_result"],
        font_fallback["status_result"],
        model_retry["status_result"],
        no_tool["status_result"],
        model_gate["status_result"],
        long_label["status_result"],
        style_validation["status_result"],
        agent_tool["status_result"],
        model_asset["status_result"],
    ]
    return {
        "probes": probes,
        "summary": {
            "probes": len(probes),
            "passed": sum(1 for status in statuses if status == "pass"),
            "status": "pass" if all(status == "pass" for status in statuses) else "fail",
        },
    }


def run_style_validation_probe(work_root):
    root = pathlib.Path(work_root) / "style_validation"
    root.mkdir(parents=True, exist_ok=True)
    case_path = SELFTEST_DIR / "cases" / "mock_2fig.json"
    vector_out = root / "vector_out"
    vector_record = _run_cli_case(case_path, vector_out)
    vector_result = vector_record["result"]
    consistency = json.loads((vector_out / "consistency_report.json").read_text(encoding="utf-8"))
    consistency_sv = consistency.get("style_validation") or {}
    vector_ok = (
        vector_record["exit_code"] == 0
        and vector_result.get("status") == "ok"
        and vector_result.get("style_validation_status") == "pass"
        and vector_result.get("validation_scope") == "vector_fallback"
        and vector_result.get("validation_backend") == "svg_vector"
        and vector_result.get("image_model_executed") is False
        and vector_result.get("model_backend_status") == "not_available"
        and consistency_sv.get("status") == "pass"
        and consistency_sv.get("scope") == "vector_fallback"
        and int(consistency_sv.get("checks_total") or 0) > 0
        and consistency_sv.get("checks_failed") == 0
        and bool(consistency_sv.get("layout_signatures"))
        and all(row.get("status") == "pass" for row in consistency_sv.get("layout_signatures") or [])
        and any((cat or {}).get("checks") for cat in (consistency_sv.get("categories") or {}).values())
    )
    model_dir = root / "external_model"
    model_dir.mkdir(parents=True, exist_ok=True)
    for svg in sorted((vector_out / "figures").glob("*.svg")):
        (model_dir / svg.name).write_bytes(svg.read_bytes())
    ext_out = root / "external_out"
    ext_result = run_case.run(str(case_path), str(ext_out), model_dir=str(model_dir))["result"]
    ext_manifest = json.loads((ext_out / "manifest.json").read_text(encoding="utf-8"))
    ext_ok = (
        ext_result.get("status") == "ok"
        and ext_result.get("backend") == "model"
        and ext_result.get("model_execution_kind") == "external_model_artifact"
        and ext_result.get("degradation_path") == "external_image_model_svg"
        and ext_result.get("validation_scope") == "external_model_artifact"
        and ext_result.get("validation_backend") == "svg_vector"
        and ext_result.get("image_model_executed") is False
        and ext_result.get("model_backend_status") == "external_artifact_accepted"
        and ext_result.get("style_validation_status") == "pass"
        and (ext_result.get("model_gate") or {}).get("status") == "pass"
        and ext_manifest.get("external_model_artifact") is True
    )
    # Invalid external artefact must be rejected with the existing vector fallback.
    bad_dir = root / "bad_model"
    bad_dir.mkdir(parents=True, exist_ok=True)
    for svg in sorted((vector_out / "figures").glob("*.svg")):
        (bad_dir / svg.name).write_bytes(svg.read_bytes())
    first_svg = sorted(bad_dir.glob("*.svg"))[0]
    first_svg.write_text(
        first_svg.read_text(encoding="utf-8").replace(
            "</svg>", '<rect x="0" y="0" width="1" height="1" fill="#123456"/></svg>'
        ),
        encoding="utf-8",
    )
    bad_out = root / "bad_out"
    bad_result = run_case.run(str(case_path), str(bad_out), model_dir=str(bad_dir))["result"]
    bad_ok = (
        bad_result.get("status") == "ok"
        and bad_result.get("backend") == "vector_fallback"
        and "external_model_output_" in str(bad_result.get("fallback_reason") or "")
        and any(str(item).startswith("external_model_output_rejected") for item in bad_result.get("limits") or [])
        and bad_result.get("style_validation_status") == "pass"
        and bad_result.get("validation_scope") == "vector_fallback"
    )
    # Tamper a rendered vector output: the same audit must report fail.
    tamper_out = root / "tamper_out"
    shutil.rmtree(tamper_out, ignore_errors=True)
    shutil.copytree(vector_out, tamper_out)
    # Relocate recorded absolute paths so the audit reads the tampered copy.
    for name in ("manifest.json", "result.json"):
        copied = tamper_out / name
        if copied.exists():
            copied.write_text(
                copied.read_text(encoding="utf-8").replace(str(vector_out), str(tamper_out)),
                encoding="utf-8",
            )
    tamper_svg = sorted((tamper_out / "figures").glob("*.svg"))[0]
    tamper_svg.write_text(
        tamper_svg.read_text(encoding="utf-8").replace("</svg>", '<rect x="0" y="0" width="1" height="1" fill="#123456"/></svg>'),
        encoding="utf-8",
    )
    tamper_report = style_check.check(
        str(case_path), str(tamper_out), report_path=str(root / "tamper_diff_report.json")
    )
    tamper_ok = (
        tamper_report.get("status") == "fail"
        and (tamper_report.get("style_validation") or {}).get("status") == "fail"
        and int((tamper_report.get("style_validation") or {}).get("checks_failed") or 0) > 0
    )
    ok = vector_ok and ext_ok and bad_ok and tamper_ok
    return {
        "vector_fallback": {
            "status": vector_result.get("status"),
            "style_validation_status": vector_result.get("style_validation_status"),
            "validation_scope": vector_result.get("validation_scope"),
            "validation_backend": vector_result.get("validation_backend"),
            "image_model_executed": vector_result.get("image_model_executed"),
            "model_backend_status": vector_result.get("model_backend_status"),
            "consistency_checks_total": consistency_sv.get("checks_total"),
            "consistency_checks_failed": consistency_sv.get("checks_failed"),
            "categories": sorted((consistency_sv.get("categories") or {}).keys()),
            "pass": vector_ok,
        },
        "external_model_artifact": {
            "status": ext_result.get("status"),
            "backend": ext_result.get("backend"),
            "model_execution_kind": ext_result.get("model_execution_kind"),
            "validation_scope": ext_result.get("validation_scope"),
            "style_validation_status": ext_result.get("style_validation_status"),
            "image_model_executed": ext_result.get("image_model_executed"),
            "model_backend_status": ext_result.get("model_backend_status"),
            "pass": ext_ok,
        },
        "invalid_artifact_fallback": {
            "backend": bad_result.get("backend"),
            "fallback_reason": bad_result.get("fallback_reason"),
            "style_validation_status": bad_result.get("style_validation_status"),
            "pass": bad_ok,
        },
        "tampered_vector_reports_fail": {
            "status": tamper_report.get("status"),
            "style_validation_status": (tamper_report.get("style_validation") or {}).get("status"),
            "failed_checks": (tamper_report.get("style_validation") or {}).get("checks_failed"),
            "pass": tamper_ok,
        },
        "status_result": "pass" if ok else "fail",
    }


def build_reconciliation(report):
    files = sorted(path for path in PACKAGE_ROOT.rglob("*") if path.is_file())
    total_bytes = sum(path.stat().st_size for path in files)
    binary = 0
    for path in files:
        try:
            head = path.read_bytes()[:4096]
        except OSError:
            continue
        if b"\x00" in head:
            binary += 1
    submission = PACKAGE_ROOT / "SUBMISSION.md"
    text = submission.read_text(encoding="utf-8") if submission.is_file() else ""
    runs_claim = re.search(r"(\d+)\s*次运行", text)
    cases_claim = re.search(r"(\d+)\s*(?:个\s*mock\s*)?案例", text)
    file_claim = re.search(r"对账口径[^\n]*?(\d+)\s*文件\s*/\s*([\d,]+)\s*字节", text)
    measured = {
        "files": len(files),
        "bytes": total_bytes,
        "text_files": len(files) - binary,
        "binary_files": binary,
        "scope": "all files in package",
    }
    claims = {
        "runs": int(runs_claim.group(1)) if runs_claim else None,
        "cases": int(cases_claim.group(1)) if cases_claim else None,
        "deterministic": "deterministic=true" in text or "deterministic: true" in text,
        "files": int(file_claim.group(1)) if file_claim else None,
        "bytes": int(file_claim.group(2).replace(",", "")) if file_claim else None,
    }
    summary = report["summary"]
    checks = {
        "runs": claims["runs"] == summary["runs"],
        "cases": claims["cases"] == summary["cases"],
        "deterministic": (not claims["deterministic"]) or summary["deterministic"],
        "files": claims["files"] == measured["files"],
        "bytes": claims["bytes"] == measured["bytes"],
    }
    match = all(checks.values())
    return {
        "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "measured": measured,
        "submission_claims": claims,
        "checks": checks,
        "match": match,
        "package_match": match,
        "selftest_claims": {
            "cases": summary["cases"],
            "runs": summary["runs"],
            "deterministic": summary["deterministic"],
            "failure_cases": summary["failure_cases"],
            "failure_cases_passed": summary["failure_cases_passed"],
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the package self test")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    report_path = pathlib.Path(args.report).resolve()
    package_root = PACKAGE_ROOT.resolve()
    if report_path == package_root or package_root in report_path.parents:
        parser.error("--report must point outside the package so the submission is not rewritten: %s" % report_path)
    args.report = str(report_path)

    work_root = pathlib.Path(tempfile.mkdtemp(prefix="figure-series-style_selftest_"))
    try:
        positive = []
        for name in POSITIVE_CASES:
            case_path = SELFTEST_DIR / "cases" / name
            positive.append(run_positive(case_path, work_root / case_path.stem, args.runs))

        negative = []
        for name, fragment in NEGATIVE_CASES:
            negative.append(run_negative(SELFTEST_DIR / "cases" / "negative" / name, fragment, work_root))

        failure_cases = run_failure_cases(work_root)
        asset_variation = run_asset_variation_probe(work_root)
        example_suite = run_example_suite(work_root)
        hidden_risk_probes = run_hidden_risk_probes(work_root)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    status = "pass"
    if (
        any(entry["status"] == "fail" for entry in positive)
        or any(entry["status"] == "fail" for entry in negative)
        or any(entry["status"] == "fail" for entry in failure_cases)
        or asset_variation["status"] == "fail"
        or example_suite["status"] == "fail"
        or hidden_risk_probes["summary"]["status"] == "fail"
    ):
        status = "fail"

    report = {
        "package": "figure-series-style",
        "runs_per_case": args.runs,
        "positive_cases": positive,
        "negative_cases": negative,
        "failure_cases": failure_cases,
        "asset_variation": asset_variation,
        "example_suite": example_suite,
        "hidden_risk_probes": hidden_risk_probes,
        "summary": {
            "cases": len(positive),
            "runs": len(positive) * args.runs,
            "deterministic": all(entry["deterministic"] for entry in positive),
            "failure_cases": len(failure_cases),
            "failure_cases_passed": sum(1 for entry in failure_cases if entry["status"] == "pass"),
            "asset_variation": asset_variation["status"],
            "examples": len(example_suite["cases"]),
            "examples_passed": sum(1 for entry in example_suite["cases"] if entry["status"] == "pass"),
            "hidden_risk_probes": hidden_risk_probes["summary"]["probes"],
            "hidden_risk_probes_passed": hidden_risk_probes["summary"]["passed"],
            "status": status,
        },
    }
    reconciliation = build_reconciliation(report)
    report["reconciliation"] = reconciliation
    if not reconciliation["match"]:
        status = "fail"
        report["summary"]["status"] = "fail"
    spec.write_json(args.report, report)
    print(
        json.dumps(
            {
                "summary": report["summary"],
                "cases": [
                    {"case_id": entry["case_id"], "status": entry["status"], "deterministic": entry["deterministic"]}
                    for entry in positive
                ],
                "negative": [{"case": entry["case"], "status": entry["status"]} for entry in negative],
                "failure_cases": [{"case": entry["case"], "status": entry["status"]} for entry in failure_cases],
                "asset_variation": asset_variation,
                "example_suite": [{"case_id": entry["case_id"], "figures": entry["figures"], "status": entry["status"]} for entry in example_suite["cases"]],
                "hidden_risk_probes": {
                    "summary": hidden_risk_probes["summary"],
                    "series_reuse": hidden_risk_probes["probes"]["series_reuse"]["status"],
                    "figure_count_5": hidden_risk_probes["probes"]["figure_count_5"]["status_result"],
                    "dynamic_ids": hidden_risk_probes["probes"]["dynamic_ids"]["status_result"],
                    "style_default_provenance": hidden_risk_probes["probes"]["style_default_provenance"]["status_result"],
                    "font_fallback_chain": hidden_risk_probes["probes"]["font_fallback_chain"]["status_result"],
                    "model_object_count_retry": hidden_risk_probes["probes"]["model_object_count_retry"]["status_result"],
                    "no_image_tool_fallback": hidden_risk_probes["probes"]["no_image_tool_fallback"]["status_result"],
                    "style_validation_and_external_model": hidden_risk_probes["probes"]["style_validation_and_external_model"]["status_result"],
                    "agent_tool_capability": hidden_risk_probes["probes"]["agent_tool_capability"]["status_result"],
                    "model_asset_embedding": hidden_risk_probes["probes"]["model_asset_embedding"]["status_result"],
                },
                "reconciliation": report["reconciliation"],
                "report": args.report,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if status == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())