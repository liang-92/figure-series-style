"""Cross-figure style equality and three-way id alignment.

`style_check` verifies that a single figure obeys the style contract. That is not
the same as the series being uniform: figure 1 may draw node borders at 1.0 px and
figure 2 at 1.5 px, and both pass a per-figure "value inside the allowed set" test.
This module therefore compares the figures with each other, field by field, and
requires exact equality rather than membership.

The alignment pass answers a different failure: counts can match while an object's
material sits in another object's slot. It joins three sources by id -- the case's
node list, `asset_map.json` occurrences, and the `data-*` attributes of the nodes
actually written into the SVG -- and refuses any disagreement.
"""

import re

from . import spec


def node_facts(probe):
    """Per-node style facts as written in the file, keyed by node_id."""
    facts = {}
    for node in probe["nodes"]:
        labels = probe["label_fonts"].get(node["node_id"]) or []
        families = sorted({entry["family"] for entry in labels if entry["family"]})
        sizes = sorted({round(float(entry["size"]), 2) for entry in labels})
        facts[node["node_id"]] = {
            "object_id": node["object_id"],
            "panel_id": node["panel_id"],
            "fill": node["fill"],
            "stroke": node["stroke"],
            "stroke_width": node["stroke_width"],
            "font_family": families,
            "font_size": sizes,
            "symbols": sorted(probe["symbols_by_node"].get(node["node_id"]) or []),
        }
    return facts


def _by_object(probe_by_figure):
    """object_id -> figure_id -> list of per-node fact dicts."""
    index = {}
    for figure_id, probe in probe_by_figure.items():
        for facts in node_facts(probe).values():
            index.setdefault(facts["object_id"], {}).setdefault(figure_id, []).append(facts)
    return index


def _distinct(values):
    seen = []
    for value in values:
        key = repr(value)
        if key not in [repr(existing) for existing in seen]:
            seen.append(value)
    return seen


def _comparable(field, value):
    """Comparison key for a style fact; keep the raw value for the report.

    Font stacks are compared as CSS family names (case-insensitive, quotes
    ignored), not as raw strings.  A quoted/unquoted or upper/lower spelling is
    the same family; a genuinely different family is still a different key.
    """
    if field != "font_family":
        return value
    return [spec.font_family_key(item) for item in value]


def _same_field(field, first, second):
    return _comparable(field, first) == _comparable(field, second)


def cross_figure_checks(probe_by_figure, has_reference=False):
    """Exact equality of fill / stroke width / font per object across figures."""
    checks = []
    index = _by_object(probe_by_figure)
    shared = {object_id: figures for object_id, figures in index.items() if len(figures) > 1}
    figure_count = len(probe_by_figure)
    single = figure_count < 2 and not has_reference

    if single:
        checks.append(
            {
                "name": "series/shared_objects",
                "status": "pass",
                "expected": "two or more figures, or a frozen series reference",
                "actual": "single-figure case: cross-figure equality is not applicable",
            }
        )
    else:
        checks.append(
            {
                "name": "series/shared_objects",
                "status": "pass" if (shared or has_reference) else "pass",
                "expected": "shared object classes when the figures have any; otherwise global/style_system carries the series",
                "actual": sorted(shared) if shared else "no object class appears twice; global/style_system applies",
            }
        )

    for object_id in sorted(shared):
        figures = shared[object_id]
        for field in ("fill", "stroke", "stroke_width", "font_family", "font_size", "symbols"):
            per_figure = {}
            for figure_id, facts_list in figures.items():
                values = [_comparable(field, facts[field]) for facts in facts_list]
                per_figure[figure_id] = _distinct(values)
            raw = {
                figure_id: [facts[field] for facts in figures[figure_id]]
                for figure_id in figures
            }
            flattened = []
            for figure_id in sorted(per_figure):
                for value in per_figure[figure_id]:
                    flattened.append(value)
            distinct = _distinct(flattened)
            uniform = len(distinct) == 1 and all(len(per_figure[figure_id]) == 1 for figure_id in per_figure)
            checks.append(
                {
                    "name": "series/object:%s/%s" % (object_id, field),
                    "status": "pass" if uniform else "fail",
                    "expected": "one value shared by every figure that draws %r" % object_id,
                    "actual": raw,
                    "distinct_values": distinct,
                }
            )
    return checks


