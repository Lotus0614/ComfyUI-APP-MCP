"""ComfyUI HTTP routes for MCP template management (frontend API)."""

import asyncio
import json
import logging
from pathlib import Path
import shutil
import zipfile
from io import BytesIO

import httpx
from aiohttp import web
from server import PromptServer

from .comfyui_client import ComfyUIClient, MCP_UPLOAD_SUBFOLDER
from . import config, template_manager
from .template_tokens import template_token_store

logger = logging.getLogger(__name__)

API_PREFIX = "/mcp-server/api"


def _setting_getters() -> dict[str, callable]:
    return {
        "run_template_timeout": config.get_run_template_timeout,
        "update_doc_enabled": config.get_update_doc_enabled,
        "embed_workflow_metadata": config.get_embed_workflow_metadata,
        "max_concurrency": config.get_max_concurrency,
        "template_token_enabled": config.get_template_token_enabled,
        "template_token_max_uses": config.get_template_token_max_uses,
        "template_token_ttl_hours": config.get_template_token_ttl_hours,
    }


def _setting_setters() -> dict[str, callable]:
    return {
        "run_template_timeout": config.set_run_template_timeout,
        "update_doc_enabled": config.set_update_doc_enabled,
        "embed_workflow_metadata": config.set_embed_workflow_metadata,
        "max_concurrency": config.set_max_concurrency,
        "template_token_enabled": config.set_template_token_enabled,
        "template_token_max_uses": config.set_template_token_max_uses,
        "template_token_ttl_hours": config.set_template_token_ttl_hours,
    }


def _comfyui_client() -> ComfyUIClient:
    return ComfyUIClient(
        base_url=config.get_comfyui_api_url(),
        headers=config.get_comfyui_headers(),
    )


def _mcp_upload_cache_dir() -> Path:
    """Return the dedicated ComfyUI input directory for MCP uploads."""
    import folder_paths

    return Path(folder_paths.get_input_directory()) / MCP_UPLOAD_SUBFOLDER


@PromptServer.instance.routes.post(f"{API_PREFIX}/upload-cache/clear")
async def clear_upload_cache(request):
    """Delete files created in the dedicated MCP upload cache."""
    cache_dir = _mcp_upload_cache_dir()
    deleted = 0
    failed = []
    if cache_dir.exists():
        for path in cache_dir.iterdir():
            try:
                if path.is_file() or path.is_symlink():
                    path.unlink()
                    deleted += 1
                elif path.is_dir():
                    shutil.rmtree(path)
                    deleted += 1
            except OSError as exc:
                failed.append({"path": str(path), "error": str(exc)})
    return web.json_response(
        {
            "cache_dir": str(cache_dir),
            "deleted": deleted,
            "failed": failed,
        },
        status=207 if failed else 200,
    )


def _request_comfyui_url(request: web.Request) -> str:
    """Return the externally visible ComfyUI URL for an inbound request."""
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    host = request.headers.get("X-Forwarded-Host", request.host)
    # Proxies may append a comma-separated chain; the first value is client-facing.
    scheme = scheme.split(",", 1)[0].strip()
    host = host.split(",", 1)[0].strip()
    return f"{scheme}://{host}"


@PromptServer.instance.routes.get(f"{API_PREFIX}/settings/{{key}}")
async def get_runtime_setting(request):
    """Read a runtime setting value."""
    key = request.match_info["key"]
    getter = _setting_getters().get(key)
    if getter is None:
        return web.json_response({"error": f"Unknown setting: {key}"}, status=404)
    return web.json_response({"key": key, "value": getter()})


@PromptServer.instance.routes.post(f"{API_PREFIX}/settings/{{key}}")
async def set_runtime_setting(request):
    """Update a runtime setting from frontend settings."""
    key = request.match_info["key"]
    setter = _setting_setters().get(key)
    if setter is None:
        return web.json_response({"error": f"Unknown setting: {key}"}, status=404)

    try:
        data = await request.json()
    except Exception as e:
        return web.json_response({"error": f"Invalid JSON: {e}"}, status=400)

    raw_value = data.get("value")

    # Dispatch by key for type coercion
    if key == "run_template_timeout":
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            return web.json_response({"error": "value must be a number"}, status=400)
        if value <= 0:
            return web.json_response({"error": "value must be greater than 0"}, status=400)
    elif key in {"max_concurrency", "template_token_max_uses"}:
        try:
            value = int(raw_value)
        except (TypeError, ValueError):
            return web.json_response({"error": "value must be an integer"}, status=400)
        if key == "max_concurrency" and value != -1 and value <= 0:
            return web.json_response(
                {"error": "value must be -1 (unlimited) or a positive integer"}, status=400
            )
        if key == "template_token_max_uses" and value <= 0:
            return web.json_response(
                {"error": "value must be a positive integer"}, status=400
            )
    elif key == "template_token_ttl_hours":
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            return web.json_response({"error": "value must be a number"}, status=400)
        if value <= 0:
            return web.json_response({"error": "value must be greater than 0"}, status=400)
    elif key in {
        "update_doc_enabled",
        "embed_workflow_metadata",
        "template_token_enabled",
    }:
        if isinstance(raw_value, bool):
            value = raw_value
        else:
            value = str(raw_value).strip().lower() not in {"0", "false", "no", "off"}
    else:
        value = raw_value

    updated = setter(value)
    if key.startswith("template_token_"):
        template_token_store.clear()
    return web.json_response({"key": key, "value": updated})


