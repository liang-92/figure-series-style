#!/usr/bin/env python3
"""Real-font measurement audit.

Two numbers matter for the width contract:

1. how wrong the table estimate can get, which is where `text_width_safety`
   comes from -- we measure the worst real/table ratio over a corpus of awkward
   glyphs instead of picking 1.14 by taste;
2. how much room is actually left inside a node box once the label is measured
   with the real font, per case, so "fits" is a number and not an opinion.

Usage:
    python selftest/run_font_metrics.py [--report <path outside package>]
"""

import argparse
import json
import pathlib
import sys
import tempfile

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE_ROOT))

DEFAULT_REPORT = pathlib.Path(tempfile.gettempdir()) / "figure-series-style_selftest" / "font_metrics_report.json"

from lib import spec, textmetrics  # noqa: E402

WORST_GLYPHS = [
    "W",
    "M",
    "WWWW",
    "MMMM",
    "AVATAR",
    "中文全角字符测试",
    "10^{6}",
    "1×10^{6} 个细胞/mL",
    "37 °C",
    "± SD",
    "pH 7.4",
    "μL·min^{-1}",
    "（含，标点。）",
    "Tumour-infiltrating CD8+ T",
]

CASES = [
    "selftest/cases/mock_2fig.json",
    "selftest/cases/mock_4fig.json",
    "selftest/cases/mock_long_label.json",
]


def measure_corpus():
    rows = []
    ratios = []
    for text in WORST_GLYPHS:
        size = 13.33
        table = textmetrics.table_width(text, size)
        real = textmetrics.text_width(text, size, 1.0)
        ratio = round(real / table, 4) if table else 0.0
        ratios.append(ratio)
        rows.append({"text": text, "table_px": table, "real_px": real, "ratio": ratio})
    return rows, ratios


def case_margins(case_path):
    case = spec.load_case(case_path)
    style = spec.resolve_style(case)
    from lib import layout_engine

    symbol_by_object = {entry["object_id"]: entry["symbol"] for entry in spec.build_asset_map(case, spec.load_symbols())["entries"]}
    rows = []
    for figure in case["figures"]:
        plan = layout_engine.build_figure(figure, case, style, symbol_by_object)
        for node_id, node in plan["metrics"]["nodes"].items():
            lines = node["lines"]
            widest = max(textmetrics.text_width(line, node["font_size_px"], style["text_width_safety"]) for line in lines)
            rows.append(
                {
                    "case": case["case_id"],
                    "figure": figure["figure_id"],
                    "node": node_id,
                    "box_w": node["box"]["w"],
                    "label_w": round(widest, 2),
                    "margin_px": round(node["box"]["w"] - widest, 2),
                    "margin_ratio": round((node["box"]["w"] - widest) / node["box"]["w"], 3),
                }
            )
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure the width table against a real font")
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    spec.resolve_style(spec.load_case(PACKAGE_ROOT / CASES[0]))
    backend = textmetrics.describe()
    rows, ratios = measure_corpus()
    margins = []
    for case in CASES:
        margins.extend(case_margins(PACKAGE_ROOT / case))

    worst_ratio = max(ratios)
    tightest = min(margins, key=lambda row: row["margin_ratio"])
    configured = 1.0
    report = {
        "backend": backend,
        "glyphs": rows,
        "max_real_over_table": worst_ratio,
        "mean_real_over_table": round(sum(ratios) / len(ratios), 4),
        "coefficient_used": configured,
        "coefficient_basis": (
            "real font: FreeType advance, safety=1.0; no font: per-character worst-width "
            "table summed character by character, no global multiplier"
        ),
        "fallback_per_char_table": True,
        "coefficient_sufficient": configured >= worst_ratio,
        "margins": margins,
        "tightest": tightest,
        "min_margin_px": min(row["margin_px"] for row in margins),
        "min_margin_ratio": min(row["margin_ratio"] for row in margins),
    }
    report_path = pathlib.Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("backend:", backend["backend"])
    print("%-30s %8s %8s %6s" % ("text", "table", "real", "ratio"))
    for row in rows:
        print("%-30s %8.2f %8.2f %6.3f" % (row["text"], row["table_px"], row["real_px"], row["ratio"]))
    print("max real/table = %.3f, mean = %.3f" % (worst_ratio, report["mean_real_over_table"]))
    print("tightest node margin: %s" % json.dumps(tightest, ensure_ascii=False))
    print("min margin over %d node/label pairs: %.2f px (%.3f of box width)" % (len(margins), report["min_margin_px"], report["min_margin_ratio"]))
    print("report:", report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())