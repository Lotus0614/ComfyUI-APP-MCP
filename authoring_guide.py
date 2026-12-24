"""Build the agent-facing template authoring guide (returned as plain text)."""

from __future__ import annotations

import json

try:
    from . import config
except ImportError:
    import config


_TEMPLATE_EXAMPLE = {
    "schema_version": 2,
    "name": "txt2img_demo",
    "title": "Demo text to image",
    "description": "Minimal text-to-image template.",
    "disabled": False,
    "docs": {
        "usage": "Pass `prompt`; optionally override `steps` and `seed`.",
    },
    "api_prompt": {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["4", 0],
                "seed": 123456,
                "steps": 20,
                "cfg": 7.0,
                "sampler_name": "euler",
                "scheduler": "normal",
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
                "denoise": 1.0,
            },
            "_meta": {"title": "KSampler"},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "a lighthouse at dusk", "clip": ["4", 1]},
            "_meta": {"title": "Positive Prompt"},
        },
    },
    "inputs": {
        "prompt": {
            "api_key": "6",
            "widget": "text",
            "type": "string",
            "widget_type": "STRING",
            "default": "a lighthouse at dusk",
        },
        "steps": {
            "api_key": "3",
            "widget": "steps",
            "type": "number",
            "widget_type": "INT",
            "default": 20,
            "min": 1,
            "max": 100,
            "step": 1,
        },
        "seed": {
            "api_key": "3",
            "widget": "seed",
            "type": "number",
            "widget_type": "INT",
            "default": 123456,
            "auto_random": True,
        },
    },
    "outputs": {
        "image": {
            "api_key": "9",
            "type": "image",
            "comfy_type": "IMAGE",
            "title": "Save Image",
        }
    },
}


def _workflows_dir() -> str:
    """Best-effort ComfyUI user workflows directory next to this plugin."""
    comfy_root = config.BASE_DIR.parent.parent
    return str(comfy_root / "user" / "default" / "workflows")


