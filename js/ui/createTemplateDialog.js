import { apiFetch } from '../core/http.js';
import { t } from '../core/i18n.js';
import { generateApiPrompt } from '../core/prompt.js';
import { createModalShell } from './modal.js';
import { escapeHtml, mutedText, S } from './styles.js';

function renderWorkflowPreview(info) {
    let html = '';
    if (info.description) {
        html += `<div style="${S.previewCard}">`;
        html += `<div style="${S.key};margin-bottom:6px;">${t('description')}</div>`;
        html += `<div style="${S.descriptionBox}">${escapeHtml(info.description)}</div>`;
        html += '</div>';
    }

    const inputKeys = Object.keys(info.inputs || {});
    html += `<div style="${S.previewGrid}">`;
    html += `<div style="${S.previewCard}"><div style="${S.key}">${t('autoDetectedInputs', {
        count: inputKeys.length,
    })}</div><div style="${S.mutedText};margin-top:6px;">${escapeHtml(inputKeys.join(', ') || t('none'))}</div></div>`;

    const outputEntries = Object.entries(info.outputs || {});
    let outputHtml = '';
    if (outputEntries.length) {
        for (const [outputName, definition] of outputEntries) {
            outputHtml += `<div style="margin-top:5px;">${escapeHtml(outputName)} ${mutedText(definition.comfy_type || definition.type)}</div>`;
        }
    } else {
        outputHtml = mutedText(t('none'));
    }
    html += `<div style="${S.previewCard}"><div style="${S.key}">${t('autoDetectedOutputs')} (${outputEntries.length})</div><div style="${S.mutedText};margin-top:6px;">${outputHtml}</div></div>`;
    html += '</div>';

    return html;
}

async function fetchWorkflow(name, signal) {
    const workflow = await apiFetch(`/workflows/${encodeURIComponent(name)}`, { signal });
    if (!Array.isArray(workflow?.nodes) || !workflow.nodes.length) {
        throw new Error(t('invalidWorkflow'));
    }
    return workflow;
}

async function createTemplate(name) {
    const workflow = await fetchWorkflow(name);
    const apiPrompt = await generateApiPrompt(workflow);
    return apiFetch('/templates', {
        method: 'POST',
        body: JSON.stringify({ name, workflow, api_prompt: apiPrompt, create_only: true }),
    });
}

