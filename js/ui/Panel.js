import { html, useState } from '../lib/preact.js';
import { t } from '../core/i18n.js';
import { Modal } from './Modal.js';
import TemplateList from './TemplateList.js';
import TemplateEditor from './TemplateEditor.js';
import SettingsPage from './SettingsPage.js';

export default function Panel({ onClose }) {
    const [page, setPage] = useState('templates');
    const [editor, setEditor] = useState(null);
    const [editorKey, setEditorKey] = useState(0);

    const openEditor = (initial) => {
        setEditor(initial);
        setEditorKey((value) => value + 1);
    };

    return html`
        <${Modal} title=${t('panelTitle')} onClose=${onClose}>
            ${editor
                ? html`<${TemplateEditor}
                      key=${editorKey}
                      initial=${editor}
                      onBack=${() => setEditor(null)}
                      onSaved=${() => setEditor(null)}
                  />`
                : html`<div class="mcp-layout">
                      <nav class="mcp-nav">
                          <button
                              class=${`mcp-nav-btn${page === 'templates' ? ' active' : ''}`}
                              onClick=${() => setPage('templates')}
                          >
                              ${t('navTemplates')}
                          </button>
                          <button
                              class=${`mcp-nav-btn${page === 'settings' ? ' active' : ''}`}
                              onClick=${() => setPage('settings')}
                          >
                              ${t('navSettings')}
                          </button>
                      </nav>
                      <main class="mcp-main">
                          ${page === 'templates'
                              ? html`<${TemplateList} onEdit=${openEditor} />`
                              : html`<${SettingsPage} />`}
                      </main>
                  </div>`}
        <//>
    `;
}
