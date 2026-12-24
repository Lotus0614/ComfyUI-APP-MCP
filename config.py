"""Runtime configuration for plugin and standalone modes."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).parent
DEFAULT_COMFYUI_URL = "http://127.0.0.1:8188"
DEFAULT_TEMPLATE_DIR = BASE_DIR / "templates"
DEFAULT_MCP_HOST = "0.0.0.0"
DEFAULT_MCP_PORT = 8189
DEFAULT_RUN_TEMPLATE_TIMEOUT = 120
DEFAULT_EMBED_WORKFLOW_METADATA = True
DEFAULT_TEMPLATE_TOKEN_ENABLED = False
DEFAULT_TEMPLATE_TOKEN_MAX_USES = 50
DEFAULT_TEMPLATE_TOKEN_TTL_HOURS = 12.0
DEFAULT_TEMPLATE_AUTHORING_GUIDE_ENABLED = True
DEFAULT_HTTP_TOOLS_ENABLED = True
DEFAULT_HTTP_TOOLS_TOKEN = ""
# Max tasks allowed in the ComfyUI queue (running + pending) before run_template
# is rejected. <= 0 (including the default -1) means unlimited.
DEFAULT_MAX_CONCURRENCY = -1

_config_path_override: Path | None = None
_loaded_config: dict[str, Any] | None = None
_loaded_config_dir: Path | None = None
_runtime_run_template_timeout: float | None = None
_runtime_update_doc_enabled: bool | None = None
_runtime_max_concurrency: int | None = None
_runtime_embed_workflow_metadata: bool | None = None
_runtime_comfyui_api_url: str | None = None
_runtime_template_token_enabled: bool | None = None
_runtime_template_token_max_uses: int | None = None
_runtime_template_token_ttl_hours: float | None = None
_runtime_template_authoring_guide_enabled: bool | None = None
_runtime_http_tools_enabled: bool | None = None
_runtime_http_tools_token: str | None = None


def get_settings_file_path() -> Path:
    """Public path of the plugin's persisted UI settings file."""
    return _settings_file_path()


def _settings_file_path() -> Path:
    """Location of the plugin's persisted UI settings file."""
    if _config_path_override is not None:
        return _config_path_override.parent / "mcp_settings.json"
    env_path = os.environ.get("MCP_SETTINGS_FILE")
    if env_path:
        return Path(env_path).expanduser()
    return BASE_DIR / "mcp_settings.json"


def _read_persisted_settings() -> dict:
    try:
        path = _settings_file_path()
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _reset_runtime_settings() -> None:
    global _runtime_run_template_timeout
    global _runtime_update_doc_enabled
    global _runtime_max_concurrency
    global _runtime_embed_workflow_metadata
    global _runtime_template_token_enabled
    global _runtime_template_token_max_uses
    global _runtime_template_token_ttl_hours
    global _runtime_template_authoring_guide_enabled
    global _runtime_http_tools_enabled
    global _runtime_http_tools_token
    _runtime_run_template_timeout = None
    _runtime_update_doc_enabled = None
    _runtime_max_concurrency = None
    _runtime_embed_workflow_metadata = None
    _runtime_template_token_enabled = None
    _runtime_template_token_max_uses = None
    _runtime_template_token_ttl_hours = None
    _runtime_template_authoring_guide_enabled = None
    _runtime_http_tools_enabled = None
    _runtime_http_tools_token = None


