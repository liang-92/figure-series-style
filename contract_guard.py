#!/usr/bin/env python3
"""Contract guard: validate result.json against output_contract before shipping.

The platform rejects an incomplete result.json outright, so this runs before any
cosmetic judgement.  Missing or mistyped fields exit non-zero.

Usage:
    python contract_guard.py --case case.json --result out/result.json
    python contract_guard.py --case case.json --result out/result.json --json
    python contract_guard.py --emit-contract

Exit codes:
    0  result.json satisfies the contract
    2  contract violation (list printed as JSON)
    3  result.json or case.json unreadable
"""

import argparse
import json
import pathlib
import sys

DEFAULT_CONTRACT = {
    "case_id": "string",
    "figures": "list",
    "dimensions": {
        "objects_and_assets": "object",
        "style_consistency": "object",
        "structure_preserved": "object",
        "delivery_compliance": "object",
    },
    "limits": "list",
}

TYPE_MAP = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "list": list,
    "object": dict,
    "any": object,
}


def _is_path_descriptor(value):
    return isinstance(value, dict) and value.get("type") == "path" and value.get("value")


def load_contract(case):
    contract = case.get("output_contract") or {}
    fields = contract.get("required_fields") or contract.get("fields")
    if fields:
        return fields, "case_json"
    descriptors = {
        key: value
        for key, value in contract.items()
        if _is_path_descriptor(value) or isinstance(value, dict)
    }
    if descriptors:
        return descriptors, "case_json_descriptors"
    return DEFAULT_CONTRACT, "package_default"


def validate(value, schema, path, errors, allow_extra=True):
    if isinstance(schema, dict):
        if not isinstance(value, dict):
            errors.append({"path": path, "problem": "expected object", "actual_type": type(value).__name__})
            return
        for key, sub_schema in schema.items():
            if key not in value:
                errors.append({"path": "%s.%s" % (path, key), "problem": "missing field"})
                continue
            validate(value[key], sub_schema, "%s.%s" % (path, key), errors, allow_extra)
        return
    if isinstance(schema, list):
        if not isinstance(value, list):
            errors.append({"path": path, "problem": "expected list", "actual_type": type(value).__name__})
            return
        item_schema = schema[0] if schema else "any"
        for index, item in enumerate(value):
            validate(item, item_schema, "%s[%d]" % (path, index), errors, allow_extra)
        return
    expected = TYPE_MAP.get(str(schema))
    if expected is None:
        return
    if expected is bool:
        if not isinstance(value, bool):
            errors.append({"path": path, "problem": "expected boolean", "actual_type": type(value).__name__})
        return
    if expected is int and isinstance(value, bool):
        errors.append({"path": path, "problem": "expected integer", "actual_type": "boolean"})
        return
    if not isinstance(value, expected):
        errors.append(
            {
                "path": path,
                "problem": "expected %s" % schema,
                "actual_type": type(value).__name__,
            }
        )


def check(case_path, result_path, expected_case_id=None):
    case = json.loads(pathlib.Path(case_path).read_text(encoding="utf-8"))
    case_id_expected = expected_case_id if expected_case_id else case.get("case_id")
    result_file = pathlib.Path(result_path)
    if not result_file.exists():
        return {
            "status": "fail",
            "contract_source": "n/a",
            "errors": [{"path": "<file>", "problem": "result.json missing: %s" % result_file}],
        }
    result = json.loads(result_file.read_text(encoding="utf-8"))
    schema, source = load_contract(case)
    errors = []
    if source == "case_json_descriptors":
        for field in ("case_id", "figures", "dimensions", "limits"):
            if field not in result:
                errors.append({"path": "result.%s" % field, "problem": "missing field"})
        artefacts = result.get("artefacts") or {}
        for key, descriptor in schema.items():
            if not _is_path_descriptor(descriptor) or not descriptor.get("required"):
                continue
            target = descriptor.get("value")
            if key in artefacts:
                target = artefacts[key]
            if not (result_file.parent / target).is_file():
                errors.append(
                    {
                        "path": "output.%s" % key,
                        "problem": "required output file missing",
                        "expected": descriptor.get("value"),
                    }
                )
    else:
        validate(result, schema, "result", errors)

    if "case_id" in result and case_id_expected and result["case_id"] != case_id_expected:
        errors.append(
            {
                "path": "result.case_id",
                "problem": "case_id mismatch",
                "expected": case_id_expected,
                "actual": result["case_id"],
            }
        )
    return {
        "status": "pass" if not errors else "fail",
        "contract_source": source,
        "errors": errors,
        "checked_fields": sorted(schema.keys()) if isinstance(schema, dict) else [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate result.json against output_contract")
    parser.add_argument("--case", required=False)
    parser.add_argument("--result", required=False)
    parser.add_argument("--json", action="store_true", help="machine readable output only")
    parser.add_argument("--emit-contract", action="store_true")
    parser.add_argument("--case-id", default=None, help="expected case_id when it differs from case.json")
    args = parser.parse_args(argv)

    if args.emit_contract:
        print(json.dumps(DEFAULT_CONTRACT, ensure_ascii=False, indent=2))
        return 0
    if not args.case or not args.result:
        parser.error("--case and --result are required unless --emit-contract is used")

    try:
        report = check(args.case, args.result, expected_case_id=args.case_id)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 3

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if report["status"] == "pass":
            print("contract_guard: pass (%s), fields=%s" % (report["contract_source"], report["checked_fields"]))
        else:
            print("contract_guard: FAIL")
            for error in report["errors"]:
                print("  %s: %s" % (error.get("path"), error.get("problem")))
    return 0 if report["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())