import { app } from '../../../scripts/app.js';
import { html, render } from './lib/preact.js';
import { t } from './core/i18n.js';
import Panel from './ui/Panel.js';

const STYLE_URL = new URL('./style.css', import.meta.url).href;
let stylePromise = null;
let host = null;

function loadStyle() {
    if (!stylePromise) {
        stylePromise = fetch(STYLE_URL)
            .then((res) => {
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                return res.text();
            })
            .then((css) => {
                if (document.getElementById('mcp-panel-style')) return;
                const el = document.createElement('style');
                el.id = 'mcp-panel-style';
                el.textContent = css;
                document.head.appendChild(el);
            })
            .catch((err) => {
                console.warn('[MCP] Failed to load panel styles:', err);
            });
    }
    return stylePromise;
}

function closePanel() {
    if (!host) return;
    render(null, host);
    host.remove();
    host = null;
}

async function openPanel() {
    if (host) return;
    await loadStyle();
    host = document.createElement('div');
    host.id = 'mcp-panel-host';
    document.body.appendChild(host);
    render(html`<${Panel} onClose=${closePanel} />`, host);
}

app.registerExtension({
    name: 'ComfyUI.MCPServer',
    get actionBarButtons() {
        return [
            {
                icon: 'mcp-toolbar-icon',
                tooltip: t('toolbarTooltip'),
                onClick: () => {
                    void openPanel();
                },
            },
        ];
    },
    async setup() {
        void loadStyle();
    },
});
