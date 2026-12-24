import { html, useState, useEffect, useRef } from '../lib/preact.js';
import { t } from '../core/i18n.js';

let escStack = [];

function useEsc(active, handler) {
    const handlerRef = useRef(handler);
    handlerRef.current = handler;
    const idRef = useRef({});

    useEffect(() => {
        if (!active) return undefined;
        const id = idRef.current;
        escStack.push(id);
        const onKey = (event) => {
            if (event.key !== 'Escape') return;
            if (escStack[escStack.length - 1] !== id) return;
            event.preventDefault();
            event.stopPropagation();
            handlerRef.current?.();
        };
        window.addEventListener('keydown', onKey, true);
        return () => {
            escStack = escStack.filter((one) => one !== id);
            window.removeEventListener('keydown', onKey, true);
        };
    }, [active]);

    return null;
}

export function Modal({ title, onClose, children, footer, zIndex = 10000 }) {
    useEsc(true, onClose);

    return html`<div
        class="mcp-overlay mcp-root"
        style=${`z-index:${zIndex}`}
        onPointerDown=${(event) => {
            if (event.target === event.currentTarget) onClose?.();
        }}
    >
        <div
            class="mcp-modal"
            onPointerDown=${(event) => event.stopPropagation()}
        >
            <header class="mcp-head">
                <span class="mcp-title">${title}</span>
                <span class="mcp-spacer"></span>
                <button class="mcp-close" title=${t('close')} onClick=${onClose}>✕</button>
            </header>
            <div class="mcp-body">${children}</div>
            ${footer ? html`<div class="mcp-status">${footer}</div>` : null}
        </div>
    </div>`;
}

export function toast(text) {
    if (!text) return;
    const el = document.createElement('div');
    el.className = 'mcp-toast mcp-root';
    el.textContent = text;
    document.body.appendChild(el);
    requestAnimationFrame(() => el.classList.add('on'));
    setTimeout(() => {
        el.classList.remove('on');
        setTimeout(() => el.remove(), 220);
    }, 2400);
}