export async function showCreateTemplateDialog(onDone, anchor = null) {
    let creating = false;
    const { modal, open, close } = createModalShell({
        width: 'min(680px,100%)',
        anchor,
        canClose: () => !creating,
    });

    modal.innerHTML = `
        <div style="${S.modalHeader}">
            <h3 style="${S.modalTitle}">${t('createTemplateFromWorkflow')}</h3>
        </div>
        <fieldset id="mcp-wf-controls" style="border:0;margin:0;padding:0;min-width:0;">
            <div style="display:flex;gap:8px;align-items:center;">
                <input id="mcp-wf-search" type="search" aria-label="${t('searchWorkflows')}" placeholder="${t('searchWorkflows')}" style="${S.input}min-width:0;" autocomplete="off" />
                <button type="button" id="mcp-wf-refresh" style="${S.btn}white-space:nowrap;">${t('refresh')}</button>
            </div>
            <div style="${S.toolbar}margin:9px 0;">
                <label style="${S.workflowRow}padding:0;">
                    <input type="checkbox" id="mcp-wf-all" style="${S.workflowCheck}" />
                    ${t('selectMatching')}
                </label>
                <div style="${S.toolbarGroup}">
                    <span id="mcp-wf-count" style="${S.status}" aria-live="polite"></span>
                    <button type="button" id="mcp-wf-clear" style="${S.smallBtn}">${t('clearSelection')}</button>
                </div>
            </div>
            <div id="mcp-wf-list" style="${S.workflowList}"></div>
        </fieldset>
        <div id="mcp-preview" role="status" style="${S.preview}max-height:24vh;overflow-y:auto;overflow-wrap:anywhere;" hidden></div>
        <div style="${S.footer}">
            <button type="button" id="mcp-save" style="${S.btn}${S.primaryBtn}" disabled>${t('createTemplate')}</button>
            <button type="button" id="mcp-cancel" style="${S.btn}">${t('cancel')}</button>
        </div>
    `;

    const controls = modal.querySelector('#mcp-wf-controls');
    const searchInput = modal.querySelector('#mcp-wf-search');
    const refreshBtn = modal.querySelector('#mcp-wf-refresh');
    const selectAll = modal.querySelector('#mcp-wf-all');
    const clearBtn = modal.querySelector('#mcp-wf-clear');
    const countLabel = modal.querySelector('#mcp-wf-count');
    const list = modal.querySelector('#mcp-wf-list');
    const preview = modal.querySelector('#mcp-preview');
    const saveBtn = modal.querySelector('#mcp-save');
    const cancelBtn = modal.querySelector('#mcp-cancel');

    const selected = new Set();
    let existing = new Set();
    let names = [];
    let visibleChoices = [];
    let previewRequest;

    function updateControls() {
        const count = selected.size;
        const checked = visibleChoices.filter((box) => box.checked).length;
        selectAll.disabled = !visibleChoices.length;
        selectAll.checked = checked > 0 && checked === visibleChoices.length;
        selectAll.indeterminate = checked > 0 && !selectAll.checked;
        countLabel.textContent = t('selectedWorkflows', { count });
        clearBtn.disabled = !count;
        saveBtn.disabled = controls.disabled || !count || !!previewRequest;
        saveBtn.textContent = count > 1 ? t('createTemplates', { count }) : t('createTemplate');
    }

    function renderList() {
        const query = searchInput.value.trim().toLowerCase();
        const rows = document.createDocumentFragment();
        visibleChoices = [];
        for (const name of names) {
            if (!name.toLowerCase().includes(query)) continue;
            const row = document.createElement('label');
            row.style.cssText = S.workflowRow;
            const box = document.createElement('input');
            box.type = 'checkbox';
            box.style.cssText = S.workflowCheck;
            box.value = name;
            box.checked = selected.has(name);
            box.disabled = existing.has(name);
            row.append(box, name);
            if (box.disabled) {
                row.style.cssText += `${S.rowDisabled}cursor:default;`;
                const badge = document.createElement('span');
                badge.style.cssText = `${S.badge}margin-left:auto;`;
                badge.textContent = t('existingTemplate');
                row.append(badge);
            } else {
                visibleChoices.push(box);
            }
            rows.append(row);
        }
        list.replaceChildren(rows);
        if (!list.childElementCount) {
            list.innerHTML = `<div style="${S.empty}">${t(names.length ? 'noMatchingWorkflows' : 'noWorkflowsFound')}</div>`;
        }
        updateControls();
    }

    async function selectionChanged() {
        previewRequest?.abort();
        previewRequest = null;
        preview.hidden = !selected.size;
        preview.textContent = [...selected].join(', ');
        if (selected.size !== 1) {
            updateControls();
            return;
        }

        const [name] = selected;
        previewRequest = new AbortController();
        const { signal } = previewRequest;
        updateControls();
        preview.textContent = `${name} · ${t('analyzingWorkflow')}`;
        try {
            const workflow = await fetchWorkflow(name, signal);
            const info = await apiFetch('/templates/extract', {
                method: 'POST',
                body: JSON.stringify({ workflow }),
                signal,
            });
            if (signal.aborted) return;
            preview.innerHTML = `${escapeHtml(name)}${renderWorkflowPreview(info)}`;
        } catch (error) {
            if (signal.aborted) return;
            preview.textContent = `${name}: ${t('error', { message: error.message })}`;
        } finally {
            if (!signal.aborted) {
                previewRequest = null;
                updateControls();
            }
        }
    }

    async function loadWorkflows() {
        previewRequest?.abort();
        previewRequest = null;
        preview.hidden = true;
        controls.disabled = true;
        saveBtn.disabled = true;
        list.innerHTML = `<div style="${S.empty}">${t('loading')}</div>`;
        try {
            const [workflowData, templateData] = await Promise.all([
                apiFetch('/workflows'),
                apiFetch('/templates?include_disabled=1'),
            ]);
            if (workflowData.error) throw new Error(workflowData.error);
            const available = new Set(workflowData.workflows.map((workflow) => workflow.name).filter(Boolean));
            names = [...available];
            existing = new Set(templateData.templates.map((template) => template.name));
            for (const name of selected) {
                if (!available.has(name) || existing.has(name)) selected.delete(name);
            }
            controls.disabled = false;
            searchInput.disabled = !names.length;
            renderList();
            void selectionChanged();
        } catch (error) {
            controls.disabled = false;
            searchInput.disabled = true;
            selectAll.disabled = true;
            clearBtn.disabled = true;
            list.innerHTML = `<div style="${S.empty}color:#f66;">${t('errorLoadingWorkflows')}: ${escapeHtml(error.message)}</div>`;
        }
    }

    list.addEventListener('change', ({ target }) => {
        if (target.checked) selected.add(target.value);
        else selected.delete(target.value);
        void selectionChanged();
    });
    selectAll.addEventListener('change', () => {
        for (const box of visibleChoices) {
            box.checked = selectAll.checked;
            if (box.checked) selected.add(box.value);
            else selected.delete(box.value);
        }
        void selectionChanged();
    });
    clearBtn.addEventListener('click', () => {
        selected.clear();
        for (const box of visibleChoices) box.checked = false;
        void selectionChanged();
    });
    searchInput.addEventListener('input', renderList);
    refreshBtn.addEventListener('click', () => void loadWorkflows());
    cancelBtn.addEventListener('click', close);
    saveBtn.addEventListener('click', async () => {
        if (saveBtn.disabled || !selected.size) return;
        const batch = [...selected];
        const skipped = [];
        const failed = [];
        let created = 0;
        creating = true;
        controls.disabled = true;
        cancelBtn.disabled = true;
        saveBtn.disabled = true;
        saveBtn.textContent = t('creating');
        preview.hidden = false;

        for (const [index, name] of batch.entries()) {
            preview.textContent = t('creationProgress', {
                current: index + 1, total: batch.length, name,
            });
            try {
                const result = await createTemplate(name);
                if (result.skipped) skipped.push(name);
                else created++;
                existing.add(name);
                selected.delete(name);
            } catch (error) {
                failed.push(`${name}: ${error.message}`);
            }
        }

        creating = false;
        controls.disabled = false;
        cancelBtn.disabled = false;
        cancelBtn.textContent = t('close');
        renderList();
        preview.textContent = t('creationResult', {
            created, skipped: skipped.length, failed: failed.length,
        });
        for (const name of skipped) {
            const item = document.createElement('div');
            item.textContent = `${name}: ${t('existingTemplate')}`;
            preview.append(item);
        }
        for (const message of failed) {
            const item = document.createElement('div');
            item.style.color = '#f99';
            item.textContent = message;
            preview.append(item);
        }
        if (batch.length === 1 && created) close();
        if (created || skipped.length) await onDone?.();
    });

    open();
    await loadWorkflows();
}
