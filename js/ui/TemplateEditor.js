import { html, useState, useEffect, useMemo } from '../lib/preact.js';
import { apiFetch } from '../core/http.js';
import { t } from '../core/i18n.js';
import { generateApiPrompt } from '../core/prompt.js';
import { toast } from './Modal.js';

function inferBasicType(type, value) {
    const t = String(type || '').toUpperCase();
    if (t === 'INT' || t === 'FLOAT' || t === 'NUMBER') return 'number';
    if (t === 'BOOLEAN') return 'boolean';
    if (t === 'OBJECT' || t === 'DICT' || t === 'MAP') return 'object';
    if (t === 'ARRAY' || t === 'LIST') return 'array';
    if (t === 'STRING' || t === 'TEXT' || t === 'COMBO') return 'string';
    if (Array.isArray(value)) return 'array';
    if (value && typeof value === 'object') return 'object';
    if (typeof value === 'number') return 'number';
    if (typeof value === 'boolean') return 'boolean';
    return 'string';
}

function outputTypeFromComfy(comfyType) {
    if (comfyType === 'IMAGE' || comfyType === 'LATENT') return 'image';
    if (comfyType === 'AUDIO') return 'audio';
    if (comfyType === 'STRING' || comfyType === 'TEXT') return 'text';
    return 'text';
}

function uniqueLabel(base, existing, fallback = 'node') {
    let name = String(base || '').trim() || fallback;
    if (!existing.has(name)) return name;
    let index = 2;
    while (existing.has(`${name}_${index}`)) index += 1;
    return `${name}_${index}`;
}

function inputsToState(inputs) {
    const entries = Object.entries(inputs || {});
    return entries.map(([label, meta], index) => ({
        id: `in-${index}`,
        label,
        api_key: String(meta.api_key ?? ''),
        widget: String(meta.widget ?? ''),
        type: inferBasicType(meta.widget_type || meta.type, meta.default),
        widget_type: meta.widget_type || meta.type || undefined,
        default: meta.default,
        options: meta.options,
        min: meta.min,
        max: meta.max,
        step: meta.step,
        invalid: false,
    }));
}

function outputsToState(outputs) {
    const entries = Object.entries(outputs || {});
    return entries.map(([label, meta], index) => ({
        id: `out-${index}`,
        label,
        api_key: String(meta.api_key ?? ''),
        type: String(meta.type || 'unknown'),
        comfy_type: String(meta.comfy_type || 'unknown'),
        invalid: false,
    }));
}

function docsToState(docs) {
    const entries = Object.entries(docs || {});
    return entries.map(([title, content], index) => ({
        id: `doc-${index}`,
        title,
        content: String(content ?? ''),
    }));
}

function displayValue(value) {
    if (value === undefined) return '';
    if (typeof value === 'object') {
        try {
            return JSON.stringify(value);
        } catch {
            return String(value);
        }
    }
    return String(value);
}

function coerceDefault(value, type) {
    if (value === undefined || value === null || value === '') {
        return undefined;
    }
    if (type === 'number') {
        const num = Number(value);
        return Number.isFinite(num) ? num : value;
    }
    if (type === 'boolean') {
        if (typeof value === 'boolean') return value;
        const lowered = String(value).trim().toLowerCase();
        if (['true', '1', 'yes', 'on'].includes(lowered)) return true;
        if (['false', '0', 'no', 'off'].includes(lowered)) return false;
        return Boolean(value);
    }
    if (type === 'object' || type === 'array') {
        if (typeof value === 'string') {
            try {
                const parsed = JSON.parse(value);
                if (type === 'object' && parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                    return parsed;
                }
                if (type === 'array' && Array.isArray(parsed)) return parsed;
            } catch {
                /* leave original string for backend validation */
            }
        }
        return value;
    }
    return String(value);
}