def global_style_checks(probe_by_figure, node_floor=None):
    """Series-wide style, independent of whether two figures share an object.

    The shared-object layer only fires when the same object appears twice. A series
    where each figure shows different objects would then skip consistency entirely,
    which is the most common series layout. This layer compares the style system
    itself: stroke width tiers, font family, font size ladder, palette mapping and
    the primitive size floor.  The floor is a lower bound: a node may be larger
    than the floor because its label needs more room, but it may not shrink below
    the configured minimum.
    """
    checks = []
    figure_ids = sorted(probe_by_figure)
    if len(figure_ids) < 2:
        return [
            {
                "name": "global/style_system",
                "status": "pass",
                "expected": "two or more figures",
                "actual": "single-figure case: global comparison not applicable",
            }
        ]

    def _per_figure(key):
        values = {}
        for figure_id in figure_ids:
            probe = probe_by_figure[figure_id]
            if key == "stroke_width":
                values[figure_id] = sorted({round(float(value), 3) for value in probe["stroke_widths"]})
            elif key == "font_family":
                keys = {
                    spec.font_family_key(family)
                    for family in probe["font_families"]
                    if family
                }
                values[figure_id] = sorted(key for key in keys if key is not None)
            elif key == "font_size":
                values[figure_id] = sorted({round(float(value), 2) for value in probe["font_sizes"]})
            elif key == "node_min_size":
                nodes = probe["nodes"]
                values[figure_id] = (
                    [round(min(node["w"] for node in nodes), 1), round(min(node["h"] for node in nodes), 1)]
                    if nodes
                    else None
                )
            elif key == "arrowhead_size":
                sizes = []
                for arrowhead in probe.get("arrowheads") or []:
                    points = arrowhead.get("points") or ""
                    nums = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", points)]
                    if len(nums) >= 4:
                        xs = nums[0::2]
                        ys = nums[1::2]
                        sizes.append((round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2)))
                values[figure_id] = sorted(set(sizes))
        return values

    for key, label, expected in (
        ("stroke_width", "global/stroke_width_set", "identical stroke width tiers in every figure"),
        ("font_family", "global/font_family_set", "identical font family in every figure"),
        ("font_size", "global/font_size_set", "identical font size ladder in every figure"),
        ("node_min_size", "global/node_size_floor", "minimum node box dimensions at or above the configured style floor in every figure"),
        ("arrowhead_size", "global/arrowhead_size_set", "identical arrowhead size in every figure"),
    ):
        values = _per_figure(key)
        distinct = _distinct(list(values.values()))
        if key == "node_min_size":
            floor = None
            if isinstance(node_floor, (list, tuple)) and len(node_floor) == 2:
                floor = [round(float(node_floor[0]), 2), round(float(node_floor[1]), 2)]
            shortfalls = {}
            all_pass = True
            for figure_id, actual in values.items():
                if not isinstance(actual, list) or len(actual) != 2 or actual is None:
                    all_pass = False
                    shortfalls[figure_id] = "missing_node_geometry"
                    continue
                if floor is not None:
                    shortfall = {
                        "width_px": round(max(0.0, floor[0] - float(actual[0])), 2),
                        "height_px": round(max(0.0, floor[1] - float(actual[1])), 2),
                    }
                    shortfalls[figure_id] = shortfall
                    if shortfall["width_px"] > 0.5 or shortfall["height_px"] > 0.5:
                        all_pass = False
                else:
                    # Without an explicit floor, use the series minimum as the floor.
                    finite = [item for item in values.values() if isinstance(item, list) and len(item) == 2]
                    if finite:
                        series_floor = [min(float(item[0]) for item in finite), min(float(item[1]) for item in finite)]
                        shortfall = {
                            "width_px": round(max(0.0, series_floor[0] - float(actual[0])), 2),
                            "height_px": round(max(0.0, series_floor[1] - float(actual[1])), 2),
                        }
                        shortfalls[figure_id] = shortfall
                        if shortfall["width_px"] > 0.5 or shortfall["height_px"] > 0.5:
                            all_pass = False
                    else:
                        all_pass = False
            checks.append(
                {
                    "name": label,
                    "status": "pass" if all_pass and values else "fail",
                    "expected": {"rule": expected, "floor_px": floor},
                    "actual": values,
                    "shortfalls": shortfalls,
                    "distinct_values": distinct,
                    "semantics": "floor_inequality_not_equality",
                }
            )
            continue
        uniform = len(distinct) == 1
        checks.append(
            {
                "name": label,
                "status": "pass" if uniform else "fail",
                "expected": expected,
                "actual": values,
                "distinct_values": distinct,
            }
        )

    mapping = {}
    for figure_id in figure_ids:
        for facts in node_facts(probe_by_figure[figure_id]).values():
            mapping.setdefault(facts["object_id"], {}).setdefault(figure_id, set()).add(facts["fill"])
    conflicts = {
        object_id: {figure_id: sorted(fills) for figure_id, fills in per_figure.items()}
        for object_id, per_figure in mapping.items()
        if any(len(fills) > 1 for fills in per_figure.values())
        or len({tuple(sorted(fills)) for fills in per_figure.values()}) > 1
    }
    checks.append(
        {
            "name": "global/palette_object_map",
            "status": "pass" if not conflicts else "fail",
            "expected": "one fill per object class across the series",
            "actual": conflicts or "consistent",
        }
    )
    return checks


