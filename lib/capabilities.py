"""Runtime capability probe for the optional image backend.

The package keeps a deterministic vector path as its default and treats an image
backend as an optional capability.  Two declaration styles are recognised in
`resources.yaml`:

1. a CLI executable placed under an image/tool key and resolved with
   `shutil.which`;
2. an Agent-native image tool name, either as a scalar value or as a nested
   mapping such as `{type: tool, name: image_generation}`.

The probe never invents a tool: a missing declaration or an unresolved CLI path
is reported as unavailable with an explicit reason.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess

DEFAULT_RESOURCES = (
    "/app/environment/resources.yaml",
    "/input/environment/resources.yaml",
    "environment/resources.yaml",
)

IMAGE_KEY_TOKENS = ("image", "generate", "draw", "illustration", "vision")
LEGACY_CLI_KEY_TOKENS = ("generator", "command", "cmd", "executable", "binary", "cli", "path", "bin")
TOOL_TYPE_VALUES = ("tool", "agent_tool", "agent", "native_tool", "image_tool", "runtime_tool")
CLI_TYPE_VALUES = ("cli", "command", "executable", "binary", "process")
PATH_COMMAND_SUFFIXES = (".py", ".sh", ".exe", ".bat", ".cmd", ".bin", ".js", ".rb", ".pl")
KNOWN_AGENT_TOOL_NAMES = {
    "image_generation",
    "image_gen",
    "generate_image",
    "image_model",
    "image_tool",
    "draw_image",
    "text_to_image",
    "illustration",
    "illustration_tool",
    "render_image",
}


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


def _strip_comment(line):
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote and (index == 0 or line[index - 1] != "\\"):
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _split_key_value(text):
    quote = None
    depth = 0
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth = max(0, depth - 1)
        elif char == ":" and depth == 0:
            return text[:index].strip().strip("\"'"), text[index + 1 :].strip()
    return None, None


def _split_flow_items(text):
    quote = None
    depth = 0
    items = []
    start = 0
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth == 0:
            items.append(text[start:index].strip())
            start = index + 1
    tail = text[start:].strip()
    if tail:
        items.append(tail)
    return items


def _parse_scalar(raw):
    text = raw.strip()
    if not text:
        return ""
    if text.startswith("{") and text.endswith("}"):
        result = {}
        for item in _split_flow_items(text[1:-1]):
            key, value = _split_key_value(item)
            if key is not None:
                result[key] = _parse_scalar(value)
        return result
    if text.startswith("[") and text.endswith("]"):
        return [_parse_scalar(item) for item in _split_flow_items(text[1:-1])]
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    lowered = text.lower()
    if lowered in ("null", "~", "none"):
        return None
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    return text


def _parse_block(lines, index, indent):
    if index >= len(lines):
        return None, index
    if lines[index][1].startswith("- ") or lines[index][1] == "-":
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_mapping(lines, index, indent):
    result = {}
    while index < len(lines):
        line_indent, content = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            index += 1
            continue
        if content.startswith("- ") or content == "-":
            break
        key, raw_value = _split_key_value(content)
        if key is None:
            index += 1
            continue
        index += 1
        if raw_value == "":
            if index < len(lines) and lines[index][0] > indent:
                child_indent = lines[index][0]
                child, index = _parse_block(lines, index, child_indent)
                result[key] = child
            else:
                result[key] = None
        else:
            result[key] = _parse_scalar(raw_value)
    return result, index


def _parse_sequence(lines, index, indent):
    result = []
    while index < len(lines):
        line_indent, content = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            index += 1
            continue
        if not (content.startswith("- ") or content == "-"):
            break
        rest = content[1:].strip()
        index += 1
        if not rest:
            if index < len(lines) and lines[index][0] > indent:
                child_indent = lines[index][0]
                child, index = _parse_block(lines, index, child_indent)
                result.append(child)
            else:
                result.append(None)
            continue
        key, value = _split_key_value(rest)
        if key is not None and not rest.startswith(("{", "[")):
            sublines = [(0, rest)]
            while index < len(lines) and lines[index][0] > indent:
                sub_indent, sub_content = lines[index]
                normalized = max(0, sub_indent - (indent + 2))
                sublines.append((normalized, sub_content))
                index += 1
            parsed, _ = _parse_block(sublines, 0, 0)
            result.append(parsed)
        else:
            result.append(_parse_scalar(rest))
    return result, index


def parse_resources(path):
    """Parse the subset of YAML used by resources.yaml into nested Python values."""
    lines = []
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cleaned = _strip_comment(raw_line.rstrip())
        if not cleaned.strip():
            continue
        if "\t" in cleaned[: len(cleaned) - len(cleaned.lstrip())]:
            cleaned = cleaned.replace("\t", "  ")
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))
    if not lines:
        return {}
    base_indent = min(indent for indent, _ in lines)
    tree, _ = _parse_block(lines, 0, base_indent)
    return tree if isinstance(tree, dict) else {}


def _declared_paths(tree, prefix=""):
    paths = []
    if isinstance(tree, dict):
        for key, value in tree.items():
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            paths.append(path)
            if isinstance(value, (dict, list)):
                paths.extend(_declared_paths(value, path))
    elif isinstance(tree, list):
        for index, value in enumerate(tree):
            path = "%s[%d]" % (prefix, index)
            if isinstance(value, dict):
                paths.extend(_declared_paths(value, path))
            else:
                paths.append(path)
    return paths


def _is_image_key(key):
    lowered = str(key).lower()
    return any(token in lowered for token in IMAGE_KEY_TOKENS)


def _is_legacy_cli_key(key):
    lowered = str(key).lower()
    return any(token in lowered for token in LEGACY_CLI_KEY_TOKENS)


def _looks_like_path_or_command(value):
    text = str(value).strip()
    if not text:
        return True
    if any(separator in text for separator in ("/", "\\")):
        return True
    if text.startswith("."):
        return True
    if text.lower().endswith(PATH_COMMAND_SUFFIXES):
        return True
    if any(char.isspace() for char in text):
        return True
    return False


def _looks_like_known_agent_tool(value):
    text = str(value).strip().lower()
    if text in KNOWN_AGENT_TOOL_NAMES:
        return True
    if any(token in text for token in ("missing", "unavailable", "nonexistent", "not_found", "dummy", "placeholder")):
        return False
    if any(token in text for token in ("generation", "generate_image", "draw_image", "illustration", "image_model", "image_tool", "text_to_image", "image_gen")):
        return True
    return False


def _which(value):
    candidate = str(value or "").strip().strip("\"'")
    if not candidate:
        return None
    if shutil.which(candidate):
        return candidate
    return None


def _first_command_token(value):
    text = str(value or "").strip().strip("\"'")
    if not text:
        return ""
    return text.split()[0]


def _mapping_tool_name(mapping):
    for key in ("name", "tool", "tool_name", "tool_id", "capability", "id"):
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().strip("\"'")
    return None


def _mapping_type(mapping):
    for key in ("type", "kind", "mode"):
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def _mapping_has_cli_hint(mapping):
    return any(key in mapping for key in ("command", "cmd", "executable", "binary", "path", "bin", "script"))


def _cli_from_mapping(mapping):
    for key in ("command", "cmd", "executable", "binary", "bin", "path", "script"):
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            candidate = _first_command_token(value)
            return candidate, _which(candidate)
    return None, None


def _collect_candidates(tree):
    candidates = []

    def add(kind, priority, tool, key_path, mapping=None, value=None):
        candidates.append(
            {
                "kind": kind,
                "priority": priority,
                "tool": tool,
                "key_path": key_path,
                "mapping": mapping or {},
                "value": value,
            }
        )

    def visit(node, path, parent_key=None, parent_is_image=False):
        key_name = path[-1] if path else ""
        key_path = ".".join(path)
        image_context = _is_image_key(key_name) or parent_is_image or any(_is_image_key(part) for part in path[:-1])
        legacy_cli_context = _is_legacy_cli_key(key_name)

        if isinstance(node, dict):
            node_type = _mapping_type(node)
            explicit_tool = node_type in TOOL_TYPE_VALUES
            explicit_cli = node_type in CLI_TYPE_VALUES
            has_cli_hint = _mapping_has_cli_hint(node)
            nested_tool_name = _mapping_tool_name(node)
            if image_context:
                if has_cli_hint or explicit_cli:
                    candidate, resolved = _cli_from_mapping(node)
                    if resolved:
                        add("cli", 0, resolved, key_path, mapping=node)
                    elif candidate:
                        add("cli_missing", 3, candidate, key_path, mapping=node)
                elif explicit_tool or (nested_tool_name and not has_cli_hint):
                    if nested_tool_name and not _looks_like_path_or_command(nested_tool_name):
                        add("agent_tool", 1, nested_tool_name, key_path, mapping=node)
            for key, value in node.items():
                visit(value, path + [str(key)], parent_key=key_name, parent_is_image=image_context)
            return

        if isinstance(node, list):
            list_is_tool_list = _is_image_key(key_name) or str(key_name).lower() in ("tools", "agent_tools", "image_tools", "capabilities", "resources")
            for index, value in enumerate(node):
                if isinstance(value, (dict, list)):
                    visit(value, path + ["[%d]" % index], parent_key=key_name, parent_is_image=image_context or list_is_tool_list)
                elif list_is_tool_list and isinstance(value, str):
                    candidate = value.strip().strip("\"'")
                    if not candidate:
                        continue
                    resolved = _which(candidate)
                    if resolved:
                        add("cli", 0, resolved, key_path, value=candidate)
                    elif _looks_like_known_agent_tool(candidate) or not _looks_like_path_or_command(candidate):
                        if not _looks_like_path_or_command(candidate):
                            add("agent_tool", 2, candidate, key_path, value=candidate)
            return

        if isinstance(node, str):
            candidate = node.strip().strip("\"'")
            if not candidate or not image_context:
                return
            resolved = _which(candidate)
            if resolved:
                add("cli", 0, resolved, key_path, value=candidate)
                return
            if _looks_like_path_or_command(candidate):
                add("cli_missing", 3, candidate, key_path, value=candidate)
                return
            if legacy_cli_context:
                if _looks_like_known_agent_tool(candidate):
                    add("agent_tool", 1, candidate, key_path, value=candidate)
                else:
                    add("cli_missing", 3, candidate, key_path, value=candidate)
                return
            add("agent_tool", 2, candidate, key_path, value=candidate)

    visit(tree, [])
    return candidates


def _model_name(tree):
    """Optional model identifier declared next to the tool in resources.yaml."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() in ("image_model", "image_model_name", "model", "model_name", "model_id"):
                    if isinstance(value, str) and value.strip():
                        found.append(value.strip().strip("\"'"))
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(tree)
    return found[0] if found else None


