# ComfyUI MCP Server

[中文](./README.md) | [English](./README_EN.md)

Wrap ComfyUI workflows as MCP tools, so AI assistants can discover templates, run workflows, chain multi-step generation, and handle media outputs without understanding the underlying node graph. The plugin ships its own template binding panel and no longer depends on ComfyUI App Mode.

If you find a bug or want a feature, join the group `1082160486` or open an issue.

## What It Is For

- **Expose ComfyUI to AI assistants**: the AI fills template parameters instead of editing nodes.
- **Built-in template binding panel**: pick a workflow in the management panel, tick the input widgets and output nodes to expose, and write template docs — no App Mode markers in the node graph required.
- **Batch and multi-step execution**: run multiple independent tasks in one call, or pass outputs into later processing steps.
- **Browse local models**: let the AI query `checkpoints`, `loras`, `vae`, and other model folders.

## Quick Start

1. Install the plugin using either method:

   - **ComfyUI Manager (recommended)**: open ComfyUI Manager, search for `app mode mcp`, and click Install.
   - **Git**: clone the repository into ComfyUI's `custom_nodes` directory:

     ```bash
     cd ComfyUI/custom_nodes
     git clone https://github.com/Luo-Lotus/ComfyUI-APP-MCP.git
     cd ComfyUI-APP-MCP
     # Use the same Python interpreter that launches ComfyUI; activate its virtual environment first
     python -m pip install -r requirements.txt
     ```

     For the Windows portable build, run this from the `ComfyUI_windows_portable` directory to use its bundled Python:

     ```powershell
     .\python_embeded\python.exe -m pip install -r .\ComfyUI\custom_nodes\ComfyUI-APP-MCP\requirements.txt
     ```

2. Start or restart ComfyUI. Legacy templates and legacy settings are migrated automatically on startup (see "Upgrade Migration" below).
3. Save the workflow you want to expose in ComfyUI. Optional: add `MarkdownNote` nodes as template source material; new templates are prefilled from them:
   - note titled `title` → template title
   - note titled `description` → template description
   - other titles (e.g. `README`) → template doc sections
4. Click the plugin icon (plug) in the top toolbar to open the management panel, go to **Templates**, click **+ New from Workflow**, pick a workflow and click **Load and Bind**.
   - The frontend converts the workflow into an API prompt in the browser and lists bindable nodes, widgets, and output slots.
5. Configure the template in the editor:
   - **Basic Info**: template name (immutable after creation), title, description
   - **Input Bindings**: tick widgets in the left node list; on the right, edit the public name and default value. Types are inferred automatically as `string / number / boolean / object / array` (no manual selection)
   - **Output Bindings**: tick nodes to expose as outputs and name them; outputs are extracted per node, typically the node that saves the final image/audio/text
   - **Template Docs**: add any number of Markdown doc sections
6. Click **Save Template**. You can later **Edit**, **Regenerate API Prompt**, **Enable/Disable**, or **Delete** it from the template list.
7. Connect your MCP client to `http://127.0.0.1:<comfyui-port>/app-mcp` or `http://127.0.0.1:8189/mcp`.
8. Ask the AI to call `list_templates()` first, then `get_template()`, `run_template()`, or `run_templates()`.

When a workflow changes, click **Regenerate API Prompt** in the template list (or **Reload from Workflow** in the editor). Existing bindings are re-matched by `(api_key, widget)`; bindings whose widget no longer exists are flagged as invalid. If the input list changed, ask the AI to read the template again.

If a workflow should use a random seed on every run, name the bound widget or its public input name `seed`; the runtime fills a random value automatically and the AI does not need to pass it. Other inputs are never randomized by default. You can also mark any input explicitly with `"auto_random": true` in the template JSON.

## Connection URLs

| Entry | URL | Notes |
| --- | --- | --- |
| ComfyUI proxy entry | `http://127.0.0.1:<comfyui-port>/app-mcp` | Access MCP through the ComfyUI port |
| Direct MCP entry | `http://127.0.0.1:8189/mcp` | Starts with ComfyUI and works the same way |

MCP client config example:

```json
{
  "mcpServers": {
    "comfyui": {
      "url": "http://127.0.0.1:<comfyui-port>/app-mcp"
    }
  }
}
```

You can also set `url` to:

```text
http://127.0.0.1:8189/mcp
```

For remote ComfyUI access, start ComfyUI with `python main.py --listen`.

For LAN or remote access, replace `127.0.0.1` with the actual ComfyUI/MCP host. See [Standalone and Remote Access](./docs/en/standalone.md) for deployment details.

## Common Tools

| Tool | Purpose | When To Use |
| --- | --- | --- |
| `list_templates()` | List available templates | First step before using the service |
| `get_template(name)` | Read parameters, outputs, and doc entries | Before running a template |
| `read_template_doc(name, title)` | Read extra template docs | When `description` points to more docs |
| `update_template_doc(name, title, content)` | Replace or append a template doc section | When the AI should maintain template docs; requires the "Enable Update Template Doc" setting |
| `get_template_authoring_guide()` | Return a plain-text guide for creating/modifying templates, schema, and resolved paths | When an agent wants to create or edit templates itself; controlled by the "Expose Template Authoring Guide Tool" setting |
| `run_template()` | Run one template | Text-to-image, image-to-image, upscale, post-process, etc. |
| `run_templates()` | Run batch or multi-step tasks and return every step result | Repeat one template with different params, or generate → upscale workflows |
| `upload_image(source)` | Upload a new user-provided image (compatibility tool) | Use only when a standalone upload result is needed; prefer `@{ref}` in template params, returns `image` + `tip` |
| `list_models(folder, keywords)` | Browse model folders | When selecting checkpoints, LoRAs, VAEs, etc.; supports spaces/`&` AND and `\|` OR |
| `get_template_result()` | Poll or continue waiting | When a run times out or is async |