export default function TemplateEditor({ initial, onBack, onSaved }) {
    const mode = initial.mode;
    const source = initial.template || {};
    const [name] = useState(source.name || '');
    const [title, setTitle] = useState(source.title || '');
    const [description, setDescription] = useState(source.description || '');
    const [docs, setDocs] = useState(() => docsToState(source.docs));
    const [activeDocId, setActiveDocId] = useState(() => docs[0]?.id || null);
    const [inputs, setInputs] = useState(() => inputsToState(source.inputs));
    const [outputs, setOutputs] = useState(() => outputsToState(source.outputs));
    const [apiPrompt, setApiPrompt] = useState(source.api_prompt || null);
    const [workflow, setWorkflow] = useState(source.workflow || null);
    const [nodes, setNodes] = useState(initial.nodes || []);
    const [expanded, setExpanded] = useState(() => new Set());
    const [nodeSearch, setNodeSearch] = useState('');
    const [tab, setTab] = useState('basic');
    const [busy, setBusy] = useState(false);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const [status, setStatus] = useState('');

    useEffect(() => {
        if (initial.nodes && initial.nodes.length) return;
        if (!apiPrompt) return;
        let cancelled = false;
        (async () => {
            setBusy(true);
            setError('');
            try {
                const data = await apiFetch('/templates/inspect', {
                    method: 'POST',
                    body: JSON.stringify({ api_prompt: apiPrompt }),
                });
                if (!cancelled) setNodes(data.nodes || []);
            } catch (err) {
                if (!cancelled) setError(t('inspectFailed', { message: err.message }));
            } finally {
                if (!cancelled) setBusy(false);
            }
        })();
        return () => {
            cancelled = true;
        };
    }, []);

    const nodeByKey = useMemo(() => {
        const map = new Map();
        for (const node of nodes) map.set(node.api_key, node);
        return map;
    }, [nodes]);

    const selectedInputKeys = useMemo(
        () => new Set(inputs.map((item) => `${item.api_key}::${item.widget}`)),
        [inputs],
    );
    const selectedOutputKeys = useMemo(
        () => new Set(outputs.map((item) => item.api_key)),
        [outputs],
    );

    const filteredNodes = useMemo(() => {
        const keyword = nodeSearch.trim().toLowerCase();
        if (!keyword) return nodes;
        return nodes.filter((node) => {
            const haystack = [node.title, node.class_type, node.api_key]
                .join(' ')
                .toLowerCase();
            if (haystack.includes(keyword)) return true;
            return node.widgets.some((w) => w.name.toLowerCase().includes(keyword));
        });
    }, [nodes, nodeSearch]);

    const reconcileBindings = (nextNodes, prompt) => {
        const byKey = new Map(nextNodes.map((node) => [node.api_key, node]));
        setInputs((prev) =>
            prev.map((binding) => {
                const node = byKey.get(binding.api_key);
                const widget = node?.widgets?.find((w) => w.name === binding.widget);
                if (!node || !widget) return { ...binding, invalid: true };
                return {
                    ...binding,
                    invalid: false,
                    type: widget.type || inferBasicType(binding.widget_type || binding.type, widget.default ?? binding.default),
                    widget_type: widget.widget_type || binding.widget_type,
                    default: widget.default !== undefined ? widget.default : binding.default,
                    options: widget.options,
                    min: widget.min,
                    max: widget.max,
                    step: widget.step,
                };
            }),
        );
        setOutputs((prev) =>
            prev.map((binding) => {
                const node = byKey.get(binding.api_key);
                if (!node) return { ...binding, invalid: true };
                const first = node.outputs?.[0];
                return {
                    ...binding,
                    invalid: false,
                    type: first ? outputTypeFromComfy(first.type) : binding.type,
                    comfy_type: first?.type || binding.comfy_type,
                };
            }),
        );
        setApiPrompt(prompt);
    };

    const reloadFromWorkflow = async () => {
        if (!name) return;
        setBusy(true);
        setError('');
        setStatus(t('refreshingFromWorkflow'));
        try {
            const workflowContent = await apiFetch(`/workflows/${encodeURIComponent(name)}`);
            const prompt = await generateApiPrompt(workflowContent);
            const data = await apiFetch('/templates/inspect', {
                method: 'POST',
                body: JSON.stringify({ api_prompt: prompt }),
            });
            const nextNodes = data.nodes || [];
            setWorkflow(workflowContent);
            setNodes(nextNodes);
            reconcileBindings(nextNodes, prompt);
            setStatus(t('reloadDone'));
            toast(t('reloadDone'));
        } catch (err) {
            setError(t('reloadFailed', { message: err.message }));
            setStatus('');
        } finally {
            setBusy(false);
        }
    };

    const toggleExpanded = (apiKey) => {
        setExpanded((prev) => {
            const next = new Set(prev);
            if (next.has(apiKey)) next.delete(apiKey);
            else next.add(apiKey);
            return next;
        });
    };

    const toggleInput = (node, widget) => {
        const key = `${node.api_key}::${widget.name}`;
        if (selectedInputKeys.has(key)) {
            setInputs((prev) =>
                prev.filter(
                    (item) => !(item.api_key === node.api_key && item.widget === widget.name),
                ),
            );
            return;
        }
        setInputs((prev) => {
            const existing = new Set(prev.map((item) => item.label));
            const label = uniqueLabel(widget.name, existing, 'input');
            return [
                ...prev,
                {
                    id: `in-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                    label,
                    api_key: node.api_key,
                    widget: widget.name,
                    type: widget.type || inferBasicType(widget.widget_type, widget.default),
                    widget_type: widget.widget_type,
                    default: widget.default,
                    options: widget.options,
                    min: widget.min,
                    max: widget.max,
                    step: widget.step,
                    invalid: false,
                },
            ];
        });
    };

    const toggleOutput = (node) => {
        if (selectedOutputKeys.has(node.api_key)) {
            setOutputs((prev) => prev.filter((item) => item.api_key !== node.api_key));
            return;
        }
        setOutputs((prev) => {
            const existing = new Set(prev.map((item) => item.label));
            const first = node.outputs?.[0];
            const label = uniqueLabel(node.title || node.class_type, existing, 'output');
            return [
                ...prev,
                {
                    id: `out-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                    label,
                    api_key: node.api_key,
                    type: first ? outputTypeFromComfy(first.type) : 'unknown',
                    comfy_type: first?.type || 'unknown',
                    invalid: false,
                },
            ];
        });
    };

    const updateInput = (id, patch) => {
        setInputs((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
    };

    const updateOutput = (id, patch) => {
        setOutputs((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
    };

    const addDoc = () => {
        const existing = new Set(docs.map((item) => item.title));
        const title = uniqueLabel(t('newDocTitle'), existing, 'doc');
        const item = {
            id: `doc-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            title,
            content: '',
        };
        setDocs([...docs, item]);
        setActiveDocId(item.id);
    };

    const updateDoc = (id, patch) => {
        setDocs((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
    };

    const deleteDoc = (item) => {
        if (!confirm(t('deleteDocConfirm', { title: item.title }))) return;
        const next = docs.filter((one) => one.id !== item.id);
        setDocs(next);
        if (activeDocId === item.id) {
            setActiveDocId(next[0]?.id || null);
        }
    };

    const save = async () => {
        setError('');
        setStatus('');
        if (!name.trim()) {
            setError(t('validationName'));
            return;
        }
        if (!apiPrompt) {
            setError(t('validationNoApiPrompt'));
            return;
        }
        const inputLabels = new Set();
        for (const item of inputs) {
            const label = String(item.label || '').trim();
            if (!label) {
                setError(t('validationInputs'));
                return;
            }
            if (inputLabels.has(label)) {
                setError(t('duplicateName', { name: label }));
                return;
            }
            inputLabels.add(label);
        }
        const outputLabels = new Set();
        for (const item of outputs) {
            const label = String(item.label || '').trim();
            if (!label) {
                setError(t('validationOutputs'));
                return;
            }
            if (outputLabels.has(label)) {
                setError(t('duplicateName', { name: label }));
                return;
            }
            outputLabels.add(label);
        }

        const inputPayload = {};
        for (const item of inputs) {
            const label = String(item.label).trim();
            const meta = {
                api_key: item.api_key,
                widget: item.widget,
                type: item.type,
            };
            if (item.widget_type) meta.widget_type = item.widget_type;
            const coerced = coerceDefault(item.default, item.type);
            if (coerced !== undefined) meta.default = coerced;
            if (item.widget === 'seed') meta.auto_random = true;
            for (const field of ['options', 'min', 'max', 'step']) {
                if (item[field] !== undefined) meta[field] = item[field];
            }
            inputPayload[label] = meta;
        }

        const outputPayload = {};
        for (const item of outputs) {
            const label = String(item.label).trim();
            outputPayload[label] = {
                api_key: item.api_key,
                type: item.type,
                comfy_type: item.comfy_type,
                title: label,
            };
        }

        const docPayload = {};
        for (const item of docs) {
            const docTitle = String(item.title || '').trim();
            if (!docTitle) continue;
            docPayload[docTitle] = String(item.content ?? '');
        }

        const payload = {
            name,
            title,
            description,
            docs: docPayload,
            api_prompt: apiPrompt,
            workflow,
            inputs: inputPayload,
            outputs: outputPayload,
        };

        setSaving(true);
        try {
            let saved;
            if (mode === 'new') {
                saved = await apiFetch('/templates', {
                    method: 'POST',
                    body: JSON.stringify(payload),
                });
            } else {
                saved = await apiFetch(`/templates/${encodeURIComponent(name)}`, {
                    method: 'PUT',
                    body: JSON.stringify(payload),
                });
            }
            setStatus(t('templateSaved'));
            toast(t('templateSaved'));
            onSaved?.(saved);
        } catch (err) {
            setError(t('saveFailed', { message: err.message }));
        } finally {
            setSaving(false);
        }
    };

    const activeDoc = docs.find((item) => item.id === activeDocId) || null;

    const renderDefaultField = (item, setter) => {
        if (item.type === 'boolean') {
            return html`<select
                class="mcp-select"
                value=${String(Boolean(coerceDefault(item.default, 'boolean')))}
                onChange=${(event) => setter(event.currentTarget.value === 'true')}
            >
                <option value="true">true</option>
                <option value="false">false</option>
            </select>`;
        }
        if (Array.isArray(item.options) && item.options.length) {
            return html`<select
                class="mcp-select"
                value=${displayValue(item.default)}
                onChange=${(event) => setter(event.currentTarget.value)}
            >
                ${item.options.map(
                    (option) => html`<option value=${option}>${displayValue(option)}</option>`,
                )}
            </select>`;
        }
        if (item.type === 'object' || item.type === 'array') {
            return html`<textarea
                class="mcp-textarea"
                style="min-height:56px;"
                placeholder=${item.type === 'array' ? '[...]' : '{...}'}
                value=${displayValue(item.default)}
                onInput=${(event) => setter(event.currentTarget.value)}
            ></textarea>`;
        }
        return html`<input
            class="mcp-input"
            type=${item.type === 'number' ? 'number' : 'text'}
            step=${item.type === 'number' ? item.step ?? 'any' : undefined}
            value=${displayValue(item.default)}
            onInput=${(event) => setter(event.currentTarget.value)}
        />`;
    };

    return html`
        <div class="mcp-editor">
            <div class="mcp-editor-head">
                <button class="mcp-btn sm" onClick=${onBack}>← ${t('back')}</button>
                <div class="mcp-editor-title">
                    ${t(mode === 'new' ? 'editorTitleNew' : 'editorTitleEdit', { name })}
                </div>
                <span class="mcp-spacer"></span>
                <button class="mcp-btn sm" disabled=${busy} onClick=${reloadFromWorkflow}>
                    ${busy ? t('refreshingFromWorkflow') : t('refreshFromWorkflow')}
                </button>
                <button class="mcp-btn primary sm" disabled=${saving || busy} onClick=${save}>
                    ${saving ? t('saving') : t('saveTemplate')}
                </button>
            </div>

            <div class="mcp-tabs">
                ${['basic', 'inputs', 'outputs', 'docs'].map((key) => {
                    const labelKey = {
                        basic: 'tabBasic',
                        inputs: 'tabInputs',
                        outputs: 'tabOutputs',
                        docs: 'tabDocs',
                    }[key];
                    return html`<button
                        class=${`mcp-tab${tab === key ? ' active' : ''}`}
                        onClick=${() => setTab(key)}
                    >
                        ${t(labelKey)}
                    </button>`;
                })}
            </div>

            <div class="mcp-editor-body">
                ${error ? html`<div class="mcp-error" style="margin-bottom:10px;">${error}</div>` : null}
                ${status ? html`<div class="mcp-ok" style="margin-bottom:10px;">${status}</div>` : null}

                ${tab === 'basic'
                    ? html`<div class="mcp-form">
                          <div class="mcp-field">
                              <label>${t('templateName')}</label>
                              <input class="mcp-input" value=${name} disabled />
                              <div class="mcp-hint">${t('basicHint')}</div>
                          </div>
                          <div class="mcp-field">
                              <label>${t('titleField')}</label>
                              <input
                                  class="mcp-input"
                                  value=${title}
                                  onInput=${(event) => setTitle(event.currentTarget.value)}
                              />
                          </div>
                          <div class="mcp-field">
                              <label>${t('descriptionField')}</label>
                              <textarea
                                  class="mcp-textarea"
                                  value=${description}
                                  onInput=${(event) => setDescription(event.currentTarget.value)}
                              ></textarea>
                          </div>
                      </div>`
                    : null}

                ${tab === 'inputs'
                    ? html`<div class="mcp-split">
                          <div class="mcp-pane">
                              <div class="mcp-pane-head">
                                  <div class="mcp-pane-title">${t('nodesCatalog')}</div>
                                  <input
                                      class="mcp-input"
                                      placeholder=${t('searchNodes')}
                                      value=${nodeSearch}
                                      onInput=${(event) => setNodeSearch(event.currentTarget.value)}
                                  />
                              </div>
                              <div class="mcp-pane-body">
                                  ${busy && !nodes.length
                                      ? html`<div class="mcp-empty">${t('loading')}</div>`
                                      : null}
                                  ${!busy && !filteredNodes.length
                                      ? html`<div class="mcp-empty">${t('noNodes')}</div>`
                                      : null}
                                  ${filteredNodes.map((node) => {
                                      const isOpen =
                                          expanded.has(node.api_key) || Boolean(nodeSearch.trim());
                                      return html`<div class="mcp-node" key=${node.api_key}>
                                          <button
                                              class="mcp-node-head"
                                              onClick=${() => toggleExpanded(node.api_key)}
                                          >
                                              <span class="mcp-node-caret">${isOpen ? '▾' : '▸'}</span>
                                              <span class="mcp-node-title">${node.title}</span>
                                              <span class="mcp-node-meta">
                                                  ${node.is_subgraph
                                                      ? html`<span class="mcp-badge">${t('subgraphNode')}</span>`
                                                      : null}
                                                  <span class="mcp-badge key">${node.class_type}</span>
                                                  <span class="mcp-badge key">#${node.api_key}</span>
                                              </span>
                                          </button>
                                          ${isOpen
                                              ? html`<div class="mcp-widgets">
                                                    ${node.widgets.length
                                                        ? node.widgets.map((widget) => {
                                                              const checked = selectedInputKeys.has(
                                                                  `${node.api_key}::${widget.name}`,
                                                              );
                                                              return html`<label
                                                                  class="mcp-widget"
                                                                  key=${`${node.api_key}:${widget.name}`}
                                                              >
                                                                  <input
                                                                      type="checkbox"
                                                                      checked=${checked}
                                                                      onChange=${() =>
                                                                          toggleInput(node, widget)}
                                                                  />
                                                                  <span class="mcp-widget-name">
                                                                      ${widget.name}
                                                                  </span>
                                                                  <span class=${`mcp-badge type ${widget.type || 'string'}`}>
                                                                      ${widget.type || 'string'}
                                                                  </span>
                                                                  <span class="mcp-widget-value">
                                                                      ${displayValue(widget.default)}
                                                                  </span>
                                                              </label>`;
                                                          })
                                                        : html`<div class="mcp-muted">
                                                              ${t('none')}
                                                          </div>`}
                                                </div>`
                                              : null}
                                      </div>`;
                                  })}
                              </div>
                          </div>

                          <div class="mcp-pane">
                              <div class="mcp-pane-head">
                                  <div class="mcp-pane-title">
                                      ${t('selectedInputs', { count: inputs.length })}
                                  </div>
                              </div>
                              <div class="mcp-pane-body">
                                  ${!inputs.length
                                      ? html`<div class="mcp-empty">${t('noInputsSelected')}</div>`
                                      : null}
                                  ${inputs.map((item) => html`<div
                                      class=${`mcp-binding compact${item.invalid ? ' invalid' : ''}`}
                                      key=${item.id}
                                  >
                                      <div class="mcp-binding-row">
                                          <input
                                              class="mcp-input mcp-binding-label"
                                              placeholder=${t('displayName')}
                                              value=${item.label}
                                              onInput=${(event) =>
                                                  updateInput(item.id, {
                                                      label: event.currentTarget.value,
                                                  })}
                                          />
                                          <span
                                              class=${`mcp-badge type ${item.type}`}
                                              title=${item.widget_type || item.type}
                                          >
                                              ${item.type}
                                          </span>
                                          ${item.invalid
                                              ? html`<span class="mcp-badge off">
                                                    ${t('invalidBinding')}
                                                </span>`
                                              : null}
                                          <button
                                              class="mcp-btn sm danger"
                                              onClick=${() =>
                                                  setInputs((prev) =>
                                                      prev.filter((one) => one.id !== item.id),
                                                  )}
                                          >
                                              ${t('remove')}
                                          </button>
                                      </div>
                                      <div class="mcp-binding-sub">
                                          <span
                                              class="mcp-binding-key"
                                              title=${`#${item.api_key} · ${item.widget}`}
                                          >
                                              #${item.api_key} · ${item.widget}
                                          </span>
                                          <div class="mcp-binding-default">
                                              <span class="mcp-hint">${t('defaultValue')}</span>
                                              ${renderDefaultField(item, (value) =>
                                                  updateInput(item.id, { default: value }),
                                              )}
                                          </div>
                                      </div>
                                  </div>`)}
                              </div>
                          </div>
                      </div>`
                    : null}

                ${tab === 'outputs'
                    ? html`<div class="mcp-split">
                          <div class="mcp-pane">
                              <div class="mcp-pane-head">
                                  <div class="mcp-pane-title">${t('nodesCatalog')}</div>
                                  <input
                                      class="mcp-input"
                                      placeholder=${t('searchNodes')}
                                      value=${nodeSearch}
                                      onInput=${(event) => setNodeSearch(event.currentTarget.value)}
                                  />
                              </div>
                              <div class="mcp-pane-body">
                                  ${!filteredNodes.length
                                      ? html`<div class="mcp-empty">${t('noNodes')}</div>`
                                      : null}
                                  ${filteredNodes.map((node) => {
                                      const checked = selectedOutputKeys.has(node.api_key);
                                      const slots = (node.outputs || [])
                                          .map(
                                              (slot) =>
                                                  `${slot.name || slot.index}:${slot.type}`,
                                          )
                                          .join(', ');
                                      return html`<div class="mcp-node" key=${node.api_key}>
                                          <label class="mcp-node-head" style="cursor:pointer;">
                                              <input
                                                  type="checkbox"
                                                  checked=${checked}
                                                  onChange=${() => toggleOutput(node)}
                                              />
                                              <span class="mcp-node-title">${node.title}</span>
                                              <span class="mcp-node-meta">
                                                  <span class="mcp-badge key">
                                                      #${node.api_key}
                                                  </span>
                                              </span>
                                          </label>
                                          <div class="mcp-muted" style="padding:0 9px 7px 30px;">
                                              ${slots
                                                  ? t('nodeOutputs', { slots })
                                                  : t('noOutputSlots')}
                                          </div>
                                      </div>`;
                                  })}
                              </div>
                          </div>

                          <div class="mcp-pane">
                              <div class="mcp-pane-head">
                                  <div class="mcp-pane-title">
                                      ${t('selectedOutputs', { count: outputs.length })}
                                  </div>
                              </div>
                              <div class="mcp-pane-body">
                                  ${!outputs.length
                                      ? html`<div class="mcp-empty">${t('noOutputsSelected')}</div>`
                                      : null}
                                  ${outputs.map((item) => {
                                      const node = nodeByKey.get(item.api_key);
                                      const slots = (node?.outputs || [])
                                          .map((slot) => `${slot.name || slot.index}:${slot.type}`)
                                          .join(', ');
                                      return html`<div
                                          class=${`mcp-binding compact${item.invalid ? ' invalid' : ''}`}
                                          key=${item.id}
                                          title=${slots
                                              ? t('nodeOutputs', { slots })
                                              : t('noOutputSlots')}
                                      >
                                          <div class="mcp-binding-row">
                                              <input
                                                  class="mcp-input mcp-binding-label"
                                                  placeholder=${t('displayName')}
                                                  value=${item.label}
                                                  onInput=${(event) =>
                                                      updateOutput(item.id, {
                                                          label: event.currentTarget.value,
                                                      })}
                                              />
                                              <span class=${`mcp-badge type ${item.type}`}>
                                                  ${item.type}
                                              </span>
                                              ${item.invalid
                                                  ? html`<span class="mcp-badge off">
                                                        ${t('invalidBinding')}
                                                    </span>`
                                                  : null}
                                              <span class="mcp-badge key" title=${`#${item.api_key}`}>
                                                  #${item.api_key}
                                              </span>
                                              <button
                                                  class="mcp-btn sm danger"
                                                  onClick=${() =>
                                                      setOutputs((prev) =>
                                                          prev.filter((one) => one.id !== item.id),
                                                      )}
                                              >
                                                  ${t('remove')}
                                              </button>
                                          </div>
                                      </div>`;
                                  })}
                              </div>
                          </div>
                      </div>`
                    : null}

                ${tab === 'docs'
                    ? html`<div class="mcp-docs">
                          <div class="mcp-doc-list">
                              <div class="mcp-pane-title" style="padding:4px 6px;">
                                  ${t('docsList')}
                              </div>
                              ${!docs.length
                                  ? html`<div class="mcp-empty">${t('noDocs')}</div>`
                                  : docs.map(
                                        (item) => html`<div
                                            class=${`mcp-doc-item${activeDocId === item.id ? ' active' : ''}`}
                                            key=${item.id}
                                        >
                                            <button
                                                onClick=${() => setActiveDocId(item.id)}
                                                title=${item.title}
                                            >
                                                ${item.title || t('newDocTitle')}
                                            </button>
                                            <button
                                                class="mcp-close"
                                                title=${t('delete')}
                                                onClick=${() => deleteDoc(item)}
                                            >
                                                ✕
                                            </button>
                                        </div>`,
                                    )}
                              <button
                                  class="mcp-btn sm"
                                  style="margin-top:6px;"
                                  onClick=${addDoc}
                              >
                                  + ${t('addDoc')}
                              </button>
                          </div>
                          <div class="mcp-doc-editor">
                              ${activeDoc
                                  ? html`
                                        <div class="mcp-field">
                                            <label>${t('docTitlePlaceholder')}</label>
                                            <input
                                                class="mcp-input"
                                                value=${activeDoc.title}
                                                onInput=${(event) =>
                                                    updateDoc(activeDoc.id, {
                                                        title: event.currentTarget.value,
                                                    })}
                                            />
                                        </div>
                                        <textarea
                                            class="mcp-textarea"
                                            placeholder=${t('docContentPlaceholder')}
                                            value=${activeDoc.content}
                                            onInput=${(event) =>
                                                updateDoc(activeDoc.id, {
                                                    content: event.currentTarget.value,
                                                })}
                                        ></textarea>
                                    `
                                  : html`<div class="mcp-empty">${t('noDocs')}</div>`}
                          </div>
                      </div>`
                    : null}
            </div>
        </div>
    `;
}
