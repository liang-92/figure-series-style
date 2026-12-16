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
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

SELFTEST_DIR = pathlib.Path(__file__).resolve().parent
PACKAGE_ROOT = SELFTEST_DIR.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT))

REPORT_ROOT = pathlib.Path(tempfile.gettempdir()) / "figure-series-style_selftest"
DEFAULT_REPORT = REPORT_ROOT / "test_report.json"

import render_series  # noqa: E402
import run_case  # noqa: E402
from lib import spec  # noqa: E402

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


def run_failure_case(name, payload, expected_fragment, files=None, work_root=None):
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
    observed = " ".join(
        [
            str(result.get("status_detail", "")),
            " ".join(str(item) for item in result.get("failures") or []),
            completed.stdout,
            completed.stderr,
        ]
    )
    matched = expected_fragment in observed and result.get("status") == "fail"
    record = {
        "case": name,
        "command": " ".join(command),
        "exit_code": completed.returncode,
        "expected": expected_fragment,
        "observed": observed.strip()[-1200:],
        "result_status": result.get("status"),
        "result_failures": result.get("failures"),
        "result_path": str(result_path) if result_path.is_file() else None,
        "status": "pass" if matched else "fail",
    }
    shutil.rmtree(root, ignore_errors=True)
    return record


def run_failure_cases(work_root):
    missing = {
        "case_id": "g01-failure-missing-figure",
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
        "g01-failure-columns",
        ["treatment", "response"],
        ["treatment", "value"],
        {"response": "a.u."},
        {"value": "a.u."},
    )
    units = _base_failure_case(
        "g01-failure-units",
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
    extra["case_id"] = "g01-asset-extra"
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
    missing["case_id"] = "g01-asset-missing"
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
        missing_status == "fail"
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
                "contract": payload["contract"]["status"],
                "dimensions": {name: value["status"] for name, value in result["dimensions"].items()},
                "failures": result.get("failures") or [],
                "status": "pass"
                if payload["contract"]["status"] == "pass"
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
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    status = "pass"
    if (
        any(entry["status"] == "fail" for entry in positive)
        or any(entry["status"] == "fail" for entry in negative)
        or any(entry["status"] == "fail" for entry in failure_cases)
        or asset_variation["status"] == "fail"
        or example_suite["status"] == "fail"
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
        "summary": {
            "cases": len(positive),
            "runs": len(positive) * args.runs,
            "deterministic": all(entry["deterministic"] for entry in positive),
            "failure_cases": len(failure_cases),
            "failure_cases_passed": sum(1 for entry in failure_cases if entry["status"] == "pass"),
            "asset_variation": asset_variation["status"],
            "examples": len(example_suite["cases"]),
            "examples_passed": sum(1 for entry in example_suite["cases"] if entry["status"] == "pass"),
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