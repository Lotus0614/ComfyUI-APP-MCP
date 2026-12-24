// Preact + htm bound as an html`` template tag.
// .mjs vendor files are intentional: ComfyUI only auto-loads *.js under
// WEB_DIRECTORY, so vendored modules are not treated as extensions.

import { h, render } from './vendor/preact.mjs';
import {
    useState,
    useEffect,
    useLayoutEffect,
    useRef,
    useCallback,
    useMemo,
} from './vendor/preact-hooks.mjs';
import htm from './vendor/htm.mjs';

export const html = htm.bind(h);
export {
    h,
    render,
    useState,
    useEffect,
    useLayoutEffect,
    useRef,
    useCallback,
    useMemo,
};