@PromptServer.instance.routes.get(f"{API_PREFIX}/workflows")
async def list_workflows(request):
    """List all ComfyUI workflows for template creation."""
    try:
        items = await _comfyui_client().list_user_data("workflows")
        workflows = []
        for item in items:
            if isinstance(item, dict):
                path = item.get("path", "")
            else:
                path = str(item)
            workflows.append({"name": path.removesuffix(".json"), "path": path})
        return web.json_response({"workflows": workflows})
    except Exception as e:
        logger.error(f"Failed to fetch workflows from ComfyUI: {e}")
        return web.json_response({"workflows": [], "error": str(e)})


@PromptServer.instance.routes.get(f"{API_PREFIX}/workflows/{{name}}")
async def get_workflow_content(request):
    """Get a specific workflow's content from ComfyUI."""
    name = request.match_info["name"]
    try:
        return web.json_response(await _comfyui_client().get_workflow(name))
    except Exception as e:
        logger.error(f"[MCP] Failed to fetch workflow '{name}': {e}")
        return web.json_response({"error": str(e)}, status=404)


# ── Template management ───────────────────────────────────

@PromptServer.instance.routes.get(f"{API_PREFIX}/templates")
async def list_templates(request):
    """List all templates."""
    include_disabled = request.query.get("include_disabled") in {"1", "true", "yes"}
    return web.json_response({"templates": template_manager.list_templates(include_disabled=include_disabled)})


@PromptServer.instance.routes.get(f"{API_PREFIX}/templates/export")
async def export_templates(request):
    """Export current template JSON files as a standalone templates zip."""
    template_dir = config.get_template_dir()
    buffer = BytesIO()
    count = 0
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(template_dir.glob("*.json")):
            zf.write(path, arcname=f"templates/{path.name}")
            count += 1

    if count == 0:
        return web.json_response({"error": "No templates to export"}, status=404)

    return web.Response(
        body=buffer.getvalue(),
        content_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="mcp-templates.zip"'},
    )


@PromptServer.instance.routes.get(f"{API_PREFIX}/templates/{{name}}")
async def get_template(request):
    """Get template details (including workflow)."""
    name = request.match_info["name"]
    template = template_manager.get_template(name)
    if not template:
        return web.json_response({"error": "Not found"}, status=404)
    if template_manager.is_template_disabled(template) and request.query.get("include_disabled") not in {"1", "true", "yes"}:
        return web.json_response({"error": "Template disabled"}, status=403)
    return web.json_response(template)


async def _read_json_body(request: web.Request):
    """Parse the request body as JSON, returning (data, error_response)."""
    try:
        data = await request.json()
    except Exception as e:
        return None, web.json_response({"error": f"Invalid JSON body: {e}"}, status=400)
    if not isinstance(data, dict):
        return None, web.json_response({"error": "JSON body must be an object"}, status=400)
    return data, None


@PromptServer.instance.routes.post(f"{API_PREFIX}/templates")
async def create_template(request):
    """Create a template from a workflow."""
    data, error = await _read_json_body(request)
    if error:
        return error
    name = data.get("name")
    workflow = data.get("workflow")
    api_prompt = data.get("api_prompt")  # Pre-converted API format from frontend
    create_only = data.get("create_only", False)
    if not isinstance(create_only, bool):
        return web.json_response({"error": "create_only must be a boolean"}, status=400)
    if not name or not workflow:
        return web.json_response({"error": "name and workflow required"}, status=400)
    if not isinstance(workflow, dict) or "nodes" not in workflow:
        return web.json_response({"error": "Invalid workflow content (missing nodes)"}, status=400)
    try:
        template = await template_manager.save_template(
            name, workflow, api_prompt=api_prompt, create_only=create_only,
        )
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    if template is None:
        return web.json_response({"skipped": True, "reason": "template exists"})
    return web.json_response(template)