def _apply_persisted_settings() -> None:
    """Load persisted UI settings into the runtime override slots."""
    global _runtime_run_template_timeout
    global _runtime_update_doc_enabled
    global _runtime_max_concurrency
    global _runtime_embed_workflow_metadata
    global _runtime_template_token_enabled
    global _runtime_template_token_max_uses
    global _runtime_template_token_ttl_hours
    global _runtime_template_authoring_guide_enabled
    global _runtime_http_tools_enabled
    global _runtime_http_tools_token
    data = _read_persisted_settings()
    if not data:
        return
    if "run_template_timeout" in data:
        timeout = _to_float(data.get("run_template_timeout"), 0)
        if timeout > 0:
            _runtime_run_template_timeout = timeout
    if "update_doc_enabled" in data:
        _runtime_update_doc_enabled = _to_bool(data.get("update_doc_enabled"), True)
    if "embed_workflow_metadata" in data:
        _runtime_embed_workflow_metadata = _to_bool(
            data.get("embed_workflow_metadata"), DEFAULT_EMBED_WORKFLOW_METADATA
        )
    if "max_concurrency" in data:
        max_concurrency = _to_int(data.get("max_concurrency"), -1)
        if max_concurrency == -1 or max_concurrency > 0:
            _runtime_max_concurrency = max_concurrency
    if "template_token_enabled" in data:
        _runtime_template_token_enabled = _to_bool(
            data.get("template_token_enabled"), DEFAULT_TEMPLATE_TOKEN_ENABLED
        )
    if "template_token_max_uses" in data:
        max_uses = _to_int(
            data.get("template_token_max_uses"), DEFAULT_TEMPLATE_TOKEN_MAX_USES
        )
        if max_uses > 0:
            _runtime_template_token_max_uses = max_uses
    if "template_token_ttl_hours" in data:
        ttl = _to_float(
            data.get("template_token_ttl_hours"), DEFAULT_TEMPLATE_TOKEN_TTL_HOURS
        )
        if ttl > 0:
            _runtime_template_token_ttl_hours = ttl
    if "template_authoring_guide_enabled" in data:
        _runtime_template_authoring_guide_enabled = _to_bool(
            data.get("template_authoring_guide_enabled"),
            DEFAULT_TEMPLATE_AUTHORING_GUIDE_ENABLED,
        )
    if "http_tools_enabled" in data:
        _runtime_http_tools_enabled = _to_bool(
            data.get("http_tools_enabled"), DEFAULT_HTTP_TOOLS_ENABLED
        )
    if "http_tools_token" in data:
        _runtime_http_tools_token = str(data.get("http_tools_token") or "").strip()


def configure(config_path: str | os.PathLike[str] | None = None) -> None:
    """Set the JSON config file path and reload configuration."""
    global _config_path_override, _loaded_config, _loaded_config_dir
    _config_path_override = Path(config_path).expanduser() if config_path else None
    _loaded_config = None
    _loaded_config_dir = None
    _reset_runtime_settings()
    _apply_persisted_settings()


