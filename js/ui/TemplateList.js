import { html, useState, useEffect, useMemo } from '../lib/preact.js';
import { apiFetch } from '../core/http.js';
import { t } from '../core/i18n.js';
import { generateApiPrompt } from '../core/prompt.js';
import { toast } from './Modal.js';

function extractWorkflowDefaults(workflow) {
    const nodes = Array.isArray(workflow?.nodes) ? workflow.nodes : [];
    const docs = {};
    let title = '';
    let description = '';
    let readme = '';
    const usedDocTitles = new Set();

    for (const node of nodes) {
        if (!node || node.type !== 'MarkdownNote') continue;
        const values = node.widgets_values;
        const content = Array.isArray(values)
            ? String(values[0] ?? '')
            : typeof values === 'string'
              ? values
              : '';
        const noteTitle = String(node.title || '').trim();
        if (!noteTitle) continue;
        if (noteTitle === 'title') {
            title = content;
        } else if (noteTitle === 'description') {
            description = content;
        } else if (noteTitle === 'README') {
            readme = content;
            let key = 'README';
            let index = 2;
            while (usedDocTitles.has(key)) key = `README_${index++}`;
            usedDocTitles.add(key);
            docs[key] = content;
        } else {
            let key = noteTitle;
            let index = 2;
            while (usedDocTitles.has(key)) key = `${noteTitle}_${index++}`;
            usedDocTitles.add(key);
            docs[key] = content;
        }
    }

    if (!title) title = readme;
    if (!description) description = readme;
    return { title, description, docs };
}

