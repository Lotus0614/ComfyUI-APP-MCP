# HTTP Tool API

[← Back to README](../../README_EN.md) | [Docs Index](../README.md) | [Tool Reference](./tools.md) | [Standalone](./standalone.md)

Besides MCP (`/app-mcp`), the plugin exposes an HTTP tool API with the same behavior as the MCP tools: identical parameter validation, template-token policy, queue concurrency limit, and result format.

All endpoints live under ComfyUI's plugin prefix `/mcp-server/api`.

## Base URL and Toggles

```text
http://<comfyui-host>:<comfyui-port>/mcp-server/api/tools/<tool>
```

- Master switch: management panel **Settings → Runtime settings → Enable HTTP Tool API** (`http_tools_enabled`, on by default). When off, every `/tools/*` request returns `404`.
- Optional auth: **HTTP Tool API Token** (`http_tools_token`, empty by default). When set, requests must send:

  ```text
  Authorization: Bearer <token>
  ```

  Can also be overridden with `MCP_HTTP_TOOLS_TOKEN` / `MCP_HTTP_TOOLS_ENABLED`.
- Settings are persisted in `mcp_settings.json` (override path with `MCP_SETTINGS_FILE`).

## Endpoints

| Endpoint | Method | MCP Tool |
| --- | --- | --- |
| `/tools/{tool}` | POST | Universal entry point; JSON body is the tool arguments |
| `/tools/list_templates` | GET | `list_templates()` |
| `/tools/get_template?name=<name>` | GET | `get_template(name)` |
| `/tools/read_template_doc?name=<name>&title=<title>` | GET | `read_template_doc(name, title)` |
| `/tools/get_template_result?name=<name>&run_id=<run_id>&wait=false&timeout=120` | GET | `get_template_result(...)` |
| `/tools/list_models?folder=loras&keywords=anima` | GET | `list_models(folder, keywords)` |
| `/tools/get_template_authoring_guide` | GET | `get_template_authoring_guide()` (returns `text/markdown`) |
| `/tools/run_template` | POST | `run_template(...)` |
| `/tools/run_templates` | POST | `run_templates(...)` |
| `/tools/update_template_doc` | POST | `update_template_doc(...)` |
| `/tools/upload_image` | POST | `upload_image(source)` |

Read-only tools also accept POST on `/tools/{tool}`; write operations only accept POST (GET returns `405`).

## Request Arguments

POST bodies are JSON objects with the same fields as MCP tool arguments:

| Tool | Arguments |
| --- | --- |
| `list_templates` | none |
| `get_template` | `{"name": "template-name"}` |
| `read_template_doc` | `{"name": "template-name", "title": "section"}` |
| `update_template_doc` | `{"name": "...", "title": "...", "content": "...", "mode": "replace"}` (`mode` optional: `replace` / `append`, default `replace`) |
| `get_template_authoring_guide` | none |
| `upload_image` | `{"source": "local path / URL / data URL"}` |
| `list_models` | `{"folder": "loras", "keywords": "anima"}` (both optional) |
| `run_template` | `{"name": "...", "params": {...}, "wait": true, "template_token": "..."}` (`params` may be an object or JSON string) |
| `run_templates` | `{"pipeline": {...}, "timeout_per_step": 300}` (`pipeline` may be an object or JSON string) |
| `get_template_result` | `{"name": "...", "run_id": "...", "wait": false, "timeout": 120}` |

GET requests use the same names as query parameters. Unknown arguments, missing required arguments, or wrong types return `400` with an explanation.

## Responses

Success responses return the same JSON structure as the MCP tool (no extra `data` wrapper):

```json
{
  "name": "txt2img.app",
  "title": "Text to Image",
  "inputs": {
    "prompt": { "type": "string", "default": "a cat" }
  },
  "outputs": {
    "image": { "type": "image" }
  },
  "docs": ["usage"],
  "template_token_required": false
}
```

`get_template_authoring_guide` returns plain text with `Content-Type: text/markdown`.

Failures return `{"error": "..."}` (possibly with `tip`, `recovery`, `error_code`, same as MCP). HTTP status codes:

| Status | Meaning |
| --- | --- |
| `200` | Success; `run_template` returning `completed` / `queued` / `timeout` (with `run_id`) is a success |
| `400` | Invalid JSON, missing arguments, wrong types, template parameter validation failure |
| `401` | HTTP tool token configured but missing or wrong |
| `403` | Template disabled, feature toggle off (`update_template_doc`, authoring guide), invalid/expired/exhausted template token |
| `404` | Unknown tool, template not found, doc section not found, or HTTP tool API master switch off |
| `405` | GET used on a POST-only tool |
| `429` | ComfyUI queue reached the `max_concurrency` limit |
| `500` | Internal plugin error |
| `502` | ComfyUI rejected the prompt or execution failed; `error` is a readable summary and `comfyui_error` keeps ComfyUI's raw error (node errors / `messages` / exception type and traceback) |

`run_template` timeouts return `200` with `status: "timeout"` and `run_id`; continue with `/tools/get_template_result`, same as MCP.

## Examples

List templates:

```bash
curl http://127.0.0.1:8188/mcp-server/api/tools/list_templates
```

Read a template:

```bash
curl "http://127.0.0.1:8188/mcp-server/api/tools/get_template?name=txt2img.app"
```

Run a template (wait for completion):

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_template \
  -H "Content-Type: application/json" \
  -d '{"name":"txt2img.app","params":{"prompt":"a cat"},"wait":true}'
```

Run with bearer token:

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_template \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <http_tools_token>" \
  -d '{"name":"txt2img.app","params":{"prompt":"a cat"},"wait":false}'
# returns {"status":"queued","run_id":"..."}; poll with get_template_result
```

Batch / pipeline:

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_templates \
  -H "Content-Type: application/json" \
  -d '{"pipeline":{"steps":[
        {"id":"cat","template":"txt2img.app","params":{"prompt":"a cat"}},
        {"id":"dog","template":"txt2img.app","params":{"prompt":"a dog"}}
      ]}}'
```

List models:

```bash
curl "http://127.0.0.1:8188/mcp-server/api/tools/list_models?folder=loras&keywords=anima"
```

Update template docs (requires "Enable Update Template Doc"):

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/update_template_doc \
  -H "Content-Type: application/json" \
  -d '{"name":"txt2img.app","title":"usage","content":"## Usage\nPass prompt.","mode":"replace"}'
```

## Notes

- Both MCP tools and HTTP endpoints share `tool_service.py`, so validation, error classification, and result shaping stay identical.
- Template token protection applies over HTTP too: pass the `template_token` returned by `get_template` into `run_template` / each `run_templates` step.
- The HTTP tool API is independent from the frontend management API (`/templates`, `/settings`, `/workflows`, etc.); legacy `/templates/{name}/execute` and `/templates/{name}/result/{prompt_id}` remain for compatibility.
- `upload_image` can read local files on the server and upload them, and `list_models` / the authoring guide return local paths. When ComfyUI listens publicly with `--listen`, configure `http_tools_token` in settings.
