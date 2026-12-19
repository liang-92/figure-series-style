"""Runtime capability probe for the optional image backend.

The submission contract allows an image model but does not guarantee one. The
skill therefore has to answer three questions at run time, and record the answer:

1. is there a `resources.yaml` that declares a generator;
2. does the named command actually run;
3. did the produced file survive the same structural checks as a vector figure.

Only when all three are true is `backend=model` written. Otherwise the run
degrades to the deterministic vector renderer and `result.json` carries a
`fallback_reason` string that says which question failed -- never a silent pass.
"""

import json
import os
import pathlib
import shutil
import subprocess

DEFAULT_RESOURCES = (
    "/app/environment/resources.yaml",
    "/input/environment/resources.yaml",
    "environment/resources.yaml",
)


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


def _parse_resources(path):
    """Minimal `key: value` reader; avoids a YAML dependency on the target image."""
    entries = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        entries[key.strip()] = value.strip().strip("\"'")
    return entries


def probe(explicit=None):
    checked = [str(pathlib.Path(name)) for name in DEFAULT_RESOURCES]
    if explicit:
        checked.insert(0, str(explicit))
    resources = find_resources(explicit)
    if resources is None:
        return {
            "available": False,
            "tool": None,
            "source": None,
            "reason": "no_resources_yaml",
            "checked_paths": checked,
        }

    entries = _parse_resources(resources)
    tool = None
    key_used = None
    for key, value in entries.items():
        lowered = key.lower()
        if not any(token in lowered for token in ("image", "draw", "generate", "vision")):
            continue
        if value and shutil.which(value):
            tool = value
            key_used = key
            break
    if tool is None:
        return {
            "available": False,
            "tool": None,
            "source": str(resources),
            "reason": "resources_yaml_has_no_runnable_image_tool",
            "checked_paths": checked,
            "declared_keys": sorted(entries),
        }
    version = _version(tool)
    return {
        "available": True,
        "tool": tool,
        "key": key_used,
        "version": version,
        "model": _model_name(entries),
        "source": str(resources),
        "reason": "ok",
        "checked_paths": checked,
        "declared_keys": sorted(entries),
    }


MODEL_NAME_KEYS = ("image_model", "image_model_name", "model", "model_name", "model_id")


def _model_name(entries):
    """Optional model identifier declared next to the tool in resources.yaml."""
    lowered = {key.lower(): value for key, value in entries.items()}
    for candidate in MODEL_NAME_KEYS:
        value = lowered.get(candidate)
        if value:
            return value
    return None


def _version(tool):
    try:
        completed = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=10)
        return (completed.stdout or completed.stderr or "").strip().splitlines()[0][:120]
    except Exception:  # noqa: BLE001 - version is informative only
        return "unknown"


def describe(state):
    return json.dumps(state, ensure_ascii=False, sort_keys=True)