function TemplateList({ onEdit }) {
    const [templates, setTemplates] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [search, setSearch] = useState('');
    const [busyName, setBusyName] = useState('');

    const [showNew, setShowNew] = useState(false);
    const [workflows, setWorkflows] = useState([]);
    const [workflowSearch, setWorkflowSearch] = useState('');
    const [selectedWorkflow, setSelectedWorkflow] = useState('');
    const [loadingWorkflow, setLoadingWorkflow] = useState(false);
    const [newError, setNewError] = useState('');

    const loadTemplates = async () => {
        setLoading(true);
        setError('');
        try {
            const data = await apiFetch('/templates?include_disabled=1');
            setTemplates(data.templates || []);
        } catch (err) {
            setError(t('loadTemplatesFailed', { message: err.message }));
        } finally {
            setLoading(false);
        }
    };

    const loadWorkflows = async () => {
        setNewError('');
        try {
            const data = await apiFetch('/workflows');
            if (data.error) throw new Error(data.error);
            setWorkflows(data.workflows || []);
        } catch (err) {
            setNewError(t('loadWorkflowsFailed', { message: err.message }));
        }
    };

    useEffect(() => {
        void loadTemplates();
    }, []);

    const openNew = async () => {
        setShowNew(true);
        setSelectedWorkflow('');
        setWorkflowSearch('');
        await loadWorkflows();
    };

    const filteredTemplates = useMemo(() => {
        const keyword = search.trim().toLowerCase();
        if (!keyword) return templates;
        return templates.filter((item) =>
            `${item.name} ${item.title || ''}`.toLowerCase().includes(keyword),
        );
    }, [templates, search]);

    const filteredWorkflows = useMemo(() => {
        const keyword = workflowSearch.trim().toLowerCase();
        if (!keyword) return workflows;
        return workflows.filter((item) => item.name.toLowerCase().includes(keyword));
    }, [workflows, workflowSearch]);

    const startCreate = async () => {
        if (!selectedWorkflow) return;
        setLoadingWorkflow(true);
        setNewError('');
        try {
            const workflow = await apiFetch(
                `/workflows/${encodeURIComponent(selectedWorkflow)}`,
            );
            const defaults = extractWorkflowDefaults(workflow);
            const apiPrompt = await generateApiPrompt(workflow);
            const inspected = await apiFetch('/templates/inspect', {
                method: 'POST',
                body: JSON.stringify({ api_prompt: apiPrompt }),
            });
            onEdit({
                mode: 'new',
                template: {
                    name: selectedWorkflow,
                    title: defaults.title,
                    description: defaults.description,
                    docs: defaults.docs,
                    inputs: {},
                    outputs: {},
                    api_prompt: apiPrompt,
                    workflow,
                },
                nodes: inspected.nodes || [],
            });
        } catch (err) {
            setNewError(t('inspectFailed', { message: err.message }));
        } finally {
            setLoadingWorkflow(false);
        }
    };

    const editTemplate = async (item) => {
        setBusyName(item.name);
        setError('');
        try {
            const template = await apiFetch(
                `/templates/${encodeURIComponent(item.name)}?include_disabled=1`,
            );
            let apiPrompt = template.api_prompt || null;
            let workflow = template.workflow || null;
            if (!apiPrompt) {
                workflow = await apiFetch(`/workflows/${encodeURIComponent(item.name)}`);
                apiPrompt = await generateApiPrompt(workflow);
            }
            onEdit({ mode: 'edit', template: { ...template, api_prompt: apiPrompt, workflow } });
        } catch (err) {
            setError(t('inspectFailed', { message: err.message }));
        } finally {
            setBusyName('');
        }
    };

    const refreshApiPrompt = async (item) => {
        setBusyName(item.name);
        setError('');
        try {
            const workflow = await apiFetch(`/workflows/${encodeURIComponent(item.name)}`);
            const apiPrompt = await generateApiPrompt(workflow);
            await apiFetch(`/templates/${encodeURIComponent(item.name)}`, {
                method: 'PUT',
                body: JSON.stringify({ api_prompt: apiPrompt, workflow }),
            });
            toast(t('refreshApiPromptDone'));
            await loadTemplates();
        } catch (err) {
            setError(t('refreshApiPromptFailed', { message: err.message }));
        } finally {
            setBusyName('');
        }
    };

    const toggleDisabled = async (item) => {
        setBusyName(item.name);
        setError('');
        try {
            await apiFetch(`/templates/${encodeURIComponent(item.name)}`, {
                method: 'PUT',
                body: JSON.stringify({ disabled: !item.disabled }),
            });
            await loadTemplates();
        } catch (err) {
            setError(t('error', { message: err.message }));
        } finally {
            setBusyName('');
        }
    };

    const removeTemplate = async (item) => {
        if (!confirm(t('deleteConfirm', { name: item.name }))) return;
        setBusyName(item.name);
        setError('');
        try {
            await apiFetch(`/templates/${encodeURIComponent(item.name)}`, {
                method: 'DELETE',
            });
            await loadTemplates();
        } catch (err) {
            setError(t('deleteFailed', { message: err.message }));
        } finally {
            setBusyName('');
        }
    };

    if (showNew) {
        return html`
            <div class="mcp-page">
                <div class="mcp-toolbar">
                    <button class="mcp-btn sm" onClick=${() => setShowNew(false)}>
                        ← ${t('back')}
                    </button>
                    <div class="mcp-name">${t('createFromWorkflowTitle')}</div>
                </div>
                ${newError ? html`<div class="mcp-error">${newError}</div>` : null}
                <div class="mcp-picker">
                    <input
                        class="mcp-input"
                        placeholder=${t('searchWorkflows')}
                        value=${workflowSearch}
                        onInput=${(event) => setWorkflowSearch(event.currentTarget.value)}
                    />
                    <div class="mcp-picker-list">
                        ${!filteredWorkflows.length
                            ? html`<div class="mcp-empty">${t('noWorkflowsFound')}</div>`
                            : filteredWorkflows.map(
                                  (workflow) => html`<button
                                      class=${`mcp-picker-item${selectedWorkflow === workflow.name ? ' selected' : ''}`}
                                      onClick=${() => setSelectedWorkflow(workflow.name)}
                                  >
                                      ${workflow.name}
                                  </button>`,
                              )}
                    </div>
                    <div class="mcp-row">
                        <span class="mcp-muted">
                            ${loadingWorkflow ? t('convertingWorkflow') : ''}
                        </span>
                        <span class="mcp-spacer"></span>
                        <button
                            class="mcp-btn primary"
                            disabled=${!selectedWorkflow || loadingWorkflow}
                            onClick=${startCreate}
                        >
                            ${loadingWorkflow ? t('loading') : t('loadWorkflowAndBind')}
                        </button>
                    </div>
                </div>
            </div>
        `;
    }

    return html`
        <div class="mcp-page">
            <div class="mcp-toolbar">
                <input
                    class="mcp-input"
                    placeholder=${t('searchTemplates')}
                    value=${search}
                    onInput=${(event) => setSearch(event.currentTarget.value)}
                />
                <button class="mcp-btn" onClick=${loadTemplates} disabled=${loading}>
                    ${t('refresh')}
                </button>
                <button class="mcp-btn primary" onClick=${openNew}>
                    + ${t('newFromWorkflow')}
                </button>
            </div>

            ${error ? html`<div class="mcp-error">${error}</div>` : null}

            ${loading
                ? html`<div class="mcp-empty">${t('loading')}</div>`
                : !filteredTemplates.length
                  ? html`<div class="mcp-empty">${t('noTemplates')}</div>`
                  : html`<div class="mcp-list">
                        ${filteredTemplates.map((item) => html`<div class="mcp-card" key=${item.name}>
                            <div class="mcp-card-head">
                                <div class="mcp-card-info">
                                    <div class="mcp-card-line">
                                        <span
                                            class="mcp-name"
                                            title=${item.title || item.name}
                                        >
                                            ${item.name}
                                        </span>
                                        ${item.disabled
                                            ? html`<span class="mcp-badge off">
                                                  ${t('disabled')}
                                              </span>`
                                            : null}
                                    </div>
                                    <div class="mcp-card-sub">
                                        ${item.title
                                            ? html`<span
                                                  class="mcp-card-title"
                                                  title=${item.title}
                                              >
                                                  ${item.title}
                                              </span>`
                                            : null}
                                        <span class="mcp-counts">
                                            ${t('templateCounts', {
                                                inputs: item.input_count,
                                                outputs: item.output_count,
                                            })}
                                        </span>
                                    </div>
                                </div>
                                <div class="mcp-actions">
                                    <button
                                        class="mcp-btn sm"
                                        disabled=${busyName === item.name}
                                        onClick=${() => editTemplate(item)}
                                    >
                                        ${t('edit')}
                                    </button>
                                    <button
                                        class="mcp-btn sm"
                                        disabled=${busyName === item.name}
                                        onClick=${() => refreshApiPrompt(item)}
                                    >
                                        ${t('refreshApiPrompt')}
                                    </button>
                                    <button
                                        class="mcp-btn sm"
                                        disabled=${busyName === item.name}
                                        onClick=${() => toggleDisabled(item)}
                                    >
                                        ${item.disabled ? t('enable') : t('disable')}
                                    </button>
                                    <button
                                        class="mcp-btn sm danger"
                                        disabled=${busyName === item.name}
                                        onClick=${() => removeTemplate(item)}
                                    >
                                        ${t('delete')}
                                    </button>
                                </div>
                            </div>
                        </div>`)}
                    </div>`}
        </div>
    `;
}

export default TemplateList;