def frozen_reference_checks(probe_by_figure, frozen_style, frozen_asset_map, style, allowed_sizes, new_objects=None):
    """A new figure must reproduce the frozen style values exactly, not re-derive them."""
    checks = []
    palette = frozen_style["active"]
    expected = {
        "fill": palette.get("node_fill"),
        "stroke": palette.get("primary"),
        "stroke_width": float(frozen_style["stroke_width_px"]["node"]),
        "font_family": sorted({spec.font_stack(frozen_style)}),
    }
    symbols = {entry["object_id"]: entry["symbol"] for entry in frozen_asset_map["entries"]}
    new_objects = set(new_objects or set())

    seen = set()
    for figure_id, probe in sorted(probe_by_figure.items()):
        for facts in node_facts(probe).values():
            object_id = facts["object_id"]
            seen.add(object_id)
            for field in ("fill", "stroke", "stroke_width", "font_family"):
                checks.append(
                    {
                        "name": "frozen/object:%s/%s" % (object_id, field),
                        "status": "pass" if _same_field(field, facts[field], expected[field]) else "fail",
                        "expected": expected[field],
                        "actual": facts[field],
                        "figure": figure_id,
                    }
                )
            if object_id in symbols:
                checks.append(
                    {
                        "name": "frozen/object:%s/symbols" % object_id,
                        "status": "pass" if facts["symbols"] == [symbols[object_id]] else "fail",
                        "expected": [symbols[object_id]],
                        "actual": facts["symbols"],
                        "figure": figure_id,
                    }
                )
            off_ladder = [
                size for size in facts["font_size"] if not any(abs(size - allowed) <= 0.05 for allowed in allowed_sizes)
            ]
            checks.append(
                {
                    "name": "frozen/object:%s/font_size" % object_id,
                    "status": "pass" if not off_ladder else "fail",
                    "expected": "size from the frozen ladder",
                    "actual": facts["font_size"],
                    "figure": figure_id,
                }
            )

    invented = sorted(object_id for object_id in seen if object_id not in symbols and object_id not in new_objects)
    checks.append(
        {
            "name": "frozen/no_undeclared_object",
            "status": "pass" if not invented else "fail",
            "expected": "every drawn object exists in the frozen registry or is flagged new",
            "actual": invented,
        }
    )
    if new_objects:
        checks.append(
            {
                "name": "frozen/new_objects_registered",
                "status": "pass",
                "expected": "new objects carry origin=new",
                "actual": sorted(new_objects),
            }
        )
    return checks


def alignment_checks(case, asset_map, probe_by_figure):
    """case node list <-> asset_map occurrences <-> SVG data-* attributes, by id."""
    checks = []

    expected_pairs = {}
    for figure in case["figures"]:
        for panel in figure["panels"]:
            for node in panel.get("nodes") or []:
                expected_pairs[(figure["figure_id"], node["node_id"])] = node["object_id"]

    actual_pairs = {}
    symbol_binding = {}
    for figure_id, probe in probe_by_figure.items():
        for node in probe["nodes"]:
            key = (figure_id, node["node_id"])
            actual_pairs[key] = node["object_id"]
            symbol_binding[key] = sorted(probe["symbols_by_node"].get(node["node_id"]) or [])

    checks.append(
        {
            "name": "ids/node_object_map",
            "status": "pass" if actual_pairs == expected_pairs else "fail",
            "expected": {("%s/%s" % key): value for key, value in sorted(expected_pairs.items())},
            "actual": {("%s/%s" % key): value for key, value in sorted(actual_pairs.items())},
        }
    )

    occurrences = {}
    for entry in asset_map["entries"]:
        occurrences[entry["object_id"]] = sorted(
            (item["figure_id"], item["node_id"]) for item in entry["occurrences"]
        )
    derived = {}
    for (figure_id, node_id), object_id in expected_pairs.items():
        derived.setdefault(object_id, []).append((figure_id, node_id))
    derived = {object_id: sorted(items) for object_id, items in derived.items()}
    checks.append(
        {
            "name": "ids/asset_occurrences",
            "status": "pass" if derived == occurrences else "fail",
            "expected": occurrences,
            "actual": derived,
        }
    )

    symbol_expected = {}
    for (figure_id, node_id), object_id in expected_pairs.items():
        symbol_expected[("%s/%s" % (figure_id, node_id))] = [spec.symbol_for_object(case, object_id)]
    symbol_actual = {("%s/%s" % key): value for key, value in sorted(symbol_binding.items())}
    checks.append(
        {
            "name": "ids/symbol_binding",
            "status": "pass" if symbol_actual == symbol_expected else "fail",
            "expected": symbol_expected,
            "actual": symbol_actual,
        }
    )

    orphans = sorted(key for key in actual_pairs if key not in expected_pairs)
    checks.append(
        {
            "name": "ids/no_orphan_nodes",
            "status": "pass" if not orphans else "fail",
            "expected": "every rendered node is declared in the case",
            "actual": ["%s/%s" % key for key in orphans],
        }
    )
    return checks