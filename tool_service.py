"""Shared tool execution layer used by both MCP tools and the HTTP tool API.

Every function returns a :class:`ToolResult` carrying the payload, HTTP status,
and content type. MCP wrappers (``server.py``) serialize the payload as text;
HTTP routes (``routes.py``) return the payload with the matching status code.
Keeping all validation, logging-independent execution, and error classification
here guarantees that both entry points have identical behavior.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

try:
    from .comfyui_client import ComfyUIClient
    from .authoring_guide import build_template_authoring_guide
    from . import config, template_manager
except ImportError:
    from comfyui_client import ComfyUIClient
    from authoring_guide import build_template_authoring_guide
    import config
    import template_manager

logger = logging.getLogger(__name__)

UPLOAD_IMAGE_TIP = (
    "优先直接在模板 params 中使用图片 ref，不必先调用 upload_image。"
    "新本地图片：{\"image\": \"@{C:/images/input.png}\"}；"
    "file URI：{\"image\": \"@{file:///C:/images/input.png}\"}；"
    "远程图片：{\"image\": \"@{https://example.com/input.png}\"}；"
    "Base64：{\"image\": \"@{data:image/png;base64,...}\"}；"
    "模板结果：run_template 用 @{result://<run-id>/<output>/0}，"
    "run_templates 用 @{step://<step-id>/<output>/0}。"
    "直接图片 ref 会自动缓存到 input/mcp_cache。"
)

_JSON_CONTENT_TYPE = "application/json"
_MARKDOWN_CONTENT_TYPE = "text/markdown"


@dataclass
class ToolResult:
    """Structured result shared by MCP and HTTP adapters."""

    payload: Any
    status: int = 200
    content_type: str = _JSON_CONTENT_TYPE
    pretty: bool = False
    extra: dict = field(default_factory=dict)


def default_client() -> ComfyUIClient:
    return ComfyUIClient(
        base_url=config.get_comfyui_api_url(),
        headers=config.get_comfyui_headers(),
    )


def format_upload_result(result: dict) -> dict:
    """Expose only the path accepted by template image inputs plus guidance."""
    image = str(result.get("name", "") or "")
    if not image:
        raise ValueError("ComfyUI upload response did not include an image path")
    return {"image": image, "tip": UPLOAD_IMAGE_TIP}


def filter_models(models: list[str], keywords: str) -> list[str]:
    """Filter model names using case-insensitive AND/OR substring matching."""
    expression = (keywords or "").strip().lower()
    if not expression:
        return models
    branches = []
    for branch in expression.split("|"):
        terms = [term for term in branch.replace("&", " ").split() if term]
        if terms:
            branches.append(terms)
    if not branches:
        return models
    return [model for model in models if any(all(term in model.lower() for term in terms) for terms in branches)]


def _status_from_message(message: str) -> int:
    """Classify a domain error message into an HTTP status code."""
    err = str(message or "")
    lower = err.lower()
    if "invalid mode" in lower or err.startswith("Invalid "):
        return 400
    if "is disabled" in lower:
        return 403
    if "not found" in lower:
        return 404
    if "token" in lower:
        return 403
    return 400


def _execution_status(payload: dict) -> int:
    """Classify one public execution result into an HTTP status code."""
    status = str(payload.get("status") or "")
    err = str(payload.get("error") or "")
    lower = err.lower()
    error_code = str(payload.get("error_code") or "")

    if status in {"completed", "queued", "timeout", "pending", "running"}:
        return 200
    if status == "queue_full" or "comfyui queue is at capacity" in lower:
        return 429
    if error_code.startswith("TEMPLATE_TOKEN_"):
        return 403
    if "template token" in lower:
        return 403
    if "is disabled" in lower:
        return 403
    if err.startswith("Template '") and "not found" in lower:
        return 404
    if (
        err.startswith("Unknown parameter")
        or err.startswith("Invalid parameter")
        or err.startswith("Invalid params JSON")
        or err.startswith("Invalid pipeline JSON")
        or err.lower().startswith("pipeline")
        or "pipeline step" in lower
    ):
        return 400
    if (
        "execution failed" in lower
        or "not found in queue or history" in lower
        or "failed to queue prompt" in lower
        or err.startswith("ComfyUI error")
    ):
        return 502
    return 502 if status == "failed" else 400


# ── Individual tools ───────────────────────────────────────


async def list_templates() -> ToolResult:
    try:
        templates = template_manager.list_public_templates()
        return ToolResult({"templates": templates})
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)


async def get_template(name: str) -> ToolResult:
    try:
        template = template_manager.get_template(name)
        if not template:
            return ToolResult({"error": f"Template '{name}' not found"}, status=404)
        if template_manager.is_template_disabled(template):
            return ToolResult({"error": f"Template '{name}' is disabled"}, status=403)
        schema = template_manager.build_public_template_schema(template)
        schema.update(template_manager.build_template_token_fields(template))
        return ToolResult(schema)
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)


async def read_template_doc(name: str, title: str) -> ToolResult:
    try:
        result = template_manager.read_template_doc(name, title)
        if result.get("error"):
            return ToolResult(result, status=_status_from_message(result["error"]))
        return ToolResult(result)
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)


async def update_template_doc(name: str, title: str, content: str, mode: str = "replace") -> ToolResult:
    if not config.get_update_doc_enabled():
        return ToolResult(
            {"error": "update_template_doc is disabled. Enable it in MCP Server settings."},
            status=403,
        )
    try:
        result = await template_manager.update_template_doc(name, title, content, mode)
        if result.get("error"):
            return ToolResult(result, status=_status_from_message(result["error"]))
        return ToolResult(result)
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)


async def get_template_authoring_guide() -> ToolResult:
    if not config.get_template_authoring_guide_enabled():
        return ToolResult(
            {
                "error": "get_template_authoring_guide is disabled. "
                "Enable it in MCP Server settings."
            },
            status=403,
        )
    try:
        return ToolResult(
            build_template_authoring_guide(),
            content_type=_MARKDOWN_CONTENT_TYPE,
        )
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)


async def upload_image(source: str, client: ComfyUIClient | None = None) -> ToolResult:
    client = client or default_client()
    try:
        result = await template_manager.upload_image_source(source, client=client)
        return ToolResult(format_upload_result(result))
    except Exception as e:
        status = 400 if isinstance(e, ValueError) else 500
        return ToolResult({"error": str(e), "tip": UPLOAD_IMAGE_TIP}, status=status)


async def list_models(
    folder: str = "",
    keywords: str = "",
    client: ComfyUIClient | None = None,
) -> ToolResult:
    client = client or default_client()
    folder = str(folder or "").strip().strip("/")
    keywords = str(keywords or "")
    try:
        if not folder:
            folders = await client.list_model_folders()
            return ToolResult({"folders": folders})
        models = await client.list_models(folder)
        if keywords:
            models = filter_models(models, keywords)
        return ToolResult({"folder": folder, "models": models})
    except Exception as e:
        return ToolResult({"error": str(e), "folder": folder}, status=500)


async def run_template(
    name: str,
    params,
    wait: bool = True,
    template_token: str | None = None,
) -> ToolResult:
    if isinstance(params, str):
        try:
            parameters = json.loads(params)
        except json.JSONDecodeError as e:
            return ToolResult({"error": f"Invalid params JSON: {e}"}, status=400)
    elif isinstance(params, dict):
        parameters = params
    else:
        return ToolResult(
            {"error": "params must be a JSON object or a JSON object string"},
            status=400,
        )
    if not isinstance(parameters, dict):
        return ToolResult({"error": "params must be a JSON object"}, status=400)

    try:
        result = await template_manager.execute_template(
            name,
            parameters,
            wait=bool(wait),
            timeout=config.get_run_template_timeout(),
            template_token=template_token,
            enforce_template_token=True,
        )
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)
    payload = template_manager.build_public_execution_result(result)
    return ToolResult(payload, status=_execution_status(payload), pretty=True)


async def run_templates(
    pipeline,
    timeout_per_step: float | None = None,
) -> ToolResult:
    if isinstance(pipeline, str):
        try:
            pipeline_data = json.loads(pipeline)
        except json.JSONDecodeError as e:
            return ToolResult({"error": f"Invalid pipeline JSON: {e}"}, status=400)
    elif isinstance(pipeline, dict):
        pipeline_data = pipeline
    else:
        return ToolResult(
            {"error": "pipeline must be a JSON object or a JSON object string"},
            status=400,
        )

    effective_timeout = (
        float(timeout_per_step)
        if timeout_per_step and float(timeout_per_step) > 0
        else config.get_run_template_timeout()
    )
    try:
        result = await template_manager.run_templates(
            pipeline_data, timeout_per_step=effective_timeout
        )
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)
    status = _execution_status(result) if result.get("error") else 200
    return ToolResult(result, status=status)


async def get_template_result(
    name: str,
    run_id: str,
    wait: bool = False,
    timeout: float | None = None,
) -> ToolResult:
    effective_timeout = float(timeout) if timeout is not None else config.get_run_template_timeout()
    try:
        template = template_manager.get_template(name)
        if not template:
            return ToolResult({"error": f"Template '{name}' not found"}, status=404)
        if template_manager.is_template_disabled(template):
            return ToolResult({"error": f"Template '{name}' is disabled"}, status=403)
        outputs = template.get("outputs", {})
        result = await template_manager.get_template_outputs(
            run_id,
            outputs,
            wait=bool(wait),
            timeout=effective_timeout,
            template_name=name,
        )
    except Exception as e:
        return ToolResult({"error": str(e)}, status=500)
    payload = template_manager.build_public_execution_result(result)
    return ToolResult(payload, status=_execution_status(payload), pretty=True)


# ── Generic dispatch + argument validation ─────────────────


# tool name -> ((argument name, kind, required), ...)
# kind: "string" | "bool" | "float" | "json" (JSON object or object string)
TOOL_ARGUMENTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "list_templates": (),
    "get_template": (("name", "string", True),),
    "read_template_doc": (("name", "string", True), ("title", "string", True)),
    "update_template_doc": (
        ("name", "string", True),
        ("title", "string", True),
        ("content", "string", True),
        ("mode", "string", False),
    ),
    "get_template_authoring_guide": (),
    "upload_image": (("source", "string", True),),
    "list_models": (("folder", "string", False), ("keywords", "string", False)),
    "run_template": (
        ("name", "string", True),
        ("params", "json", True),
        ("wait", "bool", False),
        ("template_token", "string", False),
    ),
    "run_templates": (("pipeline", "json", True), ("timeout_per_step", "float", False)),
    "get_template_result": (
        ("name", "string", True),
        ("run_id", "string", True),
        ("wait", "bool", False),
        ("timeout", "float", False),
    ),
}

READ_ONLY_TOOLS = frozenset(
    {
        "list_templates",
        "get_template",
        "read_template_doc",
        "get_template_result",
        "list_models",
        "get_template_authoring_guide",
    }
)


def _coerce_argument(name: str, kind: str, raw):
    if kind == "string":
        if not isinstance(raw, str):
            raise ValueError(f"'{name}' must be a string")
        return raw
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str):
            lowered = raw.strip().lower()
            if lowered in {"true", "1", "yes", "on"}:
                return True
            if lowered in {"false", "0", "no", "off"}:
                return False
        raise ValueError(f"'{name}' must be a boolean")
    if kind == "float":
        if isinstance(raw, bool):
            raise ValueError(f"'{name}' must be a number")
        try:
            return float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"'{name}' must be a number") from exc
    if kind == "json":
        if isinstance(raw, (dict, str)):
            return raw
        # Lists are valid JSON values for future tools, but not for current args.
        raise ValueError(f"'{name}' must be an object or a JSON object string")
    raise ValueError(f"Unsupported argument kind for '{name}'")


async def call_tool(
    tool: str,
    arguments: dict | None = None,
    *,
    client: ComfyUIClient | None = None,
) -> ToolResult:
    """Validate raw arguments and dispatch to one tool implementation.

    Used by the HTTP tool API. MCP wrappers call the typed functions directly
    (FastMCP needs real signatures for its schema), sharing the same core logic.
    """
    if tool not in TOOL_ARGUMENTS:
        return ToolResult(
            {"error": f"Unknown tool: {tool}", "available_tools": sorted(TOOL_ARGUMENTS)},
            status=404,
        )
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return ToolResult({"error": "JSON body must be an object"}, status=400)

    specs = TOOL_ARGUMENTS[tool]
    known = {name for name, _, _ in specs}
    unknown = sorted(set(arguments) - known)
    if unknown:
        valid = ", ".join(sorted(known)) or "none"
        return ToolResult(
            {
                "error": f"Unknown argument(s): {', '.join(unknown)}. Valid arguments: {valid}."
            },
            status=400,
        )

    kwargs = {}
    for name, kind, required in specs:
        if name not in arguments or arguments[name] is None:
            if required:
                return ToolResult(
                    {"error": f"Missing required argument: {name}"}, status=400
                )
            continue
        try:
            kwargs[name] = _coerce_argument(name, kind, arguments[name])
        except ValueError as e:
            return ToolResult({"error": str(e)}, status=400)

    if tool == "upload_image":
        kwargs["client"] = client
    elif tool == "list_models":
        kwargs["client"] = client

    return await _DISPATCH[tool](**kwargs)


_DISPATCH: dict[str, Callable[..., Any]] = {
    "list_templates": list_templates,
    "get_template": get_template,
    "read_template_doc": read_template_doc,
    "update_template_doc": update_template_doc,
    "get_template_authoring_guide": get_template_authoring_guide,
    "upload_image": upload_image,
    "list_models": list_models,
    "run_template": run_template,
    "run_templates": run_templates,
    "get_template_result": get_template_result,
}