def _candidate_config_path() -> Path | None:
    if _config_path_override:
        return _config_path_override
    env_path = os.environ.get("MCP_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    cwd_config = Path.cwd() / "mcp.config.json"
    if cwd_config.exists():
        return cwd_config
    return None


def _load_config() -> dict[str, Any]:
    global _loaded_config, _loaded_config_dir
    if _loaded_config is not None:
        return _loaded_config

    path = _candidate_config_path()
    if path and path.exists():
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        _loaded_config = data if isinstance(data, dict) else {}
        _loaded_config_dir = path.resolve().parent
    else:
        _loaded_config = {}
        _loaded_config_dir = None
    return _loaded_config


def _section(name: str) -> dict[str, Any]:
    value = _load_config().get(name, {})
    return value if isinstance(value, dict) else {}


def _to_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _to_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off"}


def _resolve_path(value: str | os.PathLike[str] | None, default: Path) -> Path:
    if not value:
        return default
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    if _loaded_config_dir is not None:
        return (_loaded_config_dir / path).resolve()
    return (Path.cwd() / path).resolve()


def get_comfyui_api_url() -> str:
    """URL used by MCP to call ComfyUI HTTP APIs."""
    comfyui = _section("comfyui")
    url = os.environ.get("COMFYUI_URL") or comfyui.get("apiUrl") or comfyui.get("url")
    return str(url or _runtime_comfyui_api_url or DEFAULT_COMFYUI_URL).rstrip("/")


def set_runtime_comfyui_api_url(url: str | None) -> None:
    """Set the auto-detected ComfyUI URL used when no explicit URL is configured."""
    global _runtime_comfyui_api_url
    _runtime_comfyui_api_url = str(url).rstrip("/") if url else None


def get_comfyui_public_url() -> str:
    """URL returned to clients for media links."""
    comfyui = _section("comfyui")
    url = os.environ.get("COMFYUI_PUBLIC_URL") or comfyui.get("publicUrl")
    return str(url or get_comfyui_api_url()).rstrip("/")


def use_mcp_media_proxy() -> bool:
    """Whether media links returned by direct MCP access should point to MCP /view."""
    value = os.environ.get("MCP_MEDIA_PROXY")
    if value is None:
        value = _section("mcp").get("mediaProxy", True)
    if isinstance(value, bool):
        return value
    return str(value).lower() not in {"0", "false", "no", "off"}


def get_comfyui_headers() -> dict[str, str]:
    """Optional headers for ComfyUI API calls."""
    headers = _section("comfyui").get("headers", {})
    if not isinstance(headers, dict):
        return {}
    return {str(k): str(v) for k, v in headers.items()}


def get_template_dir() -> Path:
    templates = _section("templates")
    value = os.environ.get("MCP_TEMPLATE_DIR") or templates.get("dir")
    return _resolve_path(value, DEFAULT_TEMPLATE_DIR)


def get_mcp_host() -> str:
    mcp = _section("mcp")
    return str(os.environ.get("MCP_HOST") or mcp.get("host") or DEFAULT_MCP_HOST)


def get_mcp_port() -> int:
    mcp = _section("mcp")
    value = os.environ.get("MCP_PORT") or mcp.get("port") or DEFAULT_MCP_PORT
    return _to_int(value, DEFAULT_MCP_PORT)


def get_run_template_timeout() -> float:
    """Default wait timeout for run_template when wait=true."""
    if _runtime_run_template_timeout is not None:
        return _runtime_run_template_timeout
    mcp = _section("mcp")
    value = (
        os.environ.get("MCP_RUN_TEMPLATE_TIMEOUT")
        or mcp.get("runTemplateTimeout")
        or DEFAULT_RUN_TEMPLATE_TIMEOUT
    )
    timeout = _to_float(value, DEFAULT_RUN_TEMPLATE_TIMEOUT)
    return timeout if timeout > 0 else DEFAULT_RUN_TEMPLATE_TIMEOUT


def set_run_template_timeout(value: float) -> float:
    """Override run_template timeout at runtime."""
    global _runtime_run_template_timeout
    _runtime_run_template_timeout = float(value)
    return _runtime_run_template_timeout


def get_update_doc_enabled() -> bool:
    """Whether the update_template_doc tool is enabled."""
    if _runtime_update_doc_enabled is not None:
        return _runtime_update_doc_enabled
    value = os.environ.get("MCP_UPDATE_DOC_ENABLED")
    if value is None:
        value = _section("mcp").get("updateDocEnabled", True)
    if isinstance(value, bool):
        return value
    return str(value).lower() not in {"0", "false", "no", "off"}


def set_update_doc_enabled(value: bool) -> bool:
    """Override update_doc_enabled at runtime."""
    global _runtime_update_doc_enabled
    _runtime_update_doc_enabled = bool(value)
    return _runtime_update_doc_enabled


def get_embed_workflow_metadata() -> bool:
    """Whether generated images should embed workflow/prompt PNG metadata."""
    if _runtime_embed_workflow_metadata is not None:
        return _runtime_embed_workflow_metadata
    value = os.environ.get("MCP_EMBED_WORKFLOW_METADATA")
    if value is None:
        value = _section("mcp").get("embedWorkflowMetadata", DEFAULT_EMBED_WORKFLOW_METADATA)
    if isinstance(value, bool):
        return value
    return str(value).lower() not in {"0", "false", "no", "off"}


def set_embed_workflow_metadata(value: bool) -> bool:
    """Override embed_workflow_metadata at runtime."""
    global _runtime_embed_workflow_metadata
    _runtime_embed_workflow_metadata = bool(value)
    return _runtime_embed_workflow_metadata


def get_max_concurrency() -> int:
    """Max tasks allowed in the ComfyUI queue before run_template is rejected.

    <= 0 (including the default -1) means unlimited.
    """
    if _runtime_max_concurrency is not None:
        return _runtime_max_concurrency
    mcp = _section("mcp")
    value = (
        os.environ.get("MCP_MAX_CONCURRENCY")
        or mcp.get("maxConcurrency")
        or DEFAULT_MAX_CONCURRENCY
    )
    return _to_int(value, DEFAULT_MAX_CONCURRENCY)


def set_max_concurrency(value: int) -> int:
    """Override max_concurrency at runtime."""
    global _runtime_max_concurrency
    _runtime_max_concurrency = int(value)
    return _runtime_max_concurrency


def get_template_token_enabled() -> bool:
    """Whether MCP template execution requires a token from get_template."""
    if _runtime_template_token_enabled is not None:
        return _runtime_template_token_enabled
    value = os.environ.get("MCP_TEMPLATE_TOKEN_ENABLED")
    if value is None:
        value = _section("mcp").get("templateTokenEnabled")
    return _to_bool(value, DEFAULT_TEMPLATE_TOKEN_ENABLED)


def set_template_token_enabled(value: bool) -> bool:
    """Override template token protection at runtime."""
    global _runtime_template_token_enabled
    _runtime_template_token_enabled = bool(value)
    return _runtime_template_token_enabled


def get_template_token_max_uses() -> int:
    """Maximum successful queued executions allowed for one template token."""
    if _runtime_template_token_max_uses is not None:
        return _runtime_template_token_max_uses
    value = os.environ.get("MCP_TEMPLATE_TOKEN_MAX_USES")
    if value is None:
        value = _section("mcp").get("templateTokenMaxUses")
    max_uses = _to_int(value, DEFAULT_TEMPLATE_TOKEN_MAX_USES)
    return max_uses if max_uses > 0 else DEFAULT_TEMPLATE_TOKEN_MAX_USES


def set_template_token_max_uses(value: int) -> int:
    """Override the per-token execution limit at runtime."""
    global _runtime_template_token_max_uses
    _runtime_template_token_max_uses = int(value)
    return _runtime_template_token_max_uses


def get_template_token_ttl_hours() -> float:
    """Maximum token lifetime in hours."""
    if _runtime_template_token_ttl_hours is not None:
        return _runtime_template_token_ttl_hours
    value = os.environ.get("MCP_TEMPLATE_TOKEN_TTL_HOURS")
    if value is None:
        value = _section("mcp").get("templateTokenTtlHours")
    ttl_hours = _to_float(value, DEFAULT_TEMPLATE_TOKEN_TTL_HOURS)
    return ttl_hours if ttl_hours > 0 else DEFAULT_TEMPLATE_TOKEN_TTL_HOURS


def set_template_token_ttl_hours(value: float) -> float:
    """Override the template token lifetime at runtime."""
    global _runtime_template_token_ttl_hours
    _runtime_template_token_ttl_hours = float(value)
    return _runtime_template_token_ttl_hours


def get_template_authoring_guide_enabled() -> bool:
    """Whether the get_template_authoring_guide MCP tool is exposed."""
    if _runtime_template_authoring_guide_enabled is not None:
        return _runtime_template_authoring_guide_enabled
    value = os.environ.get("MCP_TEMPLATE_AUTHORING_GUIDE_ENABLED")
    if value is None:
        value = _section("mcp").get(
            "templateAuthoringGuideEnabled", DEFAULT_TEMPLATE_AUTHORING_GUIDE_ENABLED
        )
    return _to_bool(value, DEFAULT_TEMPLATE_AUTHORING_GUIDE_ENABLED)


def set_template_authoring_guide_enabled(value: bool) -> bool:
    """Override whether the authoring guide tool is exposed."""
    global _runtime_template_authoring_guide_enabled
    _runtime_template_authoring_guide_enabled = bool(value)
    return _runtime_template_authoring_guide_enabled


def get_http_tools_enabled() -> bool:
    """Whether the HTTP tool API (/mcp-server/api/tools/*) is enabled."""
    if _runtime_http_tools_enabled is not None:
        return _runtime_http_tools_enabled
    value = os.environ.get("MCP_HTTP_TOOLS_ENABLED")
    if value is None:
        value = _section("mcp").get("httpToolsEnabled", DEFAULT_HTTP_TOOLS_ENABLED)
    return _to_bool(value, DEFAULT_HTTP_TOOLS_ENABLED)


def set_http_tools_enabled(value: bool) -> bool:
    """Override whether the HTTP tool API is enabled."""
    global _runtime_http_tools_enabled
    _runtime_http_tools_enabled = bool(value)
    return _runtime_http_tools_enabled


def get_http_tools_token() -> str:
    """Optional bearer token required by the HTTP tool API (empty = disabled)."""
    if _runtime_http_tools_token is not None:
        return _runtime_http_tools_token
    value = os.environ.get("MCP_HTTP_TOOLS_TOKEN")
    if value is None:
        value = _section("mcp").get("httpToolsToken", DEFAULT_HTTP_TOOLS_TOKEN)
    return str(value or "").strip()


def set_http_tools_token(value: str) -> str:
    """Override the HTTP tool API bearer token."""
    global _runtime_http_tools_token
    _runtime_http_tools_token = str(value or "").strip()
    return _runtime_http_tools_token


def get_runtime_settings() -> dict[str, Any]:
    """Return all UI-editable runtime settings as one mapping."""
    return {
        "run_template_timeout": get_run_template_timeout(),
        "update_doc_enabled": get_update_doc_enabled(),
        "embed_workflow_metadata": get_embed_workflow_metadata(),
        "max_concurrency": get_max_concurrency(),
        "template_token_enabled": get_template_token_enabled(),
        "template_token_max_uses": get_template_token_max_uses(),
        "template_token_ttl_hours": get_template_token_ttl_hours(),
        "template_authoring_guide_enabled": get_template_authoring_guide_enabled(),
        "http_tools_enabled": get_http_tools_enabled(),
        "http_tools_token": get_http_tools_token(),
    }


def persist_runtime_settings(target_path: Path | None = None) -> dict[str, Any]:
    """Write current runtime settings to the plugin settings file."""
    values = get_runtime_settings()
    path = Path(target_path) if target_path is not None else _settings_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values, indent=2, ensure_ascii=False), encoding="utf-8")
    return values


# Load persisted UI settings when the module is first imported (plugin mode).
_apply_persisted_settings()