def _version(tool):
    try:
        completed = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=10)
        return (completed.stdout or completed.stderr or "").strip().splitlines()[0][:120]
    except Exception:  # noqa: BLE001 - version is informative only
        return "unknown"


def probe(explicit=None):
    checked = [str(pathlib.Path(name)) for name in DEFAULT_RESOURCES]
    if explicit:
        checked.insert(0, str(explicit))
    resources = find_resources(explicit)
    if resources is None:
        return {
            "available": False,
            "mode": None,
            "tool": None,
            "source": None,
            "reason": "no_resources_yaml",
            "checked_paths": checked,
        }

    tree = parse_resources(resources)
    candidates = _collect_candidates(tree)
    candidates.sort(key=lambda item: (item["priority"], item["key_path"], str(item["tool"])))
    chosen = candidates[0] if candidates else None
    top_keys = sorted(str(key) for key in tree) if isinstance(tree, dict) else []
    declared_paths = sorted(_declared_paths(tree))
    if chosen is None or chosen["kind"] == "cli_missing":
        reason = "resources_yaml_has_no_runnable_image_tool"
        result = {
            "available": False,
            "mode": None,
            "tool": None,
            "source": str(resources),
            "reason": reason,
            "checked_paths": checked,
            "declared_keys": top_keys,
            "declared_paths": declared_paths,
        }
        if chosen is not None:
            result["unresolved_candidate"] = chosen["tool"]
        return result

    if chosen["kind"] == "agent_tool":
        result = {
            "available": True,
            "mode": "agent_tool",
            "tool": chosen["tool"],
            "key": chosen["key_path"],
            "version": None,
            "model": _model_name(tree),
            "source": str(resources),
            "reason": "ok",
            "checked_paths": checked,
            "declared_keys": top_keys,
            "declared_paths": declared_paths,
            "declared": {
                "tool_name": chosen["tool"],
                "declaration_key": chosen["key_path"],
                "requires_runtime_invocation": True,
            },
        }
        return result

    tool = chosen["tool"]
    return {
        "available": True,
        "mode": "cli",
        "tool": tool,
        "key": chosen["key_path"],
        "version": _version(tool),
        "model": _model_name(tree),
        "source": str(resources),
        "reason": "ok",
        "checked_paths": checked,
        "declared_keys": top_keys,
        "declared_paths": declared_paths,
    }


def describe(state):
    return json.dumps(state, ensure_ascii=False, sort_keys=True)
