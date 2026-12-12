# Tool Reference

[← Back to README](../../README_EN.md) | [Docs Index](../README.md) | [Standalone](./standalone.md) | [Troubleshooting](./troubleshooting.md)

This page describes MCP tool parameters, return formats, and recommended usage.

## Recommended Flow

1. Call `list_templates()` to discover available templates.
2. Call `get_template(name)` to read inputs, outputs, and doc entries.
3. If `description` points to extra docs, call `read_template_doc(name, title)`.
4. Call `run_template()` for one task, or `run_templates()` for multiple independent or connected tasks.
5. If a run times out, continue with `get_template_result()`.

## Tool Summary

| Tool | Purpose |
| --- | --- |
| `list_templates()` | List available templates with names and titles only |
| `get_template(name)` | Read template inputs, outputs, description, and doc titles |
| `read_template_doc(name, title)` | Read a specific template doc section |
| `run_template(name, params, wait)` | Run one template |
| `run_templates(pipeline, timeout_per_step)` | Run multiple tasks sequentially, connected via inline refs |
| `upload_image(source)` | Upload a new image provided by the user |
| `list_models(folder, keywords)` | Browse model folders or files |
| `get_template_result(name, run_id, wait, timeout)` | Poll or continue waiting for a result |

## `list_templates()`

Lists all enabled templates.

The response stays lightweight and only includes information needed for choosing a template:

```json
[
  {
    "name": "txt2img.app",
    "title": "Text to Image"
  }
]
```

## `get_template(name)`

Reads template details before execution.

Returned fields:

- `name`: template name
- `title`: title from the workflow `title` Markdown Note
- `description`: description from the `description` Markdown Note
- `inputs`: public parameters with type, default value, and constraints
- `outputs`: stable output names and types without ComfyUI node IDs
- `docs`: doc titles readable through `read_template_doc()`
- `template_token_required`: whether execution currently requires a token
- `template_token`: execution token issued when token protection is enabled
- `template_token_expires_at`, `template_token_max_uses`: token expiry and maximum uses

Notes:

- Internal execution fields such as `node_id`, `api_key`, and `widget` are hidden from AI clients.
- An input named `seed` is randomized at runtime and does not need to be passed by the AI.
- Disabled templates cannot be queried.

## `read_template_doc(name, title)`

Reads a specific template doc section.

Parameters:

- `name`: template name
- `title`: doc title, such as `usage`, `examples`, or `tips`

Use Markdown Notes for detailed prompt rules, examples, and caveats. Mention the doc title in `description` when the AI should read it on demand.

## `run_template(name, params, wait=true, template_token=null)`

Runs one template.

Parameters:

