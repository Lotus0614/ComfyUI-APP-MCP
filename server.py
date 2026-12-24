"""MCP Server for ComfyUI — tools, resources, and prompts."""

from __future__ import annotations

import json
import logging
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

try:
    from .comfyui_client import ComfyUIClient
    from . import config, template_manager, tool_service
    from .tool_service import (
        UPLOAD_IMAGE_TIP as _UPLOAD_IMAGE_TIP,
        ToolResult,
        filter_models as _filter_models,
        format_upload_result as _format_upload_result,
    )
except ImportError:
    from comfyui_client import ComfyUIClient
    import config
    import template_manager
    import tool_service
    from tool_service import (
        UPLOAD_IMAGE_TIP as _UPLOAD_IMAGE_TIP,
        ToolResult,
        filter_models as _filter_models,
        format_upload_result as _format_upload_result,
    )

logger = logging.getLogger(__name__)

_AUTHORING_GUIDE_TOOL_NAME = "get_template_authoring_guide"

# Disable DNS rebinding protection so LAN clients can connect.
# Security is handled by ComfyUI's own --listen flag instead.
_TRANSPORT_SECURITY = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)


def _json(obj) -> str:
    """Serialize a tool result without ASCII-escaping CJK text."""
    return json.dumps(obj, ensure_ascii=False)


def _serialize(result: ToolResult) -> str:
    """Serialize a shared ToolResult into the MCP text response."""
    if result.content_type.startswith("text/") and isinstance(result.payload, str):
        return result.payload
    if result.pretty:
        return json.dumps(result.payload, indent=2, ensure_ascii=False)
    return _json(result.payload)


def _format_template_result(result: dict) -> str:
    """Format template execution result for MCP response."""
    return json.dumps(
        template_manager.build_public_execution_result(result),
        indent=2,
        ensure_ascii=False,
    )