def build_template_authoring_guide() -> str:
    """Return a self-contained guide for creating and editing templates."""
    comfyui_url = config.get_comfyui_api_url()
    public_url = config.get_comfyui_public_url()
    api_base = f"{comfyui_url}/mcp-server/api"
    templates_dir = str(config.get_template_dir())
    settings_file = str(config._settings_file_path()) if hasattr(config, "_settings_file_path") else ""
    plugin_dir = str(config.BASE_DIR)
    workflows_dir = _workflows_dir()
    example = json.dumps(_TEMPLATE_EXAMPLE, indent=2, ensure_ascii=False)
    update_doc_state = "enabled" if config.get_update_doc_enabled() else "disabled"
    token_state = "enabled" if config.get_template_token_enabled() else "disabled"

    return f"""# ComfyUI MCP Template Authoring Guide

This is a skill-style reference for creating and modifying workflow templates.
Templates are plain JSON files read from disk on every request — no restart is
needed after edits.

## 1. Environment (already resolved for you)

- ComfyUI HTTP API: {comfyui_url}
- Plugin HTTP API base: {api_base}
- MCP HTTP endpoint: {public_url}/app-mcp
- HTTP tool API (same tools as MCP): {api_base}/tools/<tool> (POST; read-only tools accept GET)
- Templates directory: {templates_dir}
- Plugin settings file: {settings_file}
- Plugin source directory: {plugin_dir}
- ComfyUI user workflows directory: {workflows_dir}
- Current toggles: update_template_doc={update_doc_state}, template tokens={token_state}

## 2. Mental model

- A template's binding anchor is its `api_prompt`: the ComfyUI **API-format**
  prompt object, e.g. `{{"3": {{"class_type": "KSampler", "inputs": {{...}}, "_meta": {{"title": "..."}}}}}}`.
- Node keys are strings; subgraph-internal nodes are already flattened by the
  frontend into keys like `"150:124"`. Treat them as opaque keys.
- Values in `api_prompt[key].inputs` are either widget values (numbers, strings,
  booleans, lists) or links written as `[source_api_key, output_slot]`.
  A link is never a bindable widget.
- Every template input binds to `(api_key, widget)`. Every output binds to a
  node `api_key` and is extracted node-level from ComfyUI results.
- The UI `workflow` field is stored opaquely only for PNG metadata embedding.
  It is never parsed for bindings and is optional.
- Docs live in the template's own `docs` object; the plugin never reads or
  writes `MarkdownNote` nodes at runtime and never touches the user's workflow file.

## 3. Template JSON schema (`schema_version: 2`)

Example:

```json
{example}
```

Field rules:

- `name`: identifier, also used as `<safe_name>.json` (path separators and
  `\\/:*?"<>|` are replaced with `_`). Must be non-empty.
- `title` / `description`: human-facing strings shown in lists and `get_template`.
- `disabled`: `true` hides the template from MCP discovery/execution but keeps the file.
- `docs`: `{{ "<section title>": "<markdown>" }}`. `get_template` returns doc titles;
  `read_template_doc` returns content by title.
- `inputs`: keyed by **display name exposed to MCP callers**. Each entry requires
  non-empty `api_key` and `widget`; `api_key` must exist in `api_prompt` and
  `widget` should exist in `api_prompt[api_key].inputs`.
  - `type`: only `string`, `number`, `boolean`, `object`, `array` (inferred; do not
    write `INT`/`FLOAT`/`STRING` here).
  - `widget_type` (optional): original ComfyUI widget type (`INT`, `FLOAT`, `STRING`,
    `BOOLEAN`, `COMBO`, ...). Used at run time to coerce values (e.g. `3.7` -> `3`
    for `INT`). Copy it from the inspect result instead of inventing it.
  - `default`, `min`, `max`, `step`, `options`: optional; copy from inspect.
  - `auto_random: true`: run time generates a fresh random integer per call
    (hidden from public schema unless caller passes it explicitly). Use only for
    seed-like widgets; an input named `seed` is treated as auto-random even without
    the flag.
  - Defaults are expected to match `api_prompt[api_key].inputs[widget]`; creating a
    template through `POST /templates` syncs defaults into `api_prompt` automatically.
    If you edit JSON directly or use `PUT`, patch both places.
- `outputs`: keyed by display name. Each entry needs `api_key`; include `type`
  (`image` | `audio` | `text`), `comfy_type`, and `title` (node title).
- `workflow` (optional): raw UI workflow, copied as-is.

## 4. Creating a template from a workflow

### Step 1 — Read the workflow

- Plugin proxy: `GET {api_base}/workflows` -> `{{"workflows": [{{"name": "...", "path": "..."}}]}}`
- Plugin proxy: `GET {api_base}/workflows/<name>` -> raw workflow JSON
- Or read files directly from `{workflows_dir}` (same JSON files).

### Step 2 — Obtain the `api_prompt`

The backend does **not** convert UI graphs to API prompts (that requires the
ComfyUI frontend). In order of reliability:

1. Run/ask the user to open the plugin panel (top-bar plug button) ->
   "模板 -> 从工作流新建", pick the workflow, and bind inputs/outputs there. This
   is the most reliable path, especially for subgraphs.
2. If the workflow has been executed recently in ComfyUI, fetch
   `GET {comfyui_url}/history?max_items=5` and read `entry["prompt"][2]` — it is the
   exact API-format prompt ComfyUI ran (subgraphs already expanded).
3. If the user exported the workflow via ComfyUI's "Export (API)" option, that
   JSON file *is* the `api_prompt`.

### Step 3 — Inspect bindable nodes and widgets

`POST {api_base}/templates/inspect` with body `{{"api_prompt": <api_prompt>}}`.
Response:

```
{{"nodes": [
  {{"api_key": "3", "class_type": "KSampler", "title": "KSampler", "is_subgraph": false,
    "widgets": [{{"name": "steps", "type": "number", "widget_type": "INT",
                 "default": 20, "min": 1, "max": 100, "step": 1}}],
    "outputs": [{{"index": 0, "name": "LATENT", "type": "LATENT"}}]}}
]}}
```

Only widgets that exist in `api_prompt` and are not links are listed. Use the
returned `name`/`widget_type`/`default`/`min`/`max`/`step`/`options` verbatim.

### Step 4 — Save the template

Three equivalent ways:

- `POST {api_base}/templates` with body
  `{{"name", "title", "description", "docs", "inputs", "outputs", "api_prompt", "workflow", "disabled"}}`
  (creates/overwrites the template file; defaults are synced into `api_prompt`).
- `PUT {api_base}/templates/<name>` with the same fields to update an existing one.
- Write `{templates_dir}/<safe_name>.json` directly with the schema above.

Choose input display names that read well for agents: short, stable, no spaces
where possible (Chinese display names are allowed). Prefer exposing only the
meaningful knobs (prompt text, dimensions, steps, cfg, seed) and leave internal
wiring bound in `api_prompt`.

### Step 5 — Docs

- For new templates created from a workflow, prefill docs from `MarkdownNote`
  nodes in the UI workflow: node title `title` -> `template.title`, `description`
  -> `template.description`, `README` or other titles -> a section in `docs`.
  This is a creation-time convenience only.
- Write concise Markdown: what the template does, required inputs, useful
  presets, and any model requirements. Do not modify the source workflow file.

### Step 6 — Verify

- `GET {api_base}/templates/<name>?include_disabled=1` returns the saved file.
- MCP: `get_template(name)` shows the public schema; `run_template(name, params)`
  runs it with a JSON params string.

## 5. Modifying an existing template

Locate it with `GET {api_base}/templates` or by reading `{templates_dir}`.

| Change | How |
| --- | --- |
| Docs section | MCP `update_template_doc(name, title, content, mode)` (currently {update_doc_state}; requires "Enable Update Template Doc"), or `PUT {api_base}/templates/<name>` with `{{"docs": {{...}}}}` |
| Title / description | `PUT {api_base}/templates/<name>` with `title` / `description` |
| Enable / disable | `PUT {api_base}/templates/<name>` with `{{"disabled": true/false}}` |
| Rename a display input/output | Edit `inputs`/`outputs` keys; keep values intact and unique |
| Change an input default | Update `inputs.<label>.default` **and** `api_prompt[api_key].inputs[widget]` |
| Add / remove an input | Re-run Step 3 against the template's `api_prompt`; keep `(api_key, widget)` valid |
| Add / remove an output | Bind a node key that exists in `api_prompt` |
| Workflow changed upstream | Regenerate the API prompt in the plugin editor ("从工作流重新加载" / "重新生成 API Prompt"), re-check bindings, `PUT` new `api_prompt` + `inputs` + `outputs` |

Rules when editing:

- Keep `schema_version: 2`; keep `name` matching the file name.
- Never put link arrays (`["4", 0]`) into an input `default`.
- Remove stale bindings instead of leaving `api_key`/`widget` that no longer exist
  in `api_prompt` (they validate fine on save but fail or no-op at run time).
- Changing `type` to one of the five basic types only affects MCP schema/validation;
  `widget_type` controls ComfyUI-level coercion.
- After any edit, re-run `get_template(name)` to confirm the public schema changed
  as intended.

## 6. Runtime behavior worth knowing

- `run_template` / `run_templates` only accept input names present in `inputs`;
  values are coerced by `widget_type`/`type` before being injected into
  `api_prompt[api_key].inputs[widget]`.
- `auto_random`/`seed` inputs are randomized on every run unless the caller passes
  an explicit value.
- Outputs are read node-level from ComfyUI history outputs by `api_key`; output
  names are the `outputs` keys.
- Execution results expose `ref` values such as `@{{result://<run-id>/<output>/0}}`
  and `@{{step://<step-id>/<output>/0}}`; image inputs accept `@{{local path}}`,
  `@{{file://...}}`, `@{{https://...}}`, `@{{data:image/...}}`.
- If template tokens are enabled ({token_state} currently), callers must pass the
  `template_token` returned by `get_template`.

## 7. Quick checklist

1. Workflow JSON acquired from `{workflows_dir}` or `{api_base}/workflows`.
2. `api_prompt` acquired (editor / `/history` / Export API) and inspected.
3. `inputs` (api_key + widget + inferred type + widget_type), `outputs`, `docs` chosen.
4. Saved via `POST/PUT {api_base}/templates` or direct file under `{templates_dir}`.
5. Verified with `get_template` and a test `run_template`.
"""
