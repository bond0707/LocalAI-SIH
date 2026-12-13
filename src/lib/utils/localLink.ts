/** Never navigate to a URL supplied by a model, note or document off site. */
export function localLink(href: string, origin: string): boolean {
	if (!href || typeof href !== 'string') return false;
	try {
		const url = new URL(href, origin);
		return (
			(url.protocol === 'http:' || url.protocol === 'https:') &&
			url.origin === origin &&
			!url.username &&
			!url.password
		);
	} catch {
		return false;
	}
}