@PromptServer.instance.routes.post(f"{API_PREFIX}/templates/auto-create")
async def auto_create_templates(request):
    """Create templates for workflows that contain a title markdown node."""
    try:
        client = _comfyui_client()
        items = await client.list_user_data("workflows")
    except Exception as e:
        logger.error(f"[MCP] auto_create_templates: failed to list workflows: {e}")
        return web.json_response({"error": str(e)}, status=500)

    created = []
    skipped = []
    failed = []
    needs_api_prompt = []

    for item in items:
        path = item.get("path", "") if isinstance(item, dict) else str(item)
        if not path.endswith(".json"):
            continue
        name = path.removesuffix(".json")
        if template_manager.get_template(name):
            skipped.append({"name": name, "reason": "template exists"})
            continue
        try:
            workflow = await client.get_workflow(name)
            info = await template_manager.extract_template_info(workflow)
            if not info.get("title"):
                skipped.append({"name": name, "reason": "missing title markdown"})
                continue
            await template_manager.save_template(name, workflow)
            created.append({"name": name, "title": info.get("title", "")})
            needs_api_prompt.append(name)
        except Exception as e:
            logger.error(f"[MCP] auto_create_templates: failed for workflow '{name}': {e}")
            failed.append({"name": name, "error": str(e)})

    return web.json_response({
        "created": created,
        "skipped": skipped,
        "failed": failed,
        "needs_api_prompt": needs_api_prompt,
    })


@PromptServer.instance.routes.put(f"{API_PREFIX}/templates/{{name}}")
async def update_template(request):
    """Update template metadata (outputs, description, inputs)."""
    name = request.match_info["name"]
    updates, error = await _read_json_body(request)
    if error:
        return error
    template = template_manager.update_template(name, updates)
    if not template:
        return web.json_response({"error": "Not found"}, status=404)
    return web.json_response(template)


@PromptServer.instance.routes.post(f"{API_PREFIX}/templates/batch-refresh")
async def batch_refresh_templates(request):
    """Refresh all existing templates from current workflows."""
    templates = template_manager.list_templates(include_disabled=True)
    refreshed = []
    skipped = []
    failed = []
    needs_api_prompt = []

    for template_info in templates:
        name = template_info.get("name", "")
        if not name:
            continue
        try:
            try:
                workflow = await _comfyui_client().get_workflow(name)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    skipped.append({"name": name, "reason": "workflow not found"})
                    continue
                raise
            info = await template_manager.extract_template_info(workflow)
            # Check if template needs api_prompt generation
            existing = template_manager.get_template(name)
            has_api_prompt = existing and existing.get("api_prompt")
            template = template_manager.update_template(name, {
                "workflow": workflow,
                "inputs": info.get("inputs", {}),
                "outputs": info.get("outputs", {}),
                "description": info.get("description", ""),
                "title": info.get("title", ""),
            })
            if not template:
                failed.append({"name": name, "error": "template not found"})
                continue
            refreshed.append({"name": name, "title": info.get("title", "")})
            if not has_api_prompt:
                needs_api_prompt.append(name)
        except Exception as e:
            logger.error(f"[MCP] batch_refresh_templates: failed for template '{name}': {e}")
            failed.append({"name": name, "error": str(e)})

    return web.json_response({
        "refreshed": refreshed,
        "skipped": skipped,
        "failed": failed,
        "needs_api_prompt": needs_api_prompt,
    })


@PromptServer.instance.routes.delete(f"{API_PREFIX}/templates/{{name}}")
async def delete_template(request):
    """Delete a template."""
    name = request.match_info["name"]
    deleted = template_manager.delete_template(name)
    if not deleted:
        return web.json_response({"error": "Not found"}, status=404)
    return web.json_response({"deleted": name})


@PromptServer.instance.routes.post(f"{API_PREFIX}/templates/{{name}}/execute")
async def execute_template(request):
    """Execute a template with parameters."""
    name = request.match_info["name"]
    data, error = await _read_json_body(request)
    if error:
        return error
    params = data.get("params", {})
    if not isinstance(params, dict):
        return web.json_response({"error": "params must be an object"}, status=400)
    try:
        result = await template_manager.execute_template(
            name, params, timeout=config.get_run_template_timeout()
        )
        return web.json_response(result)
    except Exception as e:
        logger.error(f"Template execution failed: {e}")
        return web.json_response({"error": str(e)}, status=500)


