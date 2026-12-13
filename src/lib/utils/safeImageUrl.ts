import { WEBUI_BASE_URL } from '$lib/constants';

// LICENSE covers this Open WebUI fallback logo.
// Do not alter, remove, obscure, or replace it except as LICENSE permits:
// https://docs.openwebui.com/license.
const PLACEHOLDER_IMAGE = '/favicon.png';

// A leading slash alone also matches protocol-relative URLs. Parse first.
export function safeImageUrl(url: string, _allowExternal = false): string {
	if (url && /^data:image\/(?:png|jpeg|webp|gif|avif|svg\+xml)[;,]/i.test(url)) return url;
	try {
		if (url && new URL(url, location.origin).origin === location.origin) return url;
	} catch {
		// Invalid or untrusted image source.
	}
	return WEBUI_BASE_URL + PLACEHOLDER_IMAGE;
}
