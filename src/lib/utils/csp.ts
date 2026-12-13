import DOMPurify from 'dompurify';

// These are static, sandboxed previews. The Python worker has a separate,
// opaque frame with its own response policy and a narrow message channel.
export function injectCsp(html: string, csp: string): string {
	const policy = csp || "default-src 'none'; base-uri 'none'; form-action 'none'";
	const content = DOMPurify.sanitize(html, {
		USE_PROFILES: { html: true },
		FORBID_TAGS: ['form', 'iframe', 'link', 'meta', 'base', 'video', 'audio', 'source'],
		FORBID_ATTR: ['href', 'src', 'srcset', 'ping', 'download', 'action', 'formaction', 'target']
	});
	return `<meta http-equiv="Content-Security-Policy" content="${policy.replaceAll('"', '&quot;')}">${content}`;
}