def create_mcp_server(client: ComfyUIClient | None = None) -> FastMCP:
    """Create and configure the MCP server instance."""
    if client is None:
        client = ComfyUIClient(
            base_url=config.get_comfyui_api_url(),
            headers=config.get_comfyui_headers(),
        )

    mcp = FastMCP(
        name="ComfyUI MCP Server",
        instructions=(
            "ComfyUI template workflow: first call list_templates, then get_template, then run_template "
            "or run_templates. Use run_templates for independent batch jobs as well as dependent pipelines. "
            "Use the exact input names and types returned by get_template. "
            "If template_token_required=true, pass the fresh template_token to execution. "
            "Every execution output includes a ref for reuse. For text, refs may be embedded in a larger "
            "string. For image inputs, prefer a direct image ref: @{local-path}, @{file://...}, @{https://...}, "
            "or @{data:image/...;base64,...} for a new image; use @{result://...} for a previous run and "
            "@{step://...} for an earlier run_templates step. Direct image refs are uploaded automatically "
            "to input/mcp_cache. Do not call upload_image before a template unless a standalone upload result "
            "is explicitly required. Before creating or modifying templates, call get_template_authoring_guide "
            "when that tool is available."
        ),
        stateless_http=True,
        transport_security=_TRANSPORT_SECURITY,
    )

    # ── Template Tools ──────────────────────────────────────

    @mcp.tool()
    async def list_templates() -> str:
        """Discover enabled ComfyUI templates.

        Call this first to choose a capability. The result is a lightweight list of
        template names and titles; call get_template before execution.
        """
        logger.info("[MCP] list_templates()")
        result = await tool_service.list_templates()
        payload = result.payload if isinstance(result.payload, dict) else {}
        templates = payload.get("templates", [])
        logger.info(f"[MCP] list_templates → {len(templates)} templates")
        return _serialize(result)

    @mcp.tool()
    async def get_template(name: str) -> str:
        """Return one template's inputs, outputs, docs and optional execution token.

        Args:
            name: Template name.
        """
        logger.info(f"[MCP] get_template(name={name!r})")
        result = await tool_service.get_template(name)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error"):
            logger.warning(f"[MCP] get_template → {payload['error']}")
        return _serialize(result)

    @mcp.tool()
    async def read_template_doc(name: str, title: str) -> str:
        """Read one optional documentation section named by get_template.

        Args:
            name: Template name.
            title: Documentation section title to read.
        """
        logger.info(f"[MCP] read_template_doc(name={name!r}, title={title!r})")
        result = await tool_service.read_template_doc(name, title)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error"):
            logger.warning(f"[MCP] read_template_doc → {payload['error']}")
        return _serialize(result)

    @mcp.tool()
    async def update_template_doc(name: str, title: str, content: str, mode: str = "replace") -> str:
        """Update stored template documentation; requires the settings toggle.

        Args:
            name: Template name.
            title: Documentation section title (e.g. "description", "usage", "tips").
            content: Markdown content to write.
            mode: "replace" to overwrite entirely, "append" to add to the end.
        """
        logger.info(f"[MCP] update_template_doc(name={name!r}, title={title!r}, mode={mode!r})")
        result = await tool_service.update_template_doc(name, title, content, mode)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error"):
            logger.warning(f"[MCP] update_template_doc → {payload['error']}")
        return _serialize(result)

    @mcp.tool()
    async def get_template_authoring_guide() -> str:
        """Return a plain-text guide for creating and modifying templates.

        The guide explains the template JSON schema, how to derive an api_prompt
        from a workflow, how to bind inputs/outputs/docs, and how to safely edit
        an existing template. Call this before creating or modifying templates.
        """
        logger.info("[MCP] get_template_authoring_guide()")
        result = await tool_service.get_template_authoring_guide()
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error"):
            logger.warning(f"[MCP] get_template_authoring_guide → {payload['error']}")
        return _serialize(result)

    @mcp.tool()
    async def upload_image(source: str) -> str:
        """Upload a new image and return the path accepted by template image inputs.

        Prefer direct image refs in template params instead of calling this tool:
        ``@{C:/images/input.png}``, ``@{file:///C:/images/input.png}``,
        ``@{https://example.com/input.png}``, or ``@{data:image/png;base64,...}``.
        Images generated by templates must use their returned ``result://`` or
        ``step://`` ref and must not be downloaded and uploaded again.

        The compact success response is ``{"image": "mcp_cache/<filename>", "tip": "..."}``.

        Args:
            source: New image source. Can be:
                - Local file path (e.g. 'E:/photos/input.png')
                - HTTP/HTTPS URL (e.g. 'https://example.com/image.png')
                - Base64 data URL (e.g. 'data:image/png;base64,iVBOR...')
        """
        logger.info(f"[MCP] upload_image(source={source[:80]}...)")
        result = await tool_service.upload_image(source, client=client)
        logger.info(f"[MCP] upload_image → {result.payload}")
        return _serialize(result)

    @mcp.tool()
    async def list_models(folder: str = "", keywords: str = "") -> str:
        """List model folders or search models in one folder.

        Without folder, returns available folders. With folder, returns model
        paths. Search is case-insensitive: spaces and ``&`` mean AND, ``|`` means
        OR, and AND binds first; e.g. ``foo&bar|baz`` means ``(foo AND bar) OR baz``.

        Args:
            folder: Optional ComfyUI model folder name, e.g. "checkpoints", "loras",
                    "vae", "controlnet". If omitted, returns available model folders.
            keywords: Optional case-insensitive search expression.
        """
        folder = folder.strip().strip("/")
        logger.info(f"[MCP] list_models(folder={folder!r}, keywords={keywords!r})")
        result = await tool_service.list_models(folder, keywords, client=client)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("folders") is not None:
            logger.info(f"[MCP] list_models → {len(payload['folders'])} folders")
        elif payload.get("models") is not None:
            suffix = f" (filtered by {keywords!r})" if keywords else ""
            logger.info(f"[MCP] list_models → {len(payload['models'])} models in {folder}{suffix}")
        elif payload.get("error"):
            logger.error(f"[MCP] list_models error: {payload['error']}")
        return _serialize(result)

    @mcp.tool()
    async def run_template(
        name: str,
        params: str,
        wait: bool = True,
        template_token: str | None = None,
    ) -> str:
        """Execute one template with a JSON params string.

        Use get_template for the parameter schema. Parameter strings may include
        refs written as ``@{...}`` (for example ``@{result://...}``); set wait=false
        to poll later.

        Args:
            name: Template name.
            params: JSON object string containing template inputs.
            wait: If true (default), wait for execution to complete and return results directly.
                  If false, return immediately with run_id for later polling via get_template_result.
            template_token: Token from get_template when token protection is enabled.
        """
        effective_timeout = config.get_run_template_timeout()
        logger.info(
            f"[MCP] run_template(name={name!r}, params={params}, wait={wait}, timeout={effective_timeout})"
        )
        result = await tool_service.run_template(name, params, wait=wait, template_token=template_token)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error") and payload.get("status") not in {"timeout"}:
            logger.error(f"[MCP] run_template → {payload['error']}")
        else:
            logger.info(f"[MCP] run_template → {payload.get('status', 'unknown')}")
        return _serialize(result)

    @mcp.tool()
    async def run_templates(pipeline: str, timeout_per_step: float | None = None) -> str:
        """Run multiple template calls sequentially in one request.

        Use this for either independent batch jobs (repeat one template with
        different params) or dependent pipelines (later steps use earlier refs).
        Each step's params may contain the same refs accepted by run_template.

        Args:
            pipeline: JSON string with a non-empty ``steps`` array. Each step has
                ``id``, ``template`` and ``params``; add ``template_token`` when
                required. Omit refs for independent batch steps; use ``step://``
                refs when a step depends on an earlier step.
                Example: ``{"steps":[{"id":"cat","template":"txt2img",
                "params":{"prompt":"a cat"}},{"id":"dog","template":"txt2img",
                "params":{"prompt":"a dog"}}]}`` runs one template twice independently.
                A dependent step can use ``{"image":"@{step://cat/output/0}"}``.
            timeout_per_step: Max seconds to wait for each step.
                Defaults to the Run Template Timeout setting.
        """
        effective_timeout = (
            timeout_per_step
            if timeout_per_step and timeout_per_step > 0
            else config.get_run_template_timeout()
        )
        logger.info(f"[MCP] run_templates(timeout_per_step={effective_timeout})")
        result = await tool_service.run_templates(pipeline, timeout_per_step=timeout_per_step)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error") and payload.get("status") != "failed":
            logger.error(f"[MCP] run_templates → {payload['error']}")
        else:
            logger.info(f"[MCP] run_templates → {payload.get('status', 'unknown')}")
        return _serialize(result)

    @mcp.tool()
    async def get_template_result(name: str, run_id: str, wait: bool = False, timeout: float | None = None) -> str:
        """Poll or continue waiting for one template run.

        Use the run_id returned by run_template(wait=false) or a timed-out execution.
        wait=false returns current status; wait=true waits up to timeout.

        Args:
            name: Template name.
            run_id: The run_id returned by run_template when wait=false.
            wait: Whether to continue polling until completion or timeout.
            timeout: Maximum wait seconds when wait=true.
        """
        effective_timeout = timeout if timeout is not None else config.get_run_template_timeout()
        logger.info(f"[MCP] get_template_result(name={name!r}, run_id={run_id!r}, wait={wait}, timeout={effective_timeout})")
        result = await tool_service.get_template_result(name, run_id, wait=wait, timeout=timeout)
        payload = result.payload if isinstance(result.payload, dict) else {}
        if payload.get("error") and payload.get("status") not in {"timeout"}:
            logger.error(f"[MCP] get_template_result → {payload['error']}")
        else:
            logger.info(f"[MCP] get_template_result → {payload.get('status', 'unknown')}")
        return _serialize(result)

    # ── Resources ───────────────────────────────────────────

    @mcp.resource("comfyui://system")
    async def system_resource() -> str:
        """ComfyUI system status (GPU, memory, version)."""
        info = await client.get_system_info()
        return json.dumps(info, indent=2)

    @mcp.resource("comfyui://queue")
    async def queue_resource() -> str:
        """Current ComfyUI queue status."""
        queue = await client.get_queue()
        return json.dumps(queue, indent=2)

    @mcp.resource("comfyui://models/{folder}")
    async def models_resource(folder: str) -> str:
        """List models of a given type."""
        models = await client.list_models(folder)
        return json.dumps({"folder": folder, "models": models}, indent=2)

    # ── Prompts ─────────────────────────────────────────────

    @mcp.prompt()
    def use_template() -> str:
        """Provide a concise, end-to-end guide for the template tools."""
        return (
            "## ComfyUI MCP workflow\n\n"
            "1. Discover: call `list_templates()`.\n"
            "2. Inspect: call `get_template(name)` and use its exact input names/types. "
            "If a token is returned, pass the same `template_token` to execution.\n"
            "3. Execute one task with `run_template(name, params)`, where `params` is a JSON string. "
            "Use `wait=false` only when you want to poll later with `get_template_result`.\n"
            "4. Execute an ordered pipeline with `run_templates`; use `step://` refs only for earlier steps.\n\n"
            "### Reference rules\n\n"
            "- Text refs (`result://` or `step://`) can be embedded in prose.\n"
            "- Image inputs should normally be the complete value of the image parameter.\n"
            "- New image: `@{C:/images/input.png}`, `@{file:///C:/images/input.png}`, "
            "`@{https://example.com/input.png}`, or `@{data:image/png;base64,...}`.\n"
            "- Previous standalone run: `@{result://<run-id>/<output>/0}`.\n"
            "- Earlier pipeline step: `@{step://<step-id>/<output>/0}`.\n"
            "- New image refs are uploaded automatically to `input/mcp_cache`; do not call upload_image first.\n"
            "- `upload_image` is only for compatibility or when a standalone upload response is explicitly needed.\n\n"
            "A successful output includes a ready-to-use `ref`. Pass that exact ref in the next template call; "
            "never download a generated image and upload it again."
        )

    # Hide the authoring guide tool from clients while its settings toggle is off.
    async def _list_tools_filtered():
        tools = await mcp.list_tools()
        if not config.get_template_authoring_guide_enabled():
            tools = [tool for tool in tools if tool.name != _AUTHORING_GUIDE_TOOL_NAME]
        return tools

    mcp._mcp_server.list_tools()(_list_tools_filtered)

    return mcp


def main():
    """Entry point for standalone usage (stdio transport)."""
    mcp = create_mcp_server()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