@PromptServer.instance.routes.get(f"{API_PREFIX}/templates/{{name}}/result/{{prompt_id}}")
async def template_result(request):
    """Get template execution result."""
    name = request.match_info["name"]
    prompt_id = request.match_info["prompt_id"]
    template = template_manager.get_template(name)
    if not template:
        return web.json_response({"error": "Template not found"}, status=404)
    if template_manager.is_template_disabled(template):
        return web.json_response({"error": "Template disabled"}, status=403)
    outputs = template.get("outputs", {})
    try:
        result = await template_manager.get_template_outputs(prompt_id, outputs)
        return web.json_response(result)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


@PromptServer.instance.routes.post(f"{API_PREFIX}/templates/extract")
async def extract_template(request):
    """Extract template info from a workflow (auto-detect inputs/README)."""
    try:
        data = await request.json()
    except Exception as e:
        logger.error(f"[MCP] extract_template: invalid JSON body: {e}")
        return web.json_response({"error": f"Invalid JSON: {e}"}, status=400)
    workflow = data.get("workflow")
    if not workflow:
        return web.json_response({"error": "workflow required"}, status=400)
    if isinstance(workflow, str):
        try:
            workflow = json.loads(workflow)
        except Exception as e:
            logger.error(f"[MCP] extract_template: workflow is not valid JSON: {e}")
            return web.json_response({"error": f"Invalid workflow JSON: {e}"}, status=400)
    try:
        info = await template_manager.extract_template_info(workflow)
        return web.json_response(info)
    except Exception as e:
        logger.error(f"[MCP] extract_template error: {e}")
        return web.json_response({"error": str(e)}, status=500)


# ── MCP proxy ────────────────────────────────────────────
# Forward /app-mcp requests to the local MCP server so remote
# clients can reach it through ComfyUI's port without opening
# a second port.

MCP_PATH = "/app-mcp"

_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
})


def _forward_headers(request: web.Request) -> dict[str, str]:
    """Build upstream headers, injecting comfyui_url from the inbound Host."""
    headers: dict[str, str] = {}
    for k, v in request.headers.items():
        if k.lower() not in _HOP_BY_HOP:
            headers[k] = v
    headers["comfyui_url"] = _request_comfyui_url(request)
    return headers


# Long-lived SSE streams must not hit a read timeout; connect/write stay bounded.
_PROXY_TIMEOUT = httpx.Timeout(connect=30, read=None, write=60, pool=30)


async def _proxy_handler(request: web.Request) -> web.StreamResponse:
    target = f"http://127.0.0.1:{config.get_mcp_port()}/mcp"
    if request.query_string:
        target += f"?{request.query_string}"

    body = await request.read()
    logger.info(f"[MCP Proxy] {request.method} {request.path} -> {target}")

    # Stream the upstream response instead of buffering it. Buffering breaks
    # Streamable HTTP: SSE streams (long tool calls, GET listen streams) would
    # sit unread until the whole response completed — or hang forever.
    client = httpx.AsyncClient(trust_env=False, timeout=_PROXY_TIMEOUT)
    try:
        upstream_request = client.build_request(
            method=request.method,
            url=target,
            headers=_forward_headers(request),
            content=body or None,
        )
        upstream = await client.send(upstream_request, stream=True)
    except Exception as e:
        await client.aclose()
        logger.error(f"[MCP Proxy] upstream error: {e}")
        return web.json_response({"error": f"MCP upstream error: {e}"}, status=502)

    try:
        ct = upstream.headers.get("content-type", "")
        if "text/event-stream" in ct:
            resp = web.StreamResponse(
                status=upstream.status_code,
                headers={
                    k: v for k, v in upstream.headers.items()
                    # content-length never applies to a re-chunked stream
                    if k.lower() not in _HOP_BY_HOP and k.lower() != "content-length"
                },
            )
            await resp.prepare(request)
            try:
                async for chunk in upstream.aiter_bytes():
                    await resp.write(chunk)
            except (ConnectionResetError, asyncio.CancelledError):
                # Client went away mid-stream — normal for SSE.
                return resp
            await resp.write_eof()
            return resp

        content = await upstream.aread()
        resp = web.Response(status=upstream.status_code, body=content)
        for k, v in upstream.headers.items():
            if k.lower() not in _HOP_BY_HOP:
                resp.headers[k] = v
        return resp
    finally:
        await upstream.aclose()
        await client.aclose()


@PromptServer.instance.routes.get(MCP_PATH)
async def _mcp_proxy_get(request):
    return await _proxy_handler(request)

@PromptServer.instance.routes.post(MCP_PATH)
async def _mcp_proxy_post(request):
    return await _proxy_handler(request)

@PromptServer.instance.routes.delete(MCP_PATH)
async def _mcp_proxy_delete(request):
    return await _proxy_handler(request)
