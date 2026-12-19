"""Adapter for an optional image-generation backend.

The skill is vector first: the deterministic renderer in layout_engine.py always
produces a complete, editable figure set.  An image model is only consulted when
the case asks for a *newly illustrated asset* or when the operator explicitly
requests `--mode model`.  This module keeps that path honest: it discovers the
tool from the runtime manifest, refuses to invent one, and reports why the model
path was skipped instead of pretending an image was generated.
"""

import json
import os
import pathlib
import shlex
import shutil
import subprocess

DEFAULT_RESOURCES = (
    "/app/environment/resources.yaml",
    "/input/environment/resources.yaml",
    "environment/resources.yaml",
)


class ModelUnavailable(RuntimeError):
    pass


def find_resources(explicit=None):
    if explicit:
        path = pathlib.Path(explicit)
        return path if path.exists() else None
    env_path = os.environ.get("FIGURE_RESOURCES_YAML")
    if env_path and pathlib.Path(env_path).exists():
        return pathlib.Path(env_path)
    for candidate in DEFAULT_RESOURCES:
        path = pathlib.Path(candidate)
        if path.exists():
            return path
    return None


def probe(explicit=None):
    """Best-effort discovery of an image tool.

    Two independent sources are accepted, in this order:
    1. an explicit `--image-tool` value (validated with shutil.which);
    2. a `resources.yaml` entry whose key mentions image/generate, whose value
       names an executable on PATH.
    """
    resources = find_resources(explicit)
    if resources is None:
        return {
            "available": False,
            "tool": None,
            "source": None,
            "reason": "no_resources_yaml",
        }

    tool = None
    for line in resources.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key_lower = key.strip().lower()
        if not any(token in key_lower for token in ("image", "draw", "generate", "vision")):
            continue
        candidate = value.strip().strip("\"'")
        if candidate and shutil.which(candidate):
            tool = candidate
            break
    if tool is None:
        return {
            "available": False,
            "tool": None,
            "source": str(resources),
            "reason": "resources_yaml_has_no_runnable_image_tool",
        }
    return {"available": True, "tool": tool, "source": str(resources), "reason": "ok"}


def build_prompt(figure, case, style, asset_map):
    """Prompt for one figure, constrained by the frozen contract rather than by taste."""
    nodes = []
    for panel in figure["panels"]:
        for node in panel.get("nodes") or []:
            nodes.append(
                "%s/%s=%s label=%r" % (panel["panel_id"], node["node_id"], node["object_id"], node.get("label", ""))
            )
    palette = ", ".join("%s=%s" % (key, value) for key, value in sorted(style["active"].items()))
    return "\n".join(
        [
            "[ROLE] Scientific figure illustrator",
            "[TASK] Redraw figure %s of case %s as SVG." % (figure["figure_id"], case["case_id"]),
            "[STYLE LOCK]",
            "- schematic scientific illustration only; keep flat solid color fills, clean outlines and simple vector-like glyphs; no photorealistic textures, no gradients, no shadows, no 3D rendering, no paper grain, no decorative background",
            "[HARD CONSTRAINTS]",
            "- canvas %dx%d px, orientation %s"
            % (
                (case.get("canvas") or {}).get("width_px", 1280),
                (case.get("canvas") or {}).get("height_px", 720),
                (case.get("canvas") or {}).get("orientation", "landscape"),
            ),
            "- panels in this order: %s" % ", ".join(panel["panel_id"] for panel in figure["panels"]),
            "- palette (closed set): %s" % palette,
            "- stroke widths (closed set): %s" % style["stroke_width_px"],
            "- font %s, sizes from the ladder only" % ", ".join(style["font_family"]),
            "- every node carries data-node-id, data-object-id, data-panel-id",
            "- every arrow carries data-from, data-to, data-relation",
            "[OBJECTS]",
            "- " + "\n- ".join(sorted(nodes)),
            "[ASSETS]",
            "- " + "\n- ".join("%s:%s" % (entry["object_id"], entry["symbol"]) for entry in asset_map["entries"]),
        ]
    )


def generate(prompt, out_path, tool, timeout=150, generator=None):
    """Call the generator and verify a real file appeared.

    `tool` comes from the capability probe; `generator` is an explicit command
    override used by the plumbing test so the call path can be exercised without a
    model being installed.
    """
    command_base = shlex.split(generator) if generator else ([tool] if tool else [])
    if not command_base or not shutil.which(command_base[0]):
        raise ModelUnavailable("tool_not_runnable: %r" % (generator or tool))
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prompt_file = out_path.with_suffix(".prompt.txt")
    prompt_file.write_text(prompt, encoding="utf-8")
    command = command_base + ["--prompt-file", str(prompt_file), "--out", str(out_path)]
    # The wall-clock budget is a runtime fact (the platform can change it); an
    # explicit override keeps timeout handling testable without a 150 s sleep.
    try:
        timeout = float(os.environ.get("FIGURE_MODEL_TIMEOUT_SEC", timeout))
    except (TypeError, ValueError):
        pass
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ModelUnavailable("tool_timeout:%.1fs" % timeout)
    except OSError as exc:
        raise ModelUnavailable("tool_not_runnable:%s" % exc)
    if completed.returncode != 0:
        raise ModelUnavailable(
            "tool_exit_%d: %s" % (completed.returncode, (completed.stderr or "").strip()[:400])
        )
    if not out_path.exists() or out_path.stat().st_size < 300:
        raise ModelUnavailable("tool_wrote_no_usable_file")
    import hashlib

    output_sha256 = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {
        "path": str(out_path),
        "bytes": out_path.stat().st_size,
        "sha256": output_sha256,
        "command": command,
        "timeout_sec": timeout,
    }


def describe(probe_result):
    return json.dumps(probe_result, ensure_ascii=False, sort_keys=True)