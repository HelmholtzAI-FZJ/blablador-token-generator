// Shared helpers for the dashboard and admin pages. All scripts live in
// static files so the Content-Security-Policy can forbid inline scripts.

// CSRF: the server renders the token into <meta name="csrf-token">;
// attach it as the X-CSRF-Token header on every state-changing fetch.
function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// Human-readable reason from an error response ({"detail": "..."} or a
// list of validation errors).
async function errorMessage(response) {
    try {
        const body = await response.json();
        if (typeof body.detail === 'string') return body.detail;
        if (Array.isArray(body.detail)) return body.detail.map(item => item.msg).join('; ');
    } catch {}
    return `HTTP ${response.status}`;
}

function csrfHeaders(extra = {}) {
    const token = getCsrfToken();
    const headers = {...extra};
    if (token) headers['X-CSRF-Token'] = token;
    return headers;
}

// Elements declare behaviour with data-action="name"; one delegated listener
// dispatches clicks, so the markup needs no inline event handlers.
const actions = {};

function registerActions(map) {
    Object.assign(actions, map);
}

document.addEventListener('click', (event) => {
    const element = event.target.closest('[data-action]');
    if (!element || !actions[element.dataset.action]) return;
    event.preventDefault();
    actions[element.dataset.action](element, event);
});

registerActions({
    logout: async () => {
        try {
            const response = await fetch('/logout', {method: 'POST', headers: csrfHeaders()});
            if (!response.ok) throw new Error('Logout failed');
            window.location.href = '/';
        } catch {
            alert('Logout could not be completed. Please retry.');
        }
    },
});

// A curl command that tries a token against the Blablador API; the page
// names the URL in <meta name="blablador-test-url">.
function curlTest(token) {
    const meta = document.querySelector('meta[name="blablador-test-url"]');
    const url = meta ? meta.content : '';
    return `curl ${url} -H "Authorization: Bearer ${token}"`;
}

async function copyText(text, button) {
    try {
        await navigator.clipboard.writeText(text);
    } catch {
        const area = document.createElement('textarea');
        area.value = text;
        document.body.appendChild(area);
        area.select();
        document.execCommand('copy');
        area.remove();
    }
    if (button) {
        const label = button.innerHTML;
        button.textContent = 'Copied';
        setTimeout(() => { button.innerHTML = label; }, 2000);
    }
}

// Dates are shown and entered as ISO 8601 (2026-12-13, 2026-12-13 14:05) on
// every page, whatever the browser's language: the browser's locale is not
// the system's date format, and day/month order is ambiguous.
function pad2(number) {
    return String(number).padStart(2, '0');
}

function asDate(value) {
    if (!value) return null;
    const date = value instanceof Date ? value : new Date(value);
    return isNaN(date) ? null : date;
}

// The local day of a moment.
function isoDate(value) {
    const date = asDate(value);
    return date ? `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}` : '';
}

function isoDateTime(value) {
    const date = asDate(value);
    return date ? `${isoDate(date)} ${pad2(date.getHours())}:${pad2(date.getMinutes())}` : '';
}

// The UTC day of a moment (course days are UTC days).
function isoDateUtc(value) {
    const date = asDate(value);
    return date ? date.toISOString().slice(0, 10) : '';
}

// <input data-iso-date>: a text field holding YYYY-MM-DD, with a calendar
// button that opens the browser's date picker and writes back ISO.
function setupIsoDateInputs(root = document) {
    root.querySelectorAll('input[data-iso-date]:not([data-iso-ready])').forEach(input => {
        input.dataset.isoReady = 'true';
        input.type = 'text';
        input.placeholder = 'YYYY-MM-DD';
        input.pattern = '\\d{4}-\\d{2}-\\d{2}';
        input.inputMode = 'numeric';
        input.autocomplete = 'off';
        const picker = document.createElement('input');
        picker.type = 'date';
        picker.tabIndex = -1;
        picker.setAttribute('aria-hidden', 'true');
        picker.style.cssText = 'position:absolute; opacity:0; width:1px; height:1px; pointer-events:none;';
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-small';
        button.textContent = '📅';
        button.title = 'Choose a date';
        button.setAttribute('aria-label', 'Choose a date');
        button.addEventListener('click', () => {
            if (input.disabled) return;
            if (/^\d{4}-\d{2}-\d{2}$/.test(input.value)) picker.value = input.value;
            try { picker.showPicker(); } catch { picker.focus(); }
        });
        picker.addEventListener('change', () => {
            input.value = picker.value;
            input.dispatchEvent(new Event('change', {bubbles: true}));
        });
        const wrapper = document.createElement('span');
        wrapper.style.cssText = 'display:flex; gap:0.5rem; align-items:center; position:relative;';
        input.replaceWith(wrapper);
        input.style.flex = '1';
        wrapper.append(input, button, picker);
    });
}

document.addEventListener('DOMContentLoaded', () => setupIsoDateInputs());
if (document.readyState !== 'loading') setupIsoDateInputs();