See [Tool Reference](./docs/en/tools.md) for full parameters, return formats, and examples.

## Frontend Management

Click the plugin icon in the top toolbar to open the management panel (nothing lives in ComfyUI Settings anymore):

- **Template List**: search, new from workflow, edit, regenerate API prompt, enable/disable, delete
- **Template Editor**:
  - Basic Info: template name, title, description
  - Input Bindings: search nodes and tick widgets, set public names and defaults
  - Output Bindings: tick output nodes and name them
  - Template Docs: multiple Markdown sections
- **Settings**: run timeout, max concurrency, template token toggle/uses/lifetime, enable update-template-doc, expose authoring-guide tool, embed workflow metadata in images
- **Maintenance**: clear the upload cache

### How Templates and Settings Are Stored

- Bindings anchor on `(api_key, widget)` in the API prompt; the API prompt is generated in the browser by `app.graphToPrompt()`, so ComfyUI UI workflow formats are no longer parsed. The UI workflow is stored opaquely only for image metadata and never has runtime values injected.
- Template files live in `templates/<name>.json` inside the plugin directory with `schema_version: 2`:

    ```json
    {
      "schema_version": 2,
      "name": "txt2img.app",
      "title": "Text to Image",
      "description": "Template description",
      "disabled": false,
      "docs": { "usage": "Markdown content" },
      "api_prompt": { "3": { "class_type": "KSampler", "inputs": { "...": "..." } } },
      "inputs": {
        "prompt": { "api_key": "6", "widget": "text", "type": "string", "widget_type": "STRING", "default": "..." }
      },
      "outputs": {
        "image": { "api_key": "9", "type": "image", "comfy_type": "IMAGE", "title": "Save Image" }
      },
      "workflow": { "nodes": [], "links": [] }
    }
    ```

- Template docs live in the template JSON `docs` field; the runtime no longer reads `MarkdownNote` nodes, and editing docs never rewrites the user's ComfyUI workflow files.
- Runtime settings are stored in `mcp_settings.json` in the plugin directory (override with `MCP_SETTINGS_FILE`) and are persisted immediately when changed in the panel's Settings page.

### Upgrade Migration

An idempotent migration runs automatically on startup:

- Legacy templates (missing `schema_version` or version < 2) are upgraded to v2: input/output types become the 5 basic types with `widget_type` preserved, `seed` inputs get `auto_random`, named `MarkdownNote` docs (other than `title`/`description`) are imported into `docs`, and legacy binding fields are dropped. Legacy templates keep working without re-binding.
- If the plugin's own `mcp_settings.json` does not exist yet, legacy `MCPServer.*` values are imported once from ComfyUI `user/default/comfy.settings.json`; existing plugin settings are never overwritten.
- Migration failures are logged and never block startup.

See [Tool Reference: Frontend Management](./docs/en/tools.md#comfyui-frontend-management) for details.

## Documentation

| Doc | Content |
| --- | --- |
| [Tool Reference](./docs/en/tools.md) | MCP tool parameters, return formats, template chaining, uploads, model lookup, frontend management |
| [Standalone and Remote Access](./docs/en/standalone.md) | Environment variables, standalone config, media proxy, client setup |
| [Troubleshooting](./docs/en/troubleshooting.md) | Empty templates, empty outputs, image inputs, remote access, logs |
| [Development Notes](./docs/en/development.md) | Code layout, testing guidance, development commands |
| [Data Flow](./data-flow.md) | Template creation, execution, and migration data flow |
| [Documentation Index](./docs/README.md) | Chinese and English doc entry points |

## Most Common Issues

### Workflow Not Found When Creating a Template

The new-template dialog lists workflows saved on the ComfyUI server (under ComfyUI `user/default/workflows`). Save the workflow with **Save** in ComfyUI first; **Export** to a local file will not make it appear.

Plugin mode automatically reads ComfyUI's actual startup port, so custom ports require no extra configuration. To override the auto-detected address, set this before startup:

```bash
COMFYUI_URL=http://<comfyui-host>:<port>
```

### Input Values Filled by the AI Do Not Take Effect

Make sure the parameter names passed by the AI exactly match the template parameters returned by `get_template()`.

Do not bind a node's custom UI options as inputs because the AI cannot interpret them. Bind the data input field above the custom UI instead; it usually stores the actual data selected in the custom UI. After confirming its format, explain the field structure and expected values in the template `description` or template docs.

If the workflow changed, click **Regenerate API Prompt** in the template list, confirm no binding is flagged as invalid, and ask the AI to call `get_template()` again.

### Images Cannot Be Sent Through AstrBot or Similar Platforms

Check that the **Output Bindings** in the template editor include the node that saves the final image (Save Image), and give each output a clear public name.

Check that the AI passes the correct argument type to the platform's send tool. A common mistake is passing an image URL into a local-file `path` argument. If the tool distinguishes `url`, `image_url`, `file`, and `path`, use the field required by that tool.

### Letting an Agent Create or Modify Templates Itself

Enable **Expose Template Authoring Guide Tool** under the panel's **Settings → Runtime settings**, then ask the AI to call `get_template_authoring_guide()`. It returns a Markdown guide with resolved paths (templates directory, settings file, workflows directory, plugin API base) plus the template JSON schema and step-by-step creation/editing instructions. The agent can also call the plugin HTTP API (`/mcp-server/api/templates`) or edit `templates/*.json` directly.

See [Troubleshooting](./docs/en/troubleshooting.md) for more checks.
