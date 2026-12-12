# ComfyUI MCP Server

[中文](./README.md) | [English](./README_EN.md)

Wrap ComfyUI App Mode workflows as MCP tools, so AI assistants can discover templates, run workflows, chain multi-step generation, and handle media outputs without understanding the underlying node graph.

## What It Is For

- **Expose ComfyUI to AI assistants**: the AI fills template parameters instead of editing nodes.
- **Reuse App Mode workflows**: mark inputs and outputs in the ComfyUI frontend, then create MCP templates.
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

2. Start or restart ComfyUI with a version that supports App Mode.
3. Open a workflow and enter **App Builder** from the top-left menu.
4. Mark AI-editable fields as inputs, mark result nodes as outputs, and give inputs clear parameter names.
5. Add Markdown Note nodes for template docs:

   - `title`: short title shown in the template list
   - `description`: detailed description shown in template details
   - Other headings: extra docs that can be read on demand

6. Go to **Settings → MCP Server → Templates → Create from Workflow** and select one or more workflows. Existing templates are not overwritten.
7. Connect your MCP client to `http://127.0.0.1:<comfyui-port>/app-mcp` or `http://127.0.0.1:8189/mcp`.
8. Ask the AI to call `list_templates()` first, then `get_template()`, `run_template()`, or `run_templates()`.

After changing a workflow, click **Refresh** on the same-name template in the settings panel. If inputs changed, ask the AI to read the template again.

If a workflow should use a random seed on every run, name the corresponding App Builder input `seed`. Runtime fills it automatically, so the AI does not need to pass it.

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
| `run_template()` | Run one template | Text-to-image, image-to-image, upscale, post-process, etc. |
| `run_templates()` | Run batch or multi-step tasks and return every step result | Repeat one template with different params, or generate → upscale workflows |
| `upload_image(source)` | Upload a new user-provided image (compatibility tool) | Use only when a standalone upload result is needed; prefer `@{ref}` in template params, returns `image` + `tip` |
| `list_models(folder, keywords)` | Browse model folders | When selecting checkpoints, LoRAs, VAEs, etc.; supports spaces/`&` AND and `|` OR |
| `get_template_result()` | Poll or continue waiting | When a run times out or is async |

See [Tool Reference](./docs/en/tools.md) for full parameters, return formats, and examples.

## Frontend Management

In **Settings → MCP Server**, you can:

- Configure the default `run_template(wait=true)` timeout
- Configure template execution tokens, maximum uses, and token lifetime
- Select one or more workflows to create templates, or refresh, enable, disable, and delete existing templates
- Scan workflows with a `title` Markdown Note and create missing templates
- Batch refresh existing templates
- Export templates as a zip for standalone deployment

See [Tool Reference: Frontend Management](./docs/en/tools.md#comfyui-frontend-management) for details.

## Documentation

| Doc | Content |
| --- | --- |
| [Tool Reference](./docs/en/tools.md) | MCP tool parameters, return formats, template chaining, uploads, model lookup |
| [Standalone and Remote Access](./docs/en/standalone.md) | Environment variables, standalone config, media proxy, client setup |
| [Troubleshooting](./docs/en/troubleshooting.md) | Empty templates, empty outputs, image inputs, remote access, logs |
| [Development Notes](./docs/en/development.md) | Code layout, testing guidance, development commands |
| [Documentation Index](./docs/README.md) | Chinese and English doc entry points |

## Most Common Issues

### Workflow Not Found When Creating a Template

Plugin mode automatically reads ComfyUI's actual startup port, so custom ports require no extra configuration. To override the auto-detected address, set this before startup:

```bash
COMFYUI_URL=http://<comfyui-host>:<port>
```

### Input Values Filled by the AI Do Not Take Effect

Make sure the parameter names passed by the AI exactly match the template parameters returned by `get_template()`.

Do not directly mark a node's custom UI options as inputs because the AI cannot identify these options. Instead, try marking the data input field above the custom UI as an input; this field usually stores the actual data selected in the custom UI. After confirming its data format, explain the field structure and expected values in the template `description` so the AI knows how to fill it.

### Images Cannot Be Sent Through AstrBot or Similar Platforms

Check that all inputs and outputs are configured in App Builder. In particular, the outputs must include a Save Image node.

Check that the AI passes the correct argument type to the platform's send tool. A common mistake is passing an image URL into a local-file `path` argument. If the tool distinguishes `url`, `image_url`, `file`, and `path`, use the field required by that tool.

See [Troubleshooting](./docs/en/troubleshooting.md) for more checks.
