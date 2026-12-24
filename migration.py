"""One-time migration from legacy templates (schema v1) and legacy settings.

Legacy templates (no ``schema_version`` or ``schema_version < 2``) derived their
bindings and docs from ComfyUI App Mode metadata and MarkdownNote nodes. Schema
v2 keeps docs in the template itself and binds directly to ``api_prompt``.

Both migrations are idempotent and safe to run on every startup:

- Templates still on the legacy schema are converted in place; already-migrated
  templates are left untouched.
- Legacy settings stored in ComfyUI's frontend ``comfy.settings.json`` are
  imported once, only when the plugin's own settings file does not exist yet.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

try:
    from . import config, template_manager
except ImportError:
    import config
    import template_manager

logger = logging.getLogger(__name__)

_BASIC_TYPES = {"string", "number", "boolean", "object", "array"}

# Legacy ComfyUI setting id -> plugin runtime setting key.
# Older releases used ``MCPServer.RunTemplateTimeout`` / ``MCPServer.UpdateDocEnabled``;
# newer legacy releases used the ``MCPServer.execution.*`` namespace.
_LEGACY_SETTING_KEYS = {
    "MCPServer.RunTemplateTimeout": "run_template_timeout",
    "MCPServer.UpdateDocEnabled": "update_doc_enabled",
    "MCPServer.execution.runTemplateTimeout": "run_template_timeout",
    "MCPServer.execution.templateTokenEnabled": "template_token_enabled",
    "MCPServer.execution.templateTokenMaxUses": "template_token_max_uses",
    "MCPServer.execution.templateTokenTtlHours": "template_token_ttl_hours",
    "MCPServer.execution.updateDocEnabled": "update_doc_enabled",
    "MCPServer.execution.embedWorkflowMetadata": "embed_workflow_metadata",
    "MCPServer.execution.maxConcurrency": "max_concurrency",
}

# Newer legacy keys win over the older short keys when both are present.
_LEGACY_KEY_PRIORITY = {
    "MCPServer.RunTemplateTimeout": 0,
    "MCPServer.UpdateDocEnabled": 0,
    "MCPServer.execution.runTemplateTimeout": 1,
    "MCPServer.execution.templateTokenEnabled": 1,
    "MCPServer.execution.templateTokenMaxUses": 1,
    "MCPServer.execution.templateTokenTtlHours": 1,
    "MCPServer.execution.updateDocEnabled": 1,
    "MCPServer.execution.embedWorkflowMetadata": 1,
    "MCPServer.execution.maxConcurrency": 1,
}


# ── Template migration ─────────────────────────────────────


def _extract_markdown_notes(workflow: dict) -> tuple[str, str, dict[str, str]]:
    """Extract title/description/docs from MarkdownNote nodes in a UI workflow.

    Mirrors the creation-time prefill used by the frontend editor:
    ``title`` -> template title, ``description`` -> template description,
    ``README`` and any other named note -> a docs section.
    """
    nodes = workflow.get("nodes") if isinstance(workflow, dict) else None
    if not isinstance(nodes, list):
        return "", "", {}

    title = ""
    description = ""
    readme = ""
    docs: dict[str, str] = {}

    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "MarkdownNote":
            continue
        values = node.get("widgets_values")
        if isinstance(values, list):
            content = str(values[0] or "") if values else ""
        elif isinstance(values, str):
            content = values
        elif isinstance(values, dict):
            content = str(values.get("text") or values.get("markdown") or "")
        else:
            content = ""

        note_title = str(node.get("title") or "").strip()
        if not note_title:
            continue
        if note_title == "title":
            title = content
        elif note_title == "description":
            description = content
        elif note_title == "README":
            readme = content
            key = "README"
            index = 2
            while key in docs:
                key = f"README_{index}"
                index += 1
            docs[key] = content
        else:
            key = note_title
            index = 2
            while key in docs:
                key = f"{note_title}_{index}"
                index += 1
            docs[key] = content

    if not title:
        title = readme
    if not description:
        description = readme
    return title, description, docs


def _migrate_inputs(inputs) -> dict:
    """Convert legacy input bindings to the schema v2 shape."""
    if not isinstance(inputs, dict):
        return {}
    migrated: dict = {}
    for label, meta in inputs.items():
        if not isinstance(meta, dict):
            continue
        api_key = str(meta.get("api_key") or "").strip()
        widget = str(meta.get("widget") or "").strip()
        if not api_key or not widget:
            logger.warning("[Migration] Skipping legacy input %r without api_key/widget", label)
            continue

        legacy_type = str(meta.get("type") or "STRING")
        basic_type = legacy_type.lower() if legacy_type.lower() in _BASIC_TYPES else None
        if basic_type is None:
            basic_type = template_manager._infer_basic_type(
                legacy_type, meta.get("default"), bool(meta.get("options"))
            )

        entry: dict = {"api_key": api_key, "widget": widget, "type": basic_type}
        if legacy_type and legacy_type.lower() not in _BASIC_TYPES:
            entry["widget_type"] = legacy_type
        for field in ("default", "options", "min", "max", "step"):
            if field in meta:
                entry[field] = meta[field]
        if label == "seed" or meta.get("auto_random"):
            entry["auto_random"] = True
        migrated[str(label)] = entry
    return migrated


def _migrate_outputs(outputs) -> dict:
    """Convert legacy node-level outputs to the schema v2 shape."""
    if not isinstance(outputs, dict):
        return {}
    migrated: dict = {}
    for label, meta in outputs.items():
        if not isinstance(meta, dict):
            continue
        api_key = str(meta.get("api_key") or "").strip()
        if not api_key:
            logger.warning("[Migration] Skipping legacy output %r without api_key", label)
            continue
        migrated[str(label)] = {
            "api_key": api_key,
            "type": str(meta.get("type") or "unknown"),
            "comfy_type": str(meta.get("comfy_type") or "unknown"),
            "title": str(meta.get("title") or label),
        }
    return migrated


def is_legacy_template(template: dict) -> bool:
    """Whether a stored template still needs schema v2 migration."""
    if not isinstance(template, dict):
        return False
    version = template.get("schema_version")
    try:
        return int(version or 1) < 2
    except (TypeError, ValueError):
        return True


def migrate_template_data(template: dict, fallback_name: str = "") -> dict:
    """Return a schema v2 copy of a legacy template."""
    name = str(template.get("name") or fallback_name).strip()
    workflow = template.get("workflow") if isinstance(template.get("workflow"), dict) else {}

    title = str(template.get("title") or "")
    description = str(template.get("description") or "")
    extracted_title, extracted_description, extracted_docs = _extract_markdown_notes(workflow)
    if not title:
        title = extracted_title
    if not description:
        description = extracted_description

    docs = template.get("docs") if isinstance(template.get("docs"), dict) else {}
    merged_docs = {str(k): str(v or "") for k, v in docs.items() if str(k).strip()}
    for key, content in extracted_docs.items():
        if key not in merged_docs:
            merged_docs[key] = content

    inputs = _migrate_inputs(template.get("inputs"))
    outputs = _migrate_outputs(template.get("outputs"))

    migrated: dict = {
        "schema_version": 2,
        "name": name,
        "title": title,
        "description": description,
        "disabled": bool(template.get("disabled", False)),
        "docs": merged_docs,
        "inputs": inputs,
        "outputs": outputs,
    }

    api_prompt = template.get("api_prompt")
    if isinstance(api_prompt, dict) and api_prompt:
        migrated["api_prompt"] = template_manager._apply_input_defaults(api_prompt, inputs)
    elif api_prompt is not None:
        migrated["api_prompt"] = api_prompt

    if workflow:
        migrated["workflow"] = workflow

    # Preserve any unknown top-level keys from future/other versions.
    reserved = {
        "schema_version",
        "name",
        "title",
        "description",
        "disabled",
        "docs",
        "inputs",
        "outputs",
        "api_prompt",
        "workflow",
    }
    for key, value in template.items():
        if key not in reserved:
            migrated[key] = value

    return migrated


def migrate_template_file(path: Path) -> bool:
    """Migrate one template file in place. Returns True if it was rewritten."""
    try:
        template = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("[Migration] Failed to read template file %s: %s", path, e)
        return False
    if not isinstance(template, dict) or not is_legacy_template(template):
        return False
    if not any(key in template for key in ("api_prompt", "inputs", "outputs")):
        return False

    migrated = migrate_template_data(template, fallback_name=path.stem)
    if not migrated.get("name"):
        migrated["name"] = path.stem
    path.write_text(json.dumps(migrated, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def migrate_templates(template_dir: Path | None = None) -> dict:
    """Migrate every legacy template JSON in the template directory."""
    directory = Path(template_dir) if template_dir is not None else config.get_template_dir()
    result: dict = {"migrated": [], "errors": []}
    if not directory.exists():
        return result
    for path in sorted(directory.glob("*.json")):
        try:
            if migrate_template_file(path):
                result["migrated"].append(path.stem)
        except Exception as e:
            logger.warning("[Migration] Failed to migrate template %s: %s", path, e)
            result["errors"].append({"file": path.name, "error": str(e)})
    if result["migrated"]:
        logger.info("[Migration] Migrated %d legacy template(s): %s", len(result["migrated"]), ", ".join(result["migrated"]))
    return result


# ── Legacy settings import ─────────────────────────────────


def _comfy_settings_candidates() -> list[Path]:
    """Candidate ComfyUI frontend settings files, most specific first."""
    root = config.BASE_DIR.parent.parent
    candidates: list[Path] = []
    user_dir = os.environ.get("COMFYUI_USER_DIR")
    if user_dir:
        candidates.append(Path(user_dir) / "comfy.settings.json")
        candidates.append(Path(user_dir) / "default" / "comfy.settings.json")
    candidates.append(root / "user" / "default" / "comfy.settings.json")
    candidates.append(root / "user" / "comfy.settings.json")

    unique: list[Path] = []
    seen = set()
    for path in candidates:
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _coerce_legacy_setting(key: str, raw) -> object | None:
    """Validate/convert one legacy setting value; None means ignore it."""
    if raw is None:
        return None
    if key in {"update_doc_enabled", "embed_workflow_metadata", "template_token_enabled"}:
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() not in {"0", "false", "no", "off"}
    try:
        if key == "run_template_timeout":
            value = float(raw)
            return value if value > 0 else None
        if key == "max_concurrency":
            value = int(float(raw))
            return value if value == -1 or value > 0 else None
        if key == "template_token_max_uses":
            value = int(float(raw))
            return value if value > 0 else None
        if key == "template_token_ttl_hours":
            value = float(raw)
            return value if value > 0 else None
    except (TypeError, ValueError):
        return None
    return None


def read_legacy_settings(comfy_settings: dict) -> dict:
    """Map legacy ComfyUI setting ids to plugin runtime setting values."""
    if not isinstance(comfy_settings, dict):
        return {}
    normalized: dict[str, tuple[int, object]] = {}
    for raw_key, raw_value in comfy_settings.items():
        key = str(raw_key)
        if key.startswith("ComfyUI."):
            key = key[len("ComfyUI."):]
        target = _LEGACY_SETTING_KEYS.get(key)
        if not target:
            continue
        value = _coerce_legacy_setting(target, raw_value)
        if value is None:
            continue
        priority = _LEGACY_KEY_PRIORITY.get(key, 0)
        if target not in normalized or priority >= normalized[target][0]:
            normalized[target] = (priority, value)
    return {key: value for key, (_, value) in normalized.items()}


def _settings_file_has_content(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(data, dict) and bool(data)
    except Exception:
        return False


def import_legacy_settings(settings_path: Path | None = None, comfy_settings_path: Path | None = None) -> dict:
    """Import legacy ComfyUI settings once into the plugin settings file."""
    target_path = Path(settings_path) if settings_path is not None else config.get_settings_file_path()
    if _settings_file_has_content(target_path):
        return {"imported": False, "reason": "plugin settings already exist"}

    source_path = Path(comfy_settings_path) if comfy_settings_path is not None else None
    if source_path is None:
        for candidate in _comfy_settings_candidates():
            if candidate.exists():
                source_path = candidate
                break
    if source_path is None or not source_path.exists():
        return {"imported": False, "reason": "no legacy ComfyUI settings found"}

    try:
        raw = json.loads(source_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("[Migration] Failed to read %s: %s", source_path, e)
        return {"imported": False, "reason": f"failed to read legacy settings: {e}"}

    legacy_values = read_legacy_settings(raw)
    if not legacy_values:
        return {"imported": False, "reason": "no legacy MCP settings present"}

    setters = {
        "run_template_timeout": config.set_run_template_timeout,
        "update_doc_enabled": config.set_update_doc_enabled,
        "embed_workflow_metadata": config.set_embed_workflow_metadata,
        "max_concurrency": config.set_max_concurrency,
        "template_token_enabled": config.set_template_token_enabled,
        "template_token_max_uses": config.set_template_token_max_uses,
        "template_token_ttl_hours": config.set_template_token_ttl_hours,
    }
    applied = {}
    for key, value in legacy_values.items():
        setter = setters.get(key)
        if setter is None:
            continue
        setter(value)
        applied[key] = value

    config.persist_runtime_settings(target_path)
    logger.info("[Migration] Imported legacy settings from %s: %s", source_path, applied)
    return {"imported": True, "source": str(source_path), "values": applied}


def run_startup_migration() -> dict:
    """Run both migrations, isolating failures so startup never breaks."""
    result: dict = {"templates": {"migrated": [], "errors": []}, "settings": {"imported": False}}
    try:
        result["templates"] = migrate_templates()
    except Exception as e:
        logger.warning("[Migration] Template migration failed: %s", e)
        result["templates"]["errors"].append({"file": "*", "error": str(e)})
    try:
        result["settings"] = import_legacy_settings()
    except Exception as e:
        logger.warning("[Migration] Settings import failed: %s", e)
        result["settings"] = {"imported": False, "reason": str(e)}
    return result
