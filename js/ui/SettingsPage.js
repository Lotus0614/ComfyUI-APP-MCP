import { html, useState, useEffect } from '../lib/preact.js';
import { apiFetch } from '../core/http.js';
import { t } from '../core/i18n.js';
import { toast } from './Modal.js';

const FIELDS = [
    {
        key: 'run_template_timeout',
        kind: 'number',
        nameKey: 'runTemplateTimeoutSetting',
        tipKey: 'runTemplateTimeoutTooltip',
        min: 1,
        step: 1,
    },
    {
        key: 'max_concurrency',
        kind: 'number',
        nameKey: 'maxConcurrencySetting',
        tipKey: 'maxConcurrencyTooltip',
        step: 1,
    },
    {
        key: 'template_token_enabled',
        kind: 'boolean',
        nameKey: 'templateTokenEnabledSetting',
        tipKey: 'templateTokenEnabledTooltip',
    },
    {
        key: 'template_token_max_uses',
        kind: 'number',
        nameKey: 'templateTokenMaxUsesSetting',
        tipKey: 'templateTokenMaxUsesTooltip',
        min: 1,
        step: 1,
    },
    {
        key: 'template_token_ttl_hours',
        kind: 'number',
        nameKey: 'templateTokenTtlHoursSetting',
        tipKey: 'templateTokenTtlHoursTooltip',
        min: 0.1,
        step: 0.5,
    },
    {
        key: 'update_doc_enabled',
        kind: 'boolean',
        nameKey: 'updateDocEnabledSetting',
        tipKey: 'updateDocEnabledTooltip',
    },
    {
        key: 'template_authoring_guide_enabled',
        kind: 'boolean',
        nameKey: 'authoringGuideEnabledSetting',
        tipKey: 'authoringGuideEnabledTooltip',
    },
    {
        key: 'embed_workflow_metadata',
        kind: 'boolean',
        nameKey: 'embedWorkflowMetadataSetting',
        tipKey: 'embedWorkflowMetadataTooltip',
    },
    {
        key: 'http_tools_enabled',
        kind: 'boolean',
        nameKey: 'httpToolsEnabledSetting',
        tipKey: 'httpToolsEnabledTooltip',
    },
    {
        key: 'http_tools_token',
        kind: 'text',
        secret: true,
        nameKey: 'httpToolsTokenSetting',
        tipKey: 'httpToolsTokenTooltip',
    },
];

export default function SettingsPage() {
    const [values, setValues] = useState(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [status, setStatus] = useState('');
    const [cacheStatus, setCacheStatus] = useState('');

    const load = async () => {
        setBusy(true);
        setError('');
        try {
            const data = await apiFetch('/settings');
            setValues(data.settings || {});
        } catch (err) {
            setError(t('settingsLoadFailed', { message: err.message }));
        } finally {
            setBusy(false);
        }
    };

    useEffect(() => {
        void load();
    }, []);

    const setField = (key, value) => {
        setValues((prev) => ({ ...prev, [key]: value }));
        setStatus('');
    };

    const save = async () => {
        setBusy(true);
        setError('');
        setStatus('');
        try {
            const payload = {};
            for (const field of FIELDS) {
                const raw = values?.[field.key];
                if (field.kind === 'number') {
                    const num = Number(raw);
                    if (!Number.isFinite(num)) {
                        throw new Error(`${t(field.nameKey)}: invalid number`);
                    }
                    payload[field.key] = num;
                } else if (field.kind === 'text') {
                    payload[field.key] = String(raw ?? '').trim();
                } else {
                    payload[field.key] = Boolean(raw);
                }
            }
            const data = await apiFetch('/settings', {
                method: 'POST',
                body: JSON.stringify({ values: payload }),
            });
            setValues(data.settings || payload);
            setStatus(t('settingsSaved'));
            toast(t('settingsSaved'));
        } catch (err) {
            setError(String(err.message || err));
        } finally {
            setBusy(false);
        }
    };

    const clearCache = async () => {
        if (!confirm(t('clearUploadCacheConfirm'))) return;
        setCacheStatus(t('clearingUploadCache'));
        setError('');
        try {
            const result = await apiFetch('/upload-cache/clear', { method: 'POST' });
            let text = t('clearUploadCacheComplete', {
                deleted: result.deleted || 0,
                directory: result.cache_dir || 'mcp_cache',
            });
            if (result.failed?.length) {
                text += ` ${t('clearUploadCacheFailed', { count: result.failed.length })}`;
            }
            setCacheStatus(text);
        } catch (err) {
            setCacheStatus(t('clearUploadCacheError', { message: err.message }));
        }
    };

    if (!values && busy) {
        return html`<div class="mcp-page"><div class="mcp-empty">${t('loading')}</div></div>`;
    }

    return html`
        <div class="mcp-page">
            ${error ? html`<div class="mcp-error">${error}</div>` : null}
            ${status ? html`<div class="mcp-ok">${status}</div>` : null}

            <div class="mcp-section-title">${t('settingsRuntime')}</div>
            <div class="mcp-settings-grid">
                ${FIELDS.map((field) => {
                    const value = values?.[field.key];
                    return html`<div class="mcp-setting" key=${field.key}>
                        <div class="mcp-setting-head">
                            <div class="mcp-grow">
                                <div class="mcp-setting-name">${t(field.nameKey)}</div>
                                <div class="mcp-setting-tip">${t(field.tipKey)}</div>
                            </div>
                            <div class="mcp-setting-control">
                                ${field.kind === 'boolean'
                                    ? html`<input
                                          type="checkbox"
                                          checked=${Boolean(value)}
                                          onChange=${(event) =>
                                              setField(field.key, event.currentTarget.checked)}
                                      />`
                                    : field.kind === 'text'
                                      ? html`<input
                                            class="mcp-input"
                                            type=${field.secret ? 'password' : 'text'}
                                            autocomplete="off"
                                            value=${value ?? ''}
                                            onInput=${(event) =>
                                                setField(field.key, event.currentTarget.value)}
                                        />`
                                      : html`<input
                                            class="mcp-input"
                                            type="number"
                                            min=${field.min}
                                            step=${field.step}
                                            value=${value ?? ''}
                                            onInput=${(event) =>
                                                setField(field.key, event.currentTarget.value)}
                                        />`}
                            </div>
                        </div>
                    </div>`;
                })}
            </div>

            <div class="mcp-row">
                <div class="mcp-grow"></div>
                <button class="mcp-btn primary" disabled=${busy} onClick=${save}>
                    ${busy ? t('saving') : t('save')}
                </button>
            </div>

            <div class="mcp-section-title" style="margin-top:8px;">${t('settingsMaintenance')}</div>
            <div class="mcp-card">
                <div class="mcp-muted" style="margin-bottom:8px;">${t('uploadCacheTooltip')}</div>
                <div class="mcp-row">
                    <button class="mcp-btn danger" onClick=${clearCache}>
                        ${t('clearUploadCache')}
                    </button>
                    ${cacheStatus ? html`<span class="mcp-muted">${cacheStatus}</span>` : null}
                </div>
            </div>
        </div>
    `;
}