- `name`: template name
- `params`: JSON string for template inputs, for example `'{"prompt": "a cat"}'`. Any string value may embed references inline as `@{<ref>}` (see [Inline References](#inline-references-ref)).
- `wait`: whether to wait for completion, default `true`
- `template_token`: required when token protection is enabled; use the field returned by `get_template()`

A token expires when either its successfully queued execution limit or lifetime is reached. Call `get_template()` again for the current schema and a new token. Invalid parameters, a full queue, and failed submissions do not consume a use.

This token prevents agents from reusing stale template context after compaction. It is not an authentication or access-control mechanism.

For `wait=true`, the default timeout is controlled by **Settings → MCP Server → Execution → Run Template Timeout** and defaults to `120` seconds.

### Completed Result

```json
{
  "status": "completed",
  "outputs": {
    "final_prompt": {
      "type": "text",
      "value": "a cute cat, masterpiece",
      "ref": "result://abc-123/final_prompt/0"
    },
    "output_image": {
      "type": "image",
      "url": "http://127.0.0.1:8188/view?filename=output.png&type=output",
      "ref": "result://abc-123/output_image/0",
      "markdown": "![output_image](http://127.0.0.1:8188/view?filename=output.png&type=output)"
    }
  }
}
```

Notes:

- Text outputs include `type`, `value`, and `ref`.
- Media outputs such as images, audio, and GIFs include `type`, `url`, `ref`, and `markdown`.
- `markdown` is returned only when a media resource should be displayed. Plain text outputs do not include it.
- `ref` is an opaque reference that can be embedded inline in the next call's `params` as `@{<ref>}`.

### Timeout Result

```json
{
  "status": "timeout",
  "run_id": "abc-123",
  "template": "txt2img.app",
  "outputs": {},
  "error": "Timed out after 120s",
  "continue_hint": "Use get_template_result(name, run_id, wait=true) to continue waiting for the same prompt."
}
```

A timeout does not mean the generation failed. Continue waiting with `get_template_result(name, run_id, wait=true)`.

## Inline References (`@{ref}`)

Any string value in `params` may embed a reference inline as `@{<ref>}`, where `<ref>` is the exact `result://...` (from `run_template`) or `step://...` (from `run_templates`) string returned in a prior output's `ref` field.

Image inputs may also directly reference a local path, `file://` URI, HTTP(S) URL, or
Base64 data URL, for example `{"image": "@{/tmp/input.png}"}`. The server uploads
the source automatically and substitutes the ComfyUI filename.

- **Text outputs** are substituted as-is, enabling free concatenation: `{"prompt": "Caption: @{result://abc-123/caption/0}. Style: anime"}`
- **Image/GIF outputs** resolve to an uploaded filename and should be used as the whole value of an image input: `{"image": "@{result://abc-123/output_image/0}"}`

This is how template-generated images are passed between calls — never download and re-upload them with `upload_image()`.

Single-step chaining example:

```python
result1 = run_template("txt2img.app", '{"prompt": "a cute cat"}')

result2 = run_template(
    "upscale.app",
    '{"image": "@{result://abc-123/output_image/0}"}'
)
```

`upload_image()` is retained for standalone upload results and legacy clients. It is not
needed before passing an image ref to a template, and template-generated images should
never be downloaded and uploaded again.

## `run_templates(pipeline, timeout_per_step=300)`

Runs multiple tasks sequentially in one call and returns every step's complete result. Use it for independent batch jobs (including running one template multiple times with different params) or for dependent pipelines. Add a `step://` ref only when a later task needs an earlier output.

Multiple independent tasks:

```json
{
  "steps": [
    {
      "id": "cat",
      "template": "txt2img",
      "template_token": "<token from get_template>",
      "params": {"prompt": "a cat"}
    },
    {
      "id": "dog",
      "template": "txt2img",
      "template_token": "<token from get_template>",
      "params": {"prompt": "a dog"}
    }
  ]
}
```

Reference an earlier output inline only when a task needs it:

```json
{
  "steps": [
    {
      "id": "generate",
      "template": "txt2img",
      "template_token": "<txt2img token>",
      "params": {
        "prompt": "a cat"
      }
    },
    {
      "id": "upscale",
      "template": "upscale",
      "template_token": "<upscale token>",
      "params": {
        "image": "@{step://generate/output_image/0}",
        "scale": 2
      }
    }
  ]
}
```

On success, every step includes a complete result with the same structure as `run_template()`:

```json
{
  "status": "completed",
  "steps": [
    {
      "id": "generate",
      "template": "txt2img",
      "status": "completed",
      "outputs": {
        "output_image": {
          "type": "image",
          "url": "http://127.0.0.1:8188/view?filename=generated.png&type=output",
          "ref": "result://generate-run-id/output_image/0",
          "markdown": "![output_image](http://127.0.0.1:8188/view?filename=generated.png&type=output)"
        }
      }
    },
    {
      "id": "upscale",
      "template": "upscale",
      "status": "completed",
      "outputs": {
        "output_image": {
          "type": "image",
          "url": "http://127.0.0.1:8188/view?filename=upscaled.png&type=output",
          "ref": "result://upscale-run-id/output_image/0",
          "markdown": "![output_image](http://127.0.0.1:8188/view?filename=upscaled.png&type=output)"
        }
      }
    }
  ]
}
```

Notes:

- `timeout_per_step` is the timeout for each step in seconds.
- Steps that don't reference each other are independent tasks.
- `run_templates()` uses `step://<step-id>/<output-name>/<index>` refs.
- A normal `run_template()` result uses `result://` refs.
- Every step includes `id`, `template`, and the same `status`, `outputs`, `error`, `run_id`, and related result fields as a single-template run.
- The top level only describes pipeline status and does not duplicate the final step output.

## `upload_image(source)`

Uploads a new user-provided image to ComfyUI.

Supported sources:

- Local path: `E:/photos/input.png`
- HTTP URL: `https://example.com/image.png`
- Base64: `data:image/png;base64,iVBOR...`

The upload preserves the original extension and stores the unique file under
ComfyUI's `input/mcp_cache` directory. The compact success response contains only
the template-ready path and guidance:

```json
{
  "image": "mcp_cache/mcp_4b2f...a91c.png",
  "tip": "..."
}
```

`image` can be passed directly as a template image input. The tip documents these
ref forms:

- Local: `{"image": "@{C:/images/input.png}"}`
- `file://`: `{"image": "@{file:///C:/images/input.png}"}`
- Remote: `{"image": "@{https://example.com/input.png}"}`
- Base64: `{"image": "@{data:image/png;base64,...}"}`
- Previous `run_template` output: `@{result://<run-id>/<output>/0}`
- Previous `run_templates` step: `@{step://<step-id>/<output>/0}`

You normally do not need to call `upload_image` before a template; pass the image
ref directly.


## `list_models(folder="", keywords="")`

Queries ComfyUI model folders or model files.

- Without `folder`: returns queryable model folders.
- With `folder`: returns files in that folder, such as `checkpoints`, `loras`, `vae`, or `controlnet`.
- `keywords`: optional case-insensitive search expression. Spaces or `&` mean AND,
  `|` means OR, and `&` has higher precedence than `|`; for example,
  `foo&bar|baz` means `(foo AND bar) OR baz`.

## `get_template_result(name, run_id, wait=false, timeout=300)`

Polls execution status or continues waiting for a result.

- `wait=false`: returns current status immediately.
- `wait=true`: blocks until completion or timeout.
- `timeout`: wait timeout in seconds.

## ComfyUI Frontend Management

In **Settings → MCP Server**:

- **Execution → Run Template Timeout**: configure the default timeout for `run_template(wait=true)`
- **Execution → Require Template Tokens**: require `get_template()` before execution to obtain a token
- **Execution → Template Token Max Uses / Lifetime**: expire a token when either its queued-use count or lifetime is reached
- **Templates**: view, refresh, enable, disable, and delete templates
- **Create from Workflow**: search and select one or more workflows, or select all current search results. Changing the search keeps your selections. Select a single workflow to preview its inputs and outputs. Manual creation does not require a `title` Markdown Note and does not overwrite existing templates, even if disabled. One failure does not stop the batch; the result shows created, skipped, and failed counts with failure reasons. Failed items stay selected for retry.
- **Auto Extract Templates**: scan workflows with a `title` Markdown Note and create missing templates
- **Batch Refresh Templates**: re-extract inputs, outputs, title, and description from same-name workflows
- **Export Templates**: export current template JSON files as `mcp-templates.zip`

The exported archive contains only template files:

```text
mcp-templates.zip
└── templates/
    ├── txt2img.json
    └── upscale.json
```
