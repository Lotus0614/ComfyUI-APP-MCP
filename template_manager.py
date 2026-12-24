"""Template manager — wraps ComfyUI workflows as reusable templates with typed inputs/outputs."""

from __future__ import annotations

import asyncio
import base64
import contextvars
import copy
import hashlib
import json
import logging
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlparse
from urllib.request import url2pathname

import httpx

logger = logging.getLogger(__name__)

try:
    from . import config
    from .comfyui_client import ComfyUIClient
    from .template_tokens import template_token_store
except ImportError:
    import config
    from comfyui_client import ComfyUIClient
    from template_tokens import template_token_store

# Set by middleware from MCP request query param or comfyui_url header.
# Used for media links returned to remote MCP clients.
_comfyui_public_url: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "_comfyui_public_url", default=None
)

# Module-level cache for public outputs (keyed by prompt_id), used to resolve
# inline @{result://...} and @{step://...} references.
# Bounded FIFO: oldest entries are evicted past _MCP_OUTPUTS_CACHE_MAX.
_mcp_outputs_cache: dict[str, dict] = {}
_MCP_OUTPUTS_CACHE_MAX = 256

_SEED_INPUT_NAME = "seed"
_MAX_COMFY_SEED = 2**50 - 1

# UI-only node types that should not be submitted for execution
_UI_ONLY_TYPES = {
    "MarkdownNote", "Note", "Reroute", "PrimitiveNode",
}

# Cache for object_info node definitions (refreshed after _NODE_DEFS_TTL seconds
# so newly installed custom nodes are picked up without restarting).
_node_defs_cache: dict | None = None
_node_defs_cache_time: float = 0.0
_NODE_DEFS_TTL = 300.0

# Characters that are unsafe in a template filename (path separators,
# traversal, Windows-reserved and control characters).
_UNSAFE_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _template_filename(name: str) -> str:
    """Map a template name to a safe filename, rejecting path traversal.

    Path separators and other unsafe characters are replaced with ``_`` so
    nested workflow names like ``sub/wf`` map to a flat ``sub_wf.json`` while
    the stored ``name`` field keeps the original value.
    """
    raw = str(name or "").strip()
    if not raw:
        raise ValueError("Template name must not be empty")
    safe = _UNSAFE_NAME_CHARS.sub("_", raw)
    # Reject names that collapse to nothing meaningful or are pure dots
    if not safe.strip("._ ") or safe in {".", ".."}:
        raise ValueError(f"Invalid template name: {name!r}")
    return f"{safe}.json"


def _template_path(name: str):
    return config.get_template_dir() / _template_filename(name)


def _cache_outputs(prompt_id: str, outputs: dict) -> None:
    """Store binding outputs for a prompt with a bounded cache size."""
    _mcp_outputs_cache[prompt_id] = outputs
    while len(_mcp_outputs_cache) > _MCP_OUTPUTS_CACHE_MAX:
        _mcp_outputs_cache.pop(next(iter(_mcp_outputs_cache)))


def _build_timeout_result(
    prompt_id: str,
    timeout: float,
    *,
    template_name: str | None = None,
) -> dict:
    result = {
        "status": "timeout",
        "error": f"Timed out after {timeout}s",
        "prompt_id": prompt_id,
        "outputs": {},
        "continue_hint": (
            "Use get_template_result(name, run_id, wait=true) "
            "to continue waiting for the same prompt."
        ),
    }
    if template_name:
        result["template"] = template_name
    return result


def _comfyui_client() -> ComfyUIClient:
    return ComfyUIClient(
        base_url=config.get_comfyui_api_url(),
        headers=config.get_comfyui_headers(),
    )


_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".avif"}


def _image_filename_from_data_url(header: str) -> str:
    mime = header.split(";", 1)[0].lower()
    extension = {
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/webp": "webp",
        "image/gif": "gif",
        "image/bmp": "bmp",
        "image/tiff": "tiff",
        "image/avif": "avif",
    }.get(mime, "png")
    return f"upload.{extension}"


