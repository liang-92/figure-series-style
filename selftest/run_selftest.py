#!/usr/bin/env python3
"""Self test: three mock cases x three runs, plus the negative fixtures.

Each run executes the real pipeline (freeze -> render -> style_check ->
result.json -> contract_guard) inside selftest/.runs/, then the directory is
removed so the package stays inside the 50-file / 2 MB budget.  What is kept is
selftest/reports/test_report.json with the per-run verdicts and the SVG hashes
that prove the render is reproducible.

Usage:
    python selftest/run_selftest.py [--runs 3] [--report selftest/reports/test_report.json]

Exit codes:
    0  all runs passed and every negative fixture failed for the expected reason
    1  at least one run or fixture behaved unexpectedly
"""

import argparse
import json
import pathlib
import shutil
import sys

SELFTEST_DIR = pathlib.Path(__file__).resolve().parent
PACKAGE_ROOT = SELFTEST_DIR.parent
sys.path.insert(0, str(PACKAGE_ROOT))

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


def run_negative(case_path, expected_fragment):
    try:
        render_series.render(str(case_path), str(SELFTEST_DIR / ".runs" / "_neg"))
    except spec.SpecError as exc:
        matched = expected_fragment in str(exc)
        return {
            "case": case_path.name,
            "expected": expected_fragment,
            "raised": str(exc),
            "status": "pass" if matched else "fail",
        }
    finally:
        shutil.rmtree(SELFTEST_DIR / ".runs" / "_neg", ignore_errors=True)
    return {
        "case": case_path.name,
        "expected": expected_fragment,
        "raised": "no error",
        "status": "fail",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the package self test")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--report", default=str(SELFTEST_DIR / "reports" / "test_report.json"))
    args = parser.parse_args(argv)

    work_root = SELFTEST_DIR / ".runs"
    shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)

    positive = []
    for name in POSITIVE_CASES:
        case_path = SELFTEST_DIR / "cases" / name
        positive.append(run_positive(case_path, work_root / case_path.stem, args.runs))

    negative = []
    for name, fragment in NEGATIVE_CASES:
        negative.append(run_negative(SELFTEST_DIR / "cases" / "negative" / name, fragment))

    shutil.rmtree(work_root, ignore_errors=True)

    status = "pass"
    if any(entry["status"] == "fail" for entry in positive) or any(entry["status"] == "fail" for entry in negative):
        status = "fail"

    report = {
        "package": "figure-series-style",
        "runs_per_case": args.runs,
        "positive_cases": positive,
        "negative_cases": negative,
        "summary": {
            "cases": len(positive),
            "runs": len(positive) * args.runs,
            "deterministic": all(entry["deterministic"] for entry in positive),
            "status": status,
        },
    }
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
                "report": args.report,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if status == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())