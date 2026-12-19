#!/usr/bin/env python3
"""Package compliance scanner: six checks, one report.

1. file count          <= 50 UTF-8 text files
2. per-file size       <= 500 KB
3. total size          <= 2 MB
4. binary / base64     no non-text file, no embedded base64 blob
5. symlinks            none
6. credentials         no api keys, tokens or private keys
7. frontmatter         SKILL.md has exactly name + description, <= 7500 bytes

Usage:
    python compliance_check.py --package . [--report reports/compliance_report.json]

Exit codes:
    0  compliant
    1  violation found
"""

import argparse
import json
import pathlib
import re
import sys

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
MAX_SKILL_BYTES = 7500
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip", ".gz", ".pyc", ".so", ".dll", ".bin"}

# Credential patterns are assembled from fragments so that this scanner does not
# match its own source text when it scans the package directory.
CREDENTIAL_PATTERNS = [
    re.compile(r"sk-" + r"[A-Za-z0-9]{16,}"),
    re.compile(r"api[_-]?" + r"key\s*[:=]\s*['\"]?[A-Za-z0-9]{12,}", re.IGNORECASE),
    re.compile(r"secret\s*[:=]\s*['\"]?[A-Za-z0-9]{12,}", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*" + r"PRIVATE KEY-----"),
    re.compile(r"pass" + r"word\s*[:=]\s*['\"]?[^\s'\"]{6,}", re.IGNORECASE),
]
BASE64_HINT = re.compile(r"^[A-Za-z0-9+/]{180,}={0,2}$", re.MULTILINE)


def scan(root):
    root = pathlib.Path(root).resolve()
    files = sorted(path for path in root.rglob("*") if path.is_file())
    report = {
        "package": str(root),
        "checks": [],
        "counts": {},
        "status": "pass",
    }

    def add(name, status, detail):
        report["checks"].append({"name": name, "status": status, "detail": detail})

    report["counts"]["files"] = len(files)
    add("file_count", "pass" if len(files) <= MAX_FILES else "fail", {"files": len(files), "limit": MAX_FILES})

    oversize = []
    total = 0
    for path in files:
        size = path.stat().st_size
        total += size
        if size > MAX_FILE_BYTES:
            oversize.append({"file": str(path.relative_to(root)), "bytes": size})
    report["counts"]["total_bytes"] = total
    add(
        "file_size",
        "pass" if not oversize else "fail",
        {"oversize": oversize, "limit_bytes": MAX_FILE_BYTES},
    )
    add(
        "total_size",
        "pass" if total <= MAX_TOTAL_BYTES else "fail",
        {"total_bytes": total, "limit_bytes": MAX_TOTAL_BYTES},
    )

    binaries = []
    undecodable = []
    base64_blobs = []
    for path in files:
        relative = str(path.relative_to(root))
        if path.suffix.lower() in BINARY_SUFFIXES:
            binaries.append(relative)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            undecodable.append(relative)
            continue
        if BASE64_HINT.search(text):
            base64_blobs.append(relative)
    add("binary_files", "pass" if not binaries and not undecodable else "fail", {"binary": binaries, "non_utf8": undecodable})
    add("base64_blobs", "pass" if not base64_blobs else "fail", {"files": base64_blobs})

    symlinks = [str(path) for path in root.rglob("*") if path.is_symlink()]
    add("symlinks", "pass" if not symlinks else "fail", {"symlinks": symlinks})

    credential_hits = []
    for path in files:
        relative = str(path.relative_to(root))
        if path.suffix.lower() not in {".py", ".md", ".json", ".yaml", ".yml", ".txt", ".toml", ".cfg"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for pattern in CREDENTIAL_PATTERNS:
            if pattern.search(text):
                credential_hits.append({"file": relative, "pattern": pattern.pattern[:24]})
                break
    add("credentials", "pass" if not credential_hits else "fail", {"hits": credential_hits})

    skill = root / "SKILL.md"
    if not skill.exists():
        add("frontmatter", "fail", {"problem": "SKILL.md missing"})
    else:
        text = skill.read_text(encoding="utf-8")
        problems = []
        if not text.startswith("---\n"):
            problems.append("frontmatter_must_start_file")
        else:
            end = text.find("\n---", 4)
            if end < 0:
                problems.append("frontmatter_not_closed")
                keys = []
            else:
                block = text[4:end]
                keys = [line.split(":", 1)[0].strip() for line in block.splitlines() if ":" in line and not line.startswith(" ")]
        if keys and sorted(keys) != ["description", "name"]:
            problems.append("frontmatter_keys_must_be_name_and_description:%s" % keys)
        size = skill.stat().st_size
        if size > MAX_SKILL_BYTES:
            problems.append("skill_md_too_large:%d" % size)
        add("frontmatter", "pass" if not problems else "fail", {"problems": problems, "bytes": size})

    report["status"] = "pass" if all(check["status"] == "pass" for check in report["checks"]) else "fail"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan a skill package against the platform limits")
    parser.add_argument("--package", default=".")
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)

    report = scan(args.package)
    if args.report:
        path = pathlib.Path(args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "counts": report["counts"],
                      "failed": [check["name"] for check in report["checks"] if check["status"] == "fail"]},
                     ensure_ascii=False, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())