async def read_image_source(source: str) -> tuple[str, bytes]:
    """Read an image from a local path, URL, file URI, or base64 data URL."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Image source must be a non-empty string")
    source = source.strip()

    if source.startswith("data:"):
        try:
            header, data = source.split(",", 1)
        except ValueError as exc:
            raise ValueError("Invalid image data URL") from exc
        if ";base64" not in header.lower():
            raise ValueError("Image data URL must use base64 encoding")
        try:
            image_bytes = base64.b64decode(data, validate=True)
        except Exception as exc:
            raise ValueError("Invalid base64 image data") from exc
        if not image_bytes:
            raise ValueError("Image data URL is empty")
        return _image_filename_from_data_url(header), image_bytes

    if source.startswith(("http://", "https://")):
        async with httpx.AsyncClient(follow_redirects=True) as http_client:
            response = await http_client.get(source, timeout=30)
            response.raise_for_status()
        path = urlparse(source).path
        filename = Path(path).name or "image.png"
        if "." not in filename:
            filename += ".png"
        return filename, response.content

    if source.startswith("file://"):
        parsed = urlparse(source)
        source = url2pathname(unquote(parsed.path))
        if parsed.netloc and parsed.netloc not in ("", "localhost"):
            source = f"//{parsed.netloc}{source}"

    filepath = Path(source)
    if not filepath.exists():
        raise FileNotFoundError(f"File not found: {source}")
    if not filepath.is_file():
        raise ValueError(f"Image source is not a file: {source}")
    return filepath.name, filepath.read_bytes()


async def upload_image_source(source: str, client: ComfyUIClient | None = None) -> dict:
    """Read and upload an image source to ComfyUI."""
    filename, image_bytes = await read_image_source(source)
    uploader = client or _comfyui_client()
    return await uploader.upload_image_bytes(filename, image_bytes)


async def _get_node_definitions(force: bool = False) -> dict:
    """Fetch and cache node definitions from ComfyUI /object_info (TTL-based)."""
    global _node_defs_cache, _node_defs_cache_time
    now = time.monotonic()
    if (
        not force
        and _node_defs_cache is not None
        and now - _node_defs_cache_time < _NODE_DEFS_TTL
    ):
        return _node_defs_cache
    try:
        _node_defs_cache = await _comfyui_client().list_nodes()
        _node_defs_cache_time = now
    except Exception:
        # Keep serving a stale cache rather than failing outright.
        if _node_defs_cache is not None:
            logger.warning("[Template] object_info refresh failed; using cached node defs")
            return _node_defs_cache
        raise
    return _node_defs_cache


def _ensure_dir():
    config.get_template_dir().mkdir(parents=True, exist_ok=True)


def _public_value_type(value_type: str) -> str:
    """Map ComfyUI/template types to the basic JSON-ish type set."""
    normalized = str(value_type or "").upper()
    return {
        "INT": "number",
        "FLOAT": "number",
        "NUMBER": "number",
        "STRING": "string",
        "TEXT": "string",
        "COMBO": "string",
        "BOOLEAN": "boolean",
        "OBJECT": "object",
        "ARRAY": "array",
        "IMAGE": "image",
        "LATENT": "image",
        "AUDIO": "audio",
    }.get(normalized, str(value_type or "string").lower())


def _clean_public_name(value: str) -> str:
    """Remove generated node-id fragments from an AI-facing name."""
    name = str(value or "").strip()
    name = re.sub(r"_\d+_(?:output|out|STRING|TEXT|IMAGE|AUDIO|LATENT)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"_\d+$", "", name)
    return name.strip(" _-")


def build_public_output_names(outputs: dict) -> dict[str, str]:
    """Return stable, node-id-free aliases for configured outputs."""
    aliases = {}
    used = set()
    for internal_name, output_meta in outputs.items():
        title = _clean_public_name(output_meta.get("title", ""))
        fallback = _clean_public_name(internal_name)
        output_type = _public_value_type(output_meta.get("type", "output"))
        base = title or fallback or output_type or "output"
        alias = base
        suffix = 2
        while alias in used:
            alias = f"{base}_{suffix}"
            suffix += 1
        aliases[internal_name] = alias
        used.add(alias)
    return aliases


def _auto_random_input_names(inputs: dict) -> set[str]:
    """Inputs whose value is generated fresh on every run.

    Supports both the explicit per-input ``auto_random`` flag and the legacy
    convention of naming an input ``seed``.
    """
    names = set()
    for input_name, meta in (inputs or {}).items():
        if input_name == _SEED_INPUT_NAME or (
            isinstance(meta, dict) and meta.get("auto_random")
        ):
            names.add(input_name)
    return names


def build_public_template_schema(template: dict) -> dict:
    """Project stored execution metadata into a concise AI-facing schema."""
    auto_random = _auto_random_input_names(template.get("inputs", {}))
    public_inputs = {}
    for input_name, input_meta in template.get("inputs", {}).items():
        if input_name in auto_random:
            continue
        public_input = {"type": _public_value_type(input_meta.get("type", "string"))}
        for field in ("default", "options", "min", "max", "step"):
            if field in input_meta:
                public_input[field] = input_meta[field]
        public_inputs[input_name] = public_input

    output_aliases = build_public_output_names(template.get("outputs", {}))
    public_outputs = {
        output_aliases[internal_name]: {
            "type": _public_value_type(output_meta.get("type", "output")),
        }
        for internal_name, output_meta in template.get("outputs", {}).items()
    }

    return {
        "name": template["name"],
        "title": template.get("title", ""),
        "description": template.get("description", ""),
        "inputs": public_inputs,
        "outputs": public_outputs,
        "docs": list_template_docs(template),
    }


def build_template_schema_revision(template: dict) -> str:
    """Return a stable digest for the AI-facing template schema and guidance."""
    payload = json.dumps(
        build_public_template_schema(template),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def build_template_token_fields(template: dict) -> dict:
    """Issue token metadata for get_template when token protection is enabled."""
    if not config.get_template_token_enabled():
        return {"template_token_required": False}
    max_uses = config.get_template_token_max_uses()
    ttl_seconds = config.get_template_token_ttl_hours() * 3600
    return {
        "template_token_required": True,
        **template_token_store.issue(
            template["name"],
            build_template_schema_revision(template),
            max_uses=max_uses,
            ttl_seconds=ttl_seconds,
        ),
    }


def build_public_execution_result(result: dict) -> dict:
    """Return the public result shape shared by template execution tools."""
    payload = {
        "status": result.get("status", "failed" if result.get("error") else "completed"),
        "outputs": result.get("outputs", {}),
    }

    if result.get("prompt_id") and result.get("status") != "completed":
        payload["run_id"] = result["prompt_id"]
    if result.get("template"):
        payload["template"] = result["template"]
    if result.get("error"):
        payload["error"] = result["error"]
    if result.get("continue_hint"):
        payload["continue_hint"] = result["continue_hint"]
    for field in (
        "details",
        "comfyui_error",
        "error_code",
        "recovery",
        "template_token_remaining_uses",
        "template_token_expires_at",
    ):
        if field in result:
            payload[field] = result[field]

    return payload


def _build_output_ref(scheme: str, source_id: str, output_name: str, index: int) -> str:
    return f"{scheme}://{quote(str(source_id), safe='')}/{quote(output_name, safe='')}/{index}"


def _parse_output_ref(ref: str, expected_scheme: str) -> tuple[str, str, int]:
    parsed = urlparse(ref)
    if parsed.scheme != expected_scheme or not parsed.netloc:
        raise ValueError(f"Expected a {expected_scheme}:// output reference")
    parts = parsed.path.strip("/").split("/")
    if len(parts) != 2:
        raise ValueError(f"Invalid {expected_scheme} output reference")
    try:
        index = int(parts[1])
    except ValueError as e:
        raise ValueError(f"Invalid output index in reference '{ref}'") from e
    return unquote(parsed.netloc), unquote(parts[0]), index


# ── Node binding catalog (api_prompt based) ───────────────

_MISSING = object()


def _is_link_value(value) -> bool:
    """Return whether an api_prompt input value is a link to another node."""
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
    )


def _infer_basic_type(widget_type: str, value, has_options: bool = False) -> str:
    """Map a ComfyUI widget to one of the five basic JSON-ish types."""
    normalized = str(widget_type or "").upper()
    if normalized in ("INT", "FLOAT", "NUMBER"):
        return "number"
    if normalized == "BOOLEAN":
        return "boolean"
    if normalized in ("STRING", "TEXT", "COMBO"):
        return "string"
    if normalized in ("OBJECT", "DICT", "MAP"):
        return "object"
    if normalized in ("ARRAY", "LIST"):
        return "array"

    if has_options:
        return "string"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"


def _widget_catalog_entry(widget_name: str, spec, current_value) -> dict | None:
    """Build one editable widget entry from an object_info input spec."""
    if not _is_widget_input(spec):
        return None

    widget_type = "STRING"
    options = None
    meta: dict = {}
    if isinstance(spec, list) and spec:
        first = spec[0]
        meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        if isinstance(first, list):
            widget_type = "COMBO"
            options = first
        elif isinstance(first, str):
            if first == "COMBO":
                widget_type = "COMBO"
                options = meta.get("options")
            elif first.startswith("COMFY_DYNAMICCOMBO"):
                widget_type = "STRING"
            elif first.startswith(",") and len(first) > 1:
                widget_type = "COMBO"
                options = [part for part in first.split(",") if part]
            else:
                widget_type = first

    normalized_options = None
    if options is not None:
        normalized_options = []
        if isinstance(options, list):
            for option in options:
                if isinstance(option, str):
                    normalized_options.append(option)
                elif isinstance(option, dict) and "key" in option:
                    normalized_options.append(option["key"])
                elif isinstance(option, (int, float)) and not isinstance(option, bool):
                    normalized_options.append(option)

    basic_type = _infer_basic_type(
        widget_type, current_value, has_options=bool(normalized_options)
    )

    entry: dict = {
        "name": str(widget_name),
        "type": basic_type,
        "widget_type": widget_type,
    }
    if current_value is not _MISSING:
        entry["default"] = current_value
    elif "default" in meta:
        entry["default"] = meta["default"]

    for field in ("min", "max", "step"):
        if field in meta:
            entry[field] = meta[field]

    if normalized_options is not None:
        entry["options"] = normalized_options

    return entry


def build_binding_catalog(api_prompt: dict, node_defs: dict | None = None) -> list[dict]:
    """Return bindable nodes/widgets/outputs derived from an api_prompt.

    The api_prompt is ComfyUI's stable execution payload: subgraph-internal
    nodes are already flattened to keys like ``"150:124"`` with their real
    class_type and final input values, so no UI-workflow parsing is needed.
    """
    if not isinstance(api_prompt, dict):
        return []
    node_defs = node_defs if isinstance(node_defs, dict) else {}

    catalog = []
    for api_key, node in api_prompt.items():
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type") or "")
        if class_type in _UI_ONLY_TYPES:
            continue

        node_meta = node.get("_meta") if isinstance(node.get("_meta"), dict) else {}
        title = str(node_meta.get("title") or class_type or api_key)
        values = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        node_def = node_defs.get(class_type)
        if not isinstance(node_def, dict):
            node_def = {}
        input_def = node_def.get("input") if isinstance(node_def.get("input"), dict) else {}

        widgets = []
        seen_widgets = set()
        for section_name in ("required", "optional"):
            section = input_def.get(section_name)
            if not isinstance(section, dict):
                continue
            for widget_name, spec in section.items():
                if widget_name in seen_widgets:
                    continue
                value = values.get(widget_name, _MISSING)
                if value is not _MISSING and _is_link_value(value):
                    continue
                entry = _widget_catalog_entry(widget_name, spec, value)
                if entry is not None:
                    widgets.append(entry)
                    seen_widgets.add(widget_name)

        outputs = []
        out_types = node_def.get("output") or node_def.get("output_types") or []
        out_names = node_def.get("output_name") or node_def.get("output_names") or []
        if isinstance(out_types, list):
            for index, out_type in enumerate(out_types):
                if isinstance(out_type, dict):
                    out_type = out_type.get("type", "")
                out_name = ""
                if isinstance(out_names, list) and index < len(out_names):
                    out_name = str(out_names[index] or "")
                outputs.append({
                    "index": index,
                    "name": out_name,
                    "type": str(out_type or ""),
                })

        catalog.append({
            "api_key": str(api_key),
            "class_type": class_type,
            "title": title,
            "is_subgraph": ":" in str(api_key),
            "widgets": widgets,
            "outputs": outputs,
        })
    return catalog


def _output_type_from_comfy(comfy_type: str) -> str:
    """Map ComfyUI output type to template output type."""
    if comfy_type in ("IMAGE", "LATENT"):
        return "image"
    if comfy_type == "AUDIO":
        return "audio"
    if comfy_type in ("STRING", "TEXT"):
        return "text"
    return "text"


# ── Template CRUD ─────────────────────────────────────────

def is_template_disabled(template: dict) -> bool:
    return bool(template.get("disabled", False))


def list_templates(include_disabled: bool = False) -> list[dict]:
    _ensure_dir()
    templates = []
    for f in sorted(config.get_template_dir().glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            disabled = is_template_disabled(data)
            if disabled and not include_disabled:
                continue
            # title for list display; fall back to description for old templates
            title = data.get("title") or data.get("description", "")
            templates.append({
                "name": data.get("name", f.stem),
                "title": title,
                "disabled": disabled,
                "input_count": len(data.get("inputs", {})),
                "output_count": len(data.get("outputs", {})),
            })
        except Exception as e:
            logger.warning(f"Failed to load template {f}: {e}")
    return templates


def list_public_templates() -> list[dict]:
    """List concise template summaries for AI clients."""
    _ensure_dir()
    templates = []
    for path in sorted(config.get_template_dir().glob("*.json")):
        try:
            template = json.loads(path.read_text(encoding="utf-8"))
            if is_template_disabled(template):
                continue
            templates.append({
                "name": template.get("name", path.stem),
                "title": template.get("title") or template.get("description", ""),
            })
        except Exception as e:
            logger.warning(f"Failed to load template {path}: {e}")
    return templates


def get_template(name: str) -> dict | None:
    try:
        path = _template_path(name)
    except ValueError:
        return None
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.error(f"Failed to load template '{name}': {e}")
        return None


def _write_template(template: dict) -> None:
    """Persist a template dict to its JSON file."""
    path = _template_path(template["name"])
    path.write_text(json.dumps(template, indent=2, ensure_ascii=False), encoding="utf-8")


def list_template_docs(template: dict) -> list[str]:
    """Return doc titles stored on the template itself."""
    docs = template.get("docs")
    if not isinstance(docs, dict):
        return []
    return [str(title) for title in docs.keys() if str(title).strip()]


def read_template_doc(name: str, title: str) -> dict:
    template = get_template(name)
    if not template:
        return {"error": f"Template '{name}' not found"}
    if is_template_disabled(template):
        return {"error": f"Template '{name}' is disabled"}

    docs = template.get("docs") if isinstance(template.get("docs"), dict) else {}
    if title not in docs:
        return {"error": f"Document '{title}' not found in template '{name}'"}

    return {
        "template": name,
        "title": title,
        "content": str(docs.get(title) or ""),
    }


async def update_template_doc(name: str, title: str, content: str, mode: str = "replace") -> dict:
    """Create or update a documentation section stored on the template.

    Args:
        name: Template name.
        title: Documentation section title (e.g. "usage", "tips").
        content: Markdown content to write.
        mode: "replace" to overwrite entirely, "append" to add to the end.
    """
    if mode not in ("replace", "append"):
        return {"error": f"Invalid mode '{mode}', must be 'replace' or 'append'"}

    template = get_template(name)
    if not template:
        return {"error": f"Template '{name}' not found"}
    if is_template_disabled(template):
        return {"error": f"Template '{name}' is disabled"}

    docs = template.get("docs")
    if not isinstance(docs, dict):
        docs = {}
    existing = str(docs.get(title) or "")
    if mode == "append" and existing:
        updated_content = f"{existing}\n{content}"
    else:
        updated_content = str(content)
    docs[title] = updated_content
    template["docs"] = docs

    if title == "title":
        template["title"] = updated_content
    elif title == "description":
        template["description"] = updated_content

    _write_template(template)

    return {
        "template": name,
        "title": title,
        "mode": mode,
        "content": updated_content,
    }


async def _fetch_history_entry(prompt_id: str) -> dict | None:
    history = await _comfyui_client().get_history(prompt_id)
    return history.get(prompt_id)


async def _upload_media_to_input(media_item: dict) -> dict:
    """Download a generated media file from ComfyUI output storage and upload it to input."""
    filename = media_item.get("filename", "") or "pipeline_input.png"
    subfolder = media_item.get("subfolder", "")
    item_type = media_item.get("item_type", "output")
    client = _comfyui_client()
    image_bytes = await client.download_view(filename, subfolder=subfolder, file_type=item_type)
    return await client.upload_image_bytes(filename or "pipeline_input.png", image_bytes)


async def _resolve_output_value(outputs: dict, output_name: str, index: int):
    """Resolve one public output reference to a template parameter value."""
    if output_name not in outputs:
        # Tolerant fallback: if there is exactly one output, use it — refs
        # rebuilt from raw history may carry class-based names instead of the
        # template's public aliases.
        if len(outputs) == 1:
            output_name = next(iter(outputs))
        else:
            available = ", ".join(sorted(outputs)) or "none"
            raise ValueError(
                f"Output '{output_name}' not found. Available outputs: {available}"
            )

    output_data = outputs[output_name]
    texts = output_data.get("text", [])
    if texts:
        if index >= len(texts):
            raise ValueError(f"Text output index {index} out of range for '{output_name}'")
        return texts[index]

    media = output_data.get("media", [])
    if index >= len(media):
        raise ValueError(f"Media output index {index} out of range for '{output_name}'")

    media_item = media[index]
    if media_item.get("type") in {"image", "gif"}:
        upload_result = await _upload_media_to_input(media_item)
        return upload_result.get("name", "")
    return media_item.get("url", "")


async def _resolve_inline_ref(ref: str, step_results: dict | None = None):
    """Resolve a single `result://` or `step://` output reference to a value.

    Dispatches on scheme: `step://` looks up ``step_results[source_step]``;
    `result://` consults the in-memory cache with a history fallback.
    Raises ``ValueError`` on parse/lookup failure; the caller decides whether
    to raise or return an error dict.
    """
    if ref.startswith("step://"):
        source_step, output_name, index = _parse_output_ref(ref, "step")
        if not isinstance(step_results, dict) or source_step not in step_results:
            raise ValueError(f"Step '{source_step}' is unavailable for reference")
        return await _resolve_output_value(step_results[source_step], output_name, index)

    if _looks_like_external_image_source(ref):
        upload_result = await upload_image_source(ref)
        return upload_result.get("name", "")

    prompt_id, output_name, index = _parse_output_ref(ref, "result")
    outputs = _mcp_outputs_cache.get(prompt_id)
    if not isinstance(outputs, dict):
        # Cache miss (e.g. server restarted): rebuild public outputs from the
        # ComfyUI history entry for this prompt.
        entry = await _fetch_history_entry(prompt_id)
        if entry and entry.get("status", {}).get("completed", False):
            _extract_outputs(entry, {}, prompt_id)  # repopulates the cache
            outputs = _mcp_outputs_cache.get(prompt_id)
    if not isinstance(outputs, dict):
        raise ValueError(
            f"Result '{prompt_id}' is unavailable for reference "
            "(not found in history or not completed yet)"
        )
    return await _resolve_output_value(outputs, output_name, index)


# Inline @{ref} markers embedded in parameter string values, e.g.
#   "Caption: @{step://caption/描述/0}. 风格: 动漫"
# External image sources are also accepted, such as @{https://...},
# @{file:///tmp/input.png}, @{/tmp/input.png}, and @{data:image/png;base64,...}.
# Refs are URL-encoded by _build_output_ref, so they never contain `}`.
_INLINE_REF_RE = re.compile(r"@\{(?P<ref>[^{}]+)\}")


def _looks_like_external_image_source(ref: str) -> bool:
    """Return whether *ref* has a supported external image-source shape."""
    value = ref.strip()
    lower = value.lower()
    if lower.startswith(("http://", "https://", "file://", "data:image/")):
        return True
    if re.match(r"^[a-zA-Z]:[\\/]", value) or value.startswith(("/", "\\", "./", "../")):
        return True
    return Path(value).suffix.lower() in _IMAGE_EXTENSIONS or Path(value).is_file()


def _is_resolvable_ref(ref: str) -> bool:
    """Return whether a marker is a result, step, or external image ref."""
    return ref.startswith(("result://", "step://")) or _looks_like_external_image_source(ref)


async def _substitute_string(
    s: str,
    step_results: dict | None = None,
    resolved: dict[str, str] | None = None,
) -> str:
    """Replace every ``@{ref}`` occurrence in *s* with its resolved value.

    Returns *s* unchanged when it contains no inline refs. Resolutions run
    concurrently; each distinct ref is resolved once per call (memoized) so the
    same image is not re-downloaded/re-uploaded multiple times.
    """
    matches = [m for m in _INLINE_REF_RE.finditer(s) if _is_resolvable_ref(m.group("ref"))]
    if not matches:
        return s

    if resolved is None:
        resolved = {}
    pending: list[str] = []
    for m in matches:
        ref = m.group("ref")
        if ref not in resolved and ref not in pending:
            pending.append(ref)

    if pending:
        values = await asyncio.gather(*(_resolve_inline_ref(r, step_results) for r in pending))
        for ref, value in zip(pending, values):
            resolved[ref] = "" if value is None else str(value)

    out: list[str] = []
    last = 0
    for m in matches:
        out.append(s[last:m.start()])
        out.append(resolved[m.group("ref")])
        last = m.end()
    out.append(s[last:])
    return "".join(out)


async def _apply_inline_refs(
    value,
    step_results: dict | None = None,
    resolved: dict[str, str] | None = None,
):
    """Recursively resolve ``@{ref}`` markers inside parameter values.

    Strings are substituted; lists/tuples and dict values are walked; every
    other type (int/float/bool/None/…) is returned unchanged.
    """
    if resolved is None:
        resolved = {}
    if isinstance(value, str):
        return await _substitute_string(value, step_results, resolved)
    if isinstance(value, list):
        return [await _apply_inline_refs(v, step_results, resolved) for v in value]
    if isinstance(value, tuple):
        return tuple(await _apply_inline_refs(v, step_results, resolved) for v in value)
    if isinstance(value, dict):
        return {
            k: await _apply_inline_refs(v, step_results, resolved)
            for k, v in value.items()
        }
    return value




async def run_templates(pipeline: dict, timeout_per_step: float = 300) -> dict:
    """Run multiple templates sequentially; outputs are referenced inline via @{ref}."""
    steps = pipeline.get("steps")
    if not isinstance(steps, list) or not steps:
        return {"error": "pipeline.steps must be a non-empty list"}

    seen_ids = set()
    step_results = {}
    completed_steps = []

    for raw_step in steps:
        if not isinstance(raw_step, dict):
            return {"error": "Each pipeline step must be an object", "steps": completed_steps}

        step_id = str(raw_step.get("id", "")).strip()
        template_name = str(raw_step.get("template", "")).strip()
        params = raw_step.get("params", {})
        template_token = raw_step.get("template_token")

        if not step_id:
            return {"error": "Each pipeline step requires a non-empty id", "steps": completed_steps}
        if step_id in seen_ids:
            return {"error": f"Duplicate pipeline step id '{step_id}'", "steps": completed_steps}
        if not template_name:
            return {"error": f"Pipeline step '{step_id}' requires a template name", "steps": completed_steps}
        if not isinstance(params, dict):
            return {"error": f"Pipeline step '{step_id}' params must be an object", "steps": completed_steps}

        seen_ids.add(step_id)

        result = await execute_template(
            template_name,
            params,
            wait=True,
            timeout=timeout_per_step,
            step_results=step_results,
            template_token=template_token,
            enforce_template_token=True,
        )
        step_record = {
            "id": step_id,
            "template": template_name,
            **build_public_execution_result(result),
        }
        if result.get("error"):
            completed_steps.append(step_record)
            failed = {
                "status": "failed",
                "failed_step": step_id,
                "error": result["error"],
                "steps": completed_steps,
            }
            for field in ("details", "comfyui_error"):
                if result.get(field) is not None:
                    failed[field] = result[field]
            return failed

        prompt_id = result.get("prompt_id", "")
        step_results[step_id] = _mcp_outputs_cache.get(prompt_id, {})
        completed_steps.append(step_record)

    return {
        "status": "completed",
        "steps": completed_steps,
    }


def _normalize_inputs(inputs: dict | None) -> dict:
    """Validate and normalize editor-defined inputs."""
    if inputs is None:
        return {}
    if not isinstance(inputs, dict):
        raise ValueError("inputs must be an object")
    normalized = {}
    for label, meta in inputs.items():
        if not isinstance(meta, dict):
            raise ValueError(f"Input '{label}' must be an object")
        api_key = str(meta.get("api_key") or "").strip()
        widget = str(meta.get("widget") or "").strip()
        if not api_key or not widget:
            raise ValueError(f"Input '{label}' requires api_key and widget")
        entry = {
            "api_key": api_key,
            "widget": widget,
            "type": str(meta.get("type") or "STRING"),
        }
        for field in ("default", "options", "min", "max", "step", "auto_random", "widget_type"):
            if field in meta:
                entry[field] = meta[field]
        normalized[str(label)] = entry
    return normalized


def _normalize_outputs(outputs: dict | None) -> dict:
    """Validate and normalize editor-defined outputs (node level)."""
    if outputs is None:
        return {}
    if not isinstance(outputs, dict):
        raise ValueError("outputs must be an object")
    normalized = {}
    for label, meta in outputs.items():
        if not isinstance(meta, dict):
            raise ValueError(f"Output '{label}' must be an object")
        api_key = str(meta.get("api_key") or "").strip()
        if not api_key:
            raise ValueError(f"Output '{label}' requires api_key")
        entry = {
            "api_key": api_key,
            "type": str(meta.get("type") or "unknown"),
            "comfy_type": str(meta.get("comfy_type") or "unknown"),
            "title": str(meta.get("title") or label),
        }
        normalized[str(label)] = entry
    return normalized


def _normalize_docs(docs: dict | None) -> dict:
    if docs is None:
        return {}
    if not isinstance(docs, dict):
        raise ValueError("docs must be an object")
    return {str(title): str(content or "") for title, content in docs.items() if str(title).strip()}


def _apply_input_defaults(api_prompt: dict, inputs: dict) -> dict:
    """Copy api_prompt with editor-defined input defaults applied.

    Keeps the stored api_prompt aligned with the default values shown to MCP
    clients, so omitting a parameter runs with the advertised default.
    """
    prompt = copy.deepcopy(api_prompt)
    for meta in (inputs or {}).values():
        if not isinstance(meta, dict) or "default" not in meta:
            continue
        api_key = str(meta.get("api_key") or "")
        widget = str(meta.get("widget") or "")
        node = prompt.get(api_key)
        if not api_key or not widget or not isinstance(node, dict):
            continue
        node_inputs = node.get("inputs")
        if isinstance(node_inputs, dict):
            node_inputs[widget] = meta["default"]
    return prompt


async def save_template(
    name: str,
    *,
    workflow: dict | None = None,
    api_prompt: dict | None = None,
    inputs: dict | None = None,
    outputs: dict | None = None,
    title: str = "",
    description: str = "",
    docs: dict | None = None,
    disabled: bool = False,
) -> dict:
    _ensure_dir()
    _template_path(name)  # Validate the name before doing any work
    if not isinstance(api_prompt, dict) or not api_prompt:
        raise ValueError("api_prompt is required (create templates from the frontend editor)")
    normalized_inputs = _normalize_inputs(inputs)
    template = {
        "schema_version": 2,
        "name": name,
        "title": str(title or ""),
        "description": str(description or ""),
        "disabled": bool(disabled),
        "docs": _normalize_docs(docs),
        "api_prompt": _apply_input_defaults(api_prompt, normalized_inputs),
        "inputs": normalized_inputs,
        "outputs": _normalize_outputs(outputs),
    }
    if isinstance(workflow, dict):
        template["workflow"] = workflow
    _write_template(template)
    return template


def update_template(name: str, updates: dict) -> dict | None:
    template = get_template(name)
    if not template:
        return None
    if "workflow" in updates and isinstance(updates["workflow"], dict):
        template["workflow"] = updates["workflow"]
    if "api_prompt" in updates and isinstance(updates["api_prompt"], dict):
        template["api_prompt"] = updates["api_prompt"]
    if "outputs" in updates:
        template["outputs"] = _normalize_outputs(updates["outputs"])
    if "inputs" in updates:
        template["inputs"] = _normalize_inputs(updates["inputs"])
    if "docs" in updates:
        template["docs"] = _normalize_docs(updates["docs"])
    if "title" in updates:
        template["title"] = str(updates["title"] or "")
    if "description" in updates:
        template["description"] = str(updates["description"] or "")
    if "disabled" in updates:
        template["disabled"] = bool(updates["disabled"])
    if (
        "inputs" in updates
        and isinstance(template.get("api_prompt"), dict)
        and isinstance(template.get("inputs"), dict)
    ):
        template["api_prompt"] = _apply_input_defaults(template["api_prompt"], template["inputs"])
    template["schema_version"] = 2
    _write_template(template)
    return template


def delete_template(name: str) -> bool:
    try:
        path = _template_path(name)
    except ValueError:
        return False
    if path.exists():
        path.unlink()
        return True
    return False


# ── Execution ─────────────────────────────────────────────

def _is_widget_input(spec) -> bool:
    """Check if an input spec describes a widget (not a data connection).

    Widget inputs have specs like:
    - ["INT", {"default": 0, "min": 0, "max": 4096}]  → widget
    - [["option1", "option2"]]  → combo widget
    - ["FLOAT", {"default": 1.0}]  → widget
    - ["STRING", {"multiline": True}]  → widget
    - ["BOOLEAN", {"default": True}]  → widget
    - ["COMFY_DYNAMICCOMBO_V3", {...}]  → dynamic combo widget (e.g. RTX resize_type)
    - "MODEL"  → data connection (just a type string)
    - ["MODEL"]  → data connection (single-element list with a type string that's not a basic type)
    """
    if isinstance(spec, str):
        return False  # Simple type name = data connection
    if isinstance(spec, list) and len(spec) >= 1:
        first = spec[0]
        if isinstance(first, str):
            # Basic widget types
            if first in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"):
                return True
            # Dynamic combo widget (e.g. RTX nodes' resize_type)
            if first.startswith("COMFY_DYNAMICCOMBO"):
                return True
            # Combo: list of options
            if first.startswith(","):
                return True
            return False  # Type name like "MODEL", "IMAGE" = data connection
        if isinstance(first, list):
            return True  # Combo options list
    return False


async def _enforce_queue_capacity(client) -> dict | None:
    """Reject the run if the ComfyUI queue is at capacity.

    Reads ``max_concurrency`` from config (<= 0 means unlimited → returns None).
    Counts ``queue_running`` + ``queue_pending``. If that total is >= the limit,
    returns an error dict (status ``queue_full``) so the caller can surface it
    without submitting. If the queue probe fails, logs a warning and returns
    None (best-effort: never block execution on a transient queue error).
    """
    max_concurrency = config.get_max_concurrency()
    if max_concurrency <= 0:  # -1 / 0 = unlimited
        return None
    try:
        queue_data = await client.get_queue()
    except Exception as e:
        logger.warning(f"[Template] queue capacity check failed, proceeding: {e}")
        return None
    running = len(queue_data.get("queue_running", []))
    pending = len(queue_data.get("queue_pending", []))
    in_flight = running + pending
    if in_flight >= max_concurrency:
        logger.info(
            f"[Template] queue at capacity ({in_flight}/{max_concurrency}); rejecting run"
        )
        return {
            "status": "queue_full",
            "error": (
                f"ComfyUI queue is at capacity: {in_flight} task(s) in flight "
                f"(running={running}, pending={pending}), max_concurrency={max_concurrency}. "
                "Retry later."
            ),
            "max_concurrency": max_concurrency,
            "running": running,
            "pending": pending,
        }
    return None


def _iter_history_messages(status: dict):
    """Yield ``(event_type, event_data)`` pairs from a history status payload."""
    messages = status.get("messages") if isinstance(status, dict) else None
    if not isinstance(messages, list):
        return
    for item in messages:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            yield str(item[0]), item[1]
        elif isinstance(item, dict):
            yield str(item.get("type") or item.get("event") or ""), item.get("data")


def _format_execution_error(status: dict, prompt_id: str) -> dict:
    """Build a failed result that preserves ComfyUI's complete error payload.

    ComfyUI reports node-level failures in ``history[prompt_id]["status"]["messages"]``
    as ``["execution_error", {node_id, node_type, exception_type,
    exception_message, traceback, ...}]``. Keep both a readable summary and the
    full original payload (messages, tracebacks, node inputs/outputs).
    """
    messages = status.get("messages", []) if isinstance(status, dict) else []
    errors = []
    for event_type, data in _iter_history_messages(status):
        if event_type in ("execution_error", "execution_interrupted"):
            entry = {"event": event_type}
            if isinstance(data, dict):
                entry.update(data)
            errors.append(entry)

    error_text = "Execution failed"
    if errors:
        first = errors[0]
        event = first.get("event")
        node_id = first.get("node_id")
        node_type = first.get("node_type")
        location = ""
        if node_id:
            location = f" at node {node_id}"
            if node_type:
                location += f" ({node_type})"
        if event == "execution_interrupted":
            error_text = f"ComfyUI execution interrupted{location}"
        else:
            label = first.get("exception_type") or "Error"
            detail = str(first.get("exception_message") or "").strip() or "no exception message"
            error_text = f"ComfyUI execution failed{location}: {label}: {detail}"

    return {
        "status": "failed",
        "error": error_text,
        "prompt_id": prompt_id,
        "details": messages,
        "comfyui_error": {
            "prompt_id": prompt_id,
            "status_str": status.get("status_str") if isinstance(status, dict) else None,
            "completed": status.get("completed") if isinstance(status, dict) else None,
            "errors": errors,
            "messages": messages,
        },
    }


def _format_prompt_rejection(status_code: int, body) -> dict:
    """Build a failed result preserving ComfyUI's /prompt rejection payload.

    ComfyUI responds to invalid prompts with ``{"error": {...}, "node_errors":
    {node_id: {"class_type": ..., "errors": [...]}}}``. Surface the error type,
    message and every node error, and keep the raw body for callers.
    """
    error_obj = body.get("error") if isinstance(body, dict) else body
    error_type = None
    message = ""
    details = ""
    if isinstance(error_obj, dict):
        error_type = error_obj.get("type")
        message = str(error_obj.get("message") or "").strip()
        details = str(error_obj.get("details") or "").strip()
    elif error_obj:
        message = str(error_obj).strip()

    node_errors = body.get("node_errors") if isinstance(body, dict) else None
    node_lines = []
    if isinstance(node_errors, dict):
        for node_id, info in node_errors.items():
            if not isinstance(info, dict):
                node_lines.append(f"node {node_id}: {info}")
                continue
            class_type = info.get("class_type") or ""
            label = f"node {node_id}"
            if class_type:
                label += f" ({class_type})"
            err_list = info.get("errors")
            if isinstance(err_list, list) and err_list:
                for err in err_list:
                    if not isinstance(err, dict):
                        node_lines.append(f"{label}: {err}")
                        continue
                    err_msg = str(err.get("message") or "").strip() or "error"
                    err_details = str(err.get("details") or "").strip()
                    line = f"{label}: {err_msg}"
                    if err_details:
                        line += f" - {err_details}"
                    node_lines.append(line)
            else:
                node_lines.append(f"{label}: {json.dumps(info, ensure_ascii=False)}")

    headline = f"ComfyUI rejected the prompt (HTTP {status_code})"
    if error_type:
        headline += f" [{error_type}]"
    segments = [headline]
    if message:
        segments.append(message)
    if details:
        segments.append(details)
    segments.extend(node_lines)

    comfyui_error = {
        "http_status": status_code,
        "error": error_obj,
        "node_errors": node_errors,
    }
    return {
        "status": "failed",
        "error": " - ".join(segments),
        "details": body,
        "comfyui_error": comfyui_error,
    }


async def _wait_for_result(
    prompt_id: str,
    outputs: dict,
    timeout: float,
    *,
    template_name: str | None = None,
) -> dict:
    """Poll /history until the prompt completes or times out."""
    interval = 1.0  # poll interval in seconds
    checked_queue = False
    client = _comfyui_client()
    start = time.monotonic()
    deadline = start + timeout
    while time.monotonic() < deadline:
        elapsed = time.monotonic() - start
        try:
            history = await client.get_history(prompt_id)
            if prompt_id in history:
                entry = history[prompt_id]
                status = entry.get("status", {})
                if status.get("completed", False):
                    return _extract_outputs(entry, outputs, prompt_id)
                if status.get("status_str") == "error" or status.get("status_str") == "interrupted":
                    return _format_execution_error(status, prompt_id)
            elif elapsed >= 3.0 and not checked_queue:
                # After 3s, check if the prompt is in the queue.
                checked_queue = True
                try:
                    queue_data = await client.get_queue()
                    queue_ids = set()
                    for item in queue_data.get("queue_pending", []):
                        if isinstance(item, list) and len(item) >= 2:
                            queue_ids.add(item[1])
                    for item in queue_data.get("queue_running", []):
                        if isinstance(item, list) and len(item) >= 2:
                            queue_ids.add(item[1])
                    if prompt_id not in queue_ids:
                        return {"error": f"Prompt '{prompt_id}' not found in queue or history",
                                "prompt_id": prompt_id}
                except Exception:
                    pass  # Queue check failed, continue polling.
        except Exception as e:
            logger.warning(f"Poll error: {e}")
        await asyncio.sleep(interval)
    return _build_timeout_result(
        prompt_id,
        timeout,
        template_name=template_name,
    )


def _extract_outputs(entry: dict, outputs: dict, prompt_id: str) -> dict:
    """Extract output values from a completed history entry.

    If outputs are configured, only return those nodes.
    Otherwise return all nodes with output data.
    """
    output_data = entry.get("outputs", {})

    # Build node_id → name mapping
    prompt_data = entry.get("prompt", [])
    node_names = {}
    if isinstance(prompt_data, list) and len(prompt_data) >= 3:
        prompt_nodes = prompt_data[2]
        if isinstance(prompt_nodes, dict):
            for nid, node_info in prompt_nodes.items():
                node_names[str(nid)] = node_info.get("class_type", f"node_{nid}")

    output_meta_by_node_id = {}
    output_aliases = build_public_output_names(outputs)
    for output_name, output_meta in outputs.items():
        # Match by api_key (the node's key in history, e.g. "150:124" inside a
        # subgraph); fall back to node_id for older templates.
        key = output_meta.get("api_key", output_meta.get("node_id"))
        if key is None:
            continue
        output_meta_by_node_id[str(key)] = {
            "output_name": output_name,
            "public_name": output_aliases.get(output_name, output_name),
            "title": output_meta.get("title", ""),
            "node_id": output_meta.get("node_id"),
        }

    # If outputs are configured, only include those nodes
    if outputs:
        target_node_ids = {str(v.get("api_key", v.get("node_id"))) for v in outputs.values()}
    else:
        target_node_ids = set(output_data.keys())

    result = {}
    public_outputs = {}
    for node_id, node_output in output_data.items():
        if not node_output:
            continue
        if node_id not in target_node_ids:
            continue
        output_meta = output_meta_by_node_id.get(node_id, {})
        name = output_meta.get("output_name") or node_names.get(node_id, f"node_{node_id}")
        public_name = output_meta.get("public_name") or _clean_public_name(name) or "output"

        # Build simplified media entries (images, audio, gifs, etc.)
        base_url = _comfyui_public_url.get() or config.get_comfyui_public_url()
        media_urls = []
        for media_key in ("images", "audio", "gifs"):
            items = node_output.get(media_key) or []
            for item in items:
                filename = item.get("filename", "")
                subfolder = item.get("subfolder", "")
                item_type = item.get("type", "output")
                media_type = item.get("mediaType", media_key.rstrip("s"))  # "image", "audio", "gif"
                query = urlencode({
                    "filename": filename,
                    "subfolder": subfolder,
                    "type": item_type,
                })
                url = f"{base_url}/view?{query}"
                media_urls.append({
                    "url": url,
                    "type": media_type,
                    "filename": filename,
                    "subfolder": subfolder,
                    "item_type": item_type,
                })
        output_entry = {}
        if node_output.get("text"):
            output_entry["text"] = node_output["text"]
        if media_urls:
            output_entry["media"] = media_urls

        public_result = {}
        texts = node_output.get("text", [])
        if texts:
            if len(texts) == 1:
                public_result = {
                    "type": "text",
                    "value": texts[0],
                    "ref": _build_output_ref("result", prompt_id, public_name, 0),
                }
            else:
                public_result = {
                    "type": "text_list",
                    "items": [
                        {
                            "value": text,
                            "ref": _build_output_ref("result", prompt_id, public_name, index),
                        }
                        for index, text in enumerate(texts)
                    ],
                }
        if media_urls:
            public_items = [
                {
                    "type": item.get("type", "media"),
                    "url": item.get("url", ""),
                    "ref": _build_output_ref("result", prompt_id, public_name, index),
                }
                for index, item in enumerate(media_urls)
            ]
            public_result = public_items[0] if len(public_items) == 1 else {
                "type": f"{public_items[0]['type']}_list",
                "items": public_items,
            }
            first_media = public_items[0]
            media_type = first_media.get("type", "media")
            media_url = first_media.get("url", "")
            if media_type in ("image", "gif"):
                public_result["markdown"] = f"![{public_name}]({media_url})"
            elif media_type == "audio":
                public_result["markdown"] = f"[{public_name}]({media_url})"

        result[public_name] = public_result
        public_outputs[public_name] = output_entry

    result_payload = {
        "status": "completed",
        "prompt_id": prompt_id,
        "outputs": result,
    }
    _cache_outputs(prompt_id, public_outputs)
    return result_payload


def _coerce_param_value(value, input_type: str):
    """Best-effort coercion of a parameter value to its declared input type.

    AI clients frequently send numbers/booleans as strings; ComfyUI would then
    fail with an obscure node validation error. Raises ValueError with a clear
    message when the value cannot be interpreted.
    """
    t = str(input_type or "").upper()
    if t == "INT":
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str) and value.strip():
            return int(float(value.strip()))
        raise ValueError(f"expected an integer, got {value!r}")
    if t == "FLOAT":
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str) and value.strip():
            return float(value.strip())
        raise ValueError(f"expected a number, got {value!r}")
    if t == "NUMBER":
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str) and value.strip():
            text = value.strip()
            try:
                return int(text)
            except ValueError:
                return float(text)
        raise ValueError(f"expected a number, got {value!r}")
    if t == "STRING":
        return value if isinstance(value, str) else str(value)
    if t == "OBJECT":
        if isinstance(value, str) and value.strip():
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"expected an object, got {value!r}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"expected an object, got {value!r}")
        return value
    if t == "ARRAY":
        if isinstance(value, str) and value.strip():
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"expected an array, got {value!r}") from exc
        if not isinstance(value, list):
            raise ValueError(f"expected an array, got {value!r}")
        return value
    if t == "BOOLEAN":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
                return False
        raise ValueError(f"expected a boolean, got {value!r}")
    return value


def _validate_and_coerce_params(inputs: dict, params: dict) -> tuple[dict, str | None]:
    """Validate parameter names against template inputs and coerce types.

    Returns (coerced_params, error_message). Unknown parameter names produce an
    error listing the valid ones so AI clients can self-correct.
    """
    known = set(inputs) | {_SEED_INPUT_NAME}
    unknown = [p for p in params if p not in known]
    if unknown:
        available = ", ".join(sorted(n for n in inputs if n != _SEED_INPUT_NAME)) or "none"
        return params, (
            f"Unknown parameter(s): {', '.join(unknown)}. "
            f"Valid parameters: {available}. "
            "Call get_template to see the current input schema."
        )

    coerced = {}
    errors = []
    for name, value in params.items():
        meta = inputs.get(name)
        if not meta:
            coerced[name] = value
            continue
        try:
            coercion_type = meta.get("widget_type") or meta.get("type", "")
            coerced[name] = _coerce_param_value(value, coercion_type)
        except (ValueError, TypeError) as e:
            errors.append(f"'{name}': {e}")
    if errors:
        return params, "Invalid parameter value(s): " + "; ".join(errors)
    return coerced, None


def _inject_widget_values(api_prompt_data: dict, inputs: dict, params: dict) -> dict:
    """Inject user parameters into pre-converted API prompt.

    The API prompt is already in the correct format - we just need to replace widget values.
    """
    api_prompt = copy.deepcopy(api_prompt_data)

    for param_name, value in params.items():
        if param_name not in inputs:
            continue
        inp = inputs[param_name]
        # api_key matches the node's key in the converted api_prompt — for a
        # node inside a subgraph this is "<instance>:<internal>" (e.g. "150:124").
        # Older templates without api_key fall back to str(node_id).
        api_key = str(inp.get("api_key") or inp["node_id"])
        widget_name = inp["widget"]

        if api_key in api_prompt:
            api_prompt[api_key]["inputs"][widget_name] = value

    return api_prompt


async def execute_template(
    name: str,
    params: dict,
    wait: bool = True,
    timeout: float = 300,
    step_results: dict | None = None,
    template_token: str | None = None,
    enforce_template_token: bool = False,
) -> dict:
    """Execute a template with given parameters.

    Args:
        name: Template name.
        params: Parameter values to apply.
        wait: If True, poll for results and return them directly.
        timeout: Max seconds to wait for completion (only when wait=True).
        template_token: Token returned by get_template when protection is enabled.
        enforce_template_token: Apply MCP template token policy to this execution.
    """
    logger.info(f"[Template] execute_template: {name}, params={params}, wait={wait}")
    template = get_template(name)
    if not template:
        logger.warning(f"[Template] not found: {name}")
        return {"error": f"Template '{name}' not found"}
    if is_template_disabled(template):
        logger.warning(f"[Template] disabled: {name}")
        return {"error": f"Template '{name}' is disabled"}

    token_required = enforce_template_token and config.get_template_token_enabled()
    token_max_uses = config.get_template_token_max_uses()
    token_ttl_seconds = config.get_template_token_ttl_hours() * 3600
    schema_revision = build_template_schema_revision(template) if token_required else ""
    if token_required:
        token_error = template_token_store.validate(
            template_token,
            name,
            schema_revision,
            max_uses=token_max_uses,
            ttl_seconds=token_ttl_seconds,
        )
        if token_error:
            return token_error

    inputs = template.get("inputs", {})
    outputs = template.get("outputs", {})
    auto_random_names = _auto_random_input_names(inputs)
    params = {
        **{
            input_name: secrets.randbelow(_MAX_COMFY_SEED + 1)
            for input_name in auto_random_names
        },
        **dict(params),
    }

    # Inline @{ref} substitution — resolve references embedded inside string
    # parameter values (e.g. "Caption: @{step://caption/描述/0}"). Supports both
    # result:// (cache/history) and step:// (step_results, passed by run_templates).
    new_params = {}
    resolved_refs: dict[str, str] = {}
    for k, v in params.items():
        try:
            new_params[k] = await _apply_inline_refs(v, step_results, resolved_refs)
        except Exception as e:
            return {"error": f"Failed to resolve inline reference in '{k}': {e}"}
    params = new_params

    params, param_error = _validate_and_coerce_params(inputs, params)
    if param_error:
        return {"error": param_error, "template": name}

    # Generate API prompt
    api_prompt_data = template.get("api_prompt")
    if not api_prompt_data:
        return {"error": "Template missing api_prompt. Please refresh the template in the frontend."}
    api_prompt = _inject_widget_values(api_prompt_data, inputs, params)

    # Workflow UI JSON is stored opaquely for image metadata embedding only;
    # no value injection is performed so ComfyUI format changes never affect it.
    ui_workflow = template.get("workflow") if config.get_embed_workflow_metadata() else None

    # Submit to ComfyUI
    client = _comfyui_client()
    capacity_error = await _enforce_queue_capacity(client)
    if capacity_error:
        return capacity_error

    token_reservation = None
    if token_required:
        token_reservation, token_error = template_token_store.reserve(
            template_token,
            name,
            schema_revision,
            max_uses=token_max_uses,
            ttl_seconds=token_ttl_seconds,
        )
        if token_error:
            return token_error
    try:
        result = await client.queue_prompt(api_prompt, workflow=ui_workflow)
    except httpx.HTTPStatusError as e:
        template_token_store.release(template_token, token_reservation)
        try:
            error_body = e.response.json()
        except Exception:
            error_body = e.response.text
        logger.error(f"[Template] ComfyUI rejected prompt ({e.response.status_code}): {error_body}")
        return _format_prompt_rejection(e.response.status_code, error_body)
    except Exception:
        template_token_store.release(template_token, token_reservation)
        raise

    prompt_id = result.get("prompt_id")
    if not prompt_id:
        template_token_store.release(template_token, token_reservation)
        logger.error(f"[Template] Failed to queue prompt: {result}")
        return {"status": "failed", "error": "Failed to queue prompt",
                "details": result, "comfyui_error": result}

    token_result = {}
    if token_required and template_token and token_reservation:
        token_result = template_token_store.commit(template_token, token_reservation)

    logger.info(f"[Template] Prompt queued: {prompt_id}")

    if not wait:
        return {
            "prompt_id": prompt_id,
            "status": "queued",
            "template": name,
            "params": params,
            **token_result,
        }

    # Poll for completion
    result = await _wait_for_result(
        prompt_id,
        outputs,
        timeout,
        template_name=name,
    )
    result.update(token_result)
    logger.info(f"[Template] Execution completed: {result.get('status', 'unknown')}")
    return result


async def get_template_outputs(
    prompt_id: str,
    outputs: dict,
    wait: bool = False,
    timeout: float = 300,
    *,
    template_name: str | None = None,
) -> dict:
    """Fetch execution results and extract output values.

    If wait is True, poll until completion or timeout.
    """
    if wait:
        return await _wait_for_result(
            prompt_id,
            outputs,
            timeout,
            template_name=template_name,
        )

    history = await _comfyui_client().get_history(prompt_id)

    if prompt_id not in history:
        return {"status": "pending", "prompt_id": prompt_id}

    entry = history[prompt_id]
    status = entry.get("status", {})
    if status.get("status_str") in ("error", "interrupted"):
        return _format_execution_error(status, prompt_id)
    if not status.get("completed", False):
        return {"status": "running", "prompt_id": prompt_id}

    return _extract_outputs(entry, outputs, prompt_id)
