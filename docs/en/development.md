# Development Notes

[← Back to README](../../README_EN.md) | [Docs Index](../README.md) | [Tool Reference](./tools.md) | [Troubleshooting](./troubleshooting.md)

## File Layout

```text
ComfyUI-APP-MCP/
├── __init__.py          # ComfyUI plugin entry, starts MCP service
├── server.py            # MCP tool definitions and tool visibility filtering
├── authoring_guide.py   # Plain-text template authoring guide (get_template_authoring_guide)
├── migration.py         # One-time migration for legacy templates (schema v1→v2) and settings
├── standalone.py        # Standalone MCP HTTP entry
├── config.py            # JSON config, environment variables, runtime settings persistence
├── template_manager.py  # Template CRUD, binding catalog (api_prompt), execution engine
├── comfyui_client.py    # ComfyUI HTTP client
├── routes.py            # ComfyUI frontend API routes and MCP proxy
├── js/                  # ComfyUI frontend plugin (Preact + htm, top toolbar entry)
├── docs/                # Detailed documentation
├── templates/           # Template JSON storage, ignored by Git
├── mcp_settings.json    # Persisted panel settings, ignored by Git
└── TEST_PLAN.md         # Manual test plan
```

## Common Commands

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Start standalone:

```bash
python standalone.py --config standalone_example/mcp.config.json
```

Python syntax check:

```bash
python -m compileall .
```

## Frontend Development

Frontend code lives under `js/` and uses Preact + htm (vendored under `js/lib/vendor/`) instead of ComfyUI's native DOM widgets:

- `js/lib/preact.js`: exports the `html` template tag and hooks
- `js/core/`: HTTP helpers, i18n, and browser-side workflow → API prompt conversion (`app.graphToPrompt`)
- `js/ui/`: `Modal.js` (custom dialog), `Panel.js` (panel shell), `TemplateList.js`, `TemplateEditor.js`, `SettingsPage.js`
- `js/style.css`: layered surface styles based on ComfyUI CSS variables
- `js/index.js`: registers the top toolbar icon via `actionBarButtons` and opens the management panel

ComfyUI loads files from `js/` directly. There is no separate build step. Template bindings only rely on `(api_key, widget)` in `api_prompt`; do not reintroduce parsing of UI workflow serialization structures.

## Testing Guidance

The project mainly relies on manual integration testing. Focus on:

- Template create, edit bindings/docs, regenerate API prompt, disable, delete
- Legacy template and settings migration (`migration.py`)
- Settings persistence (`mcp_settings.json`)
- `get_template_authoring_guide()` and its settings toggle (listed vs hidden)
- `list_templates()`, `get_template()`, `run_template()`
- `run_templates()` multi-task execution and inline `@{ref}` references
- `upload_image()` local path, URL, and base64
- `get_template_result()` after timeouts
- Standalone MCP service and media proxy

See `TEST_PLAN.md` for the full scenario list.

## Contribution Notes

- Update both `README.md` and `README_EN.md` for user-facing behavior changes.
- Include screenshots for panel UI changes when possible.
- Do not commit credentials, local `mcp_enabled.json`, `mcp_settings.json`, or generated `templates/`.
