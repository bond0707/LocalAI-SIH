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

/** Downloaded objects are handled locally. Never navigate to a generated data page. */
export function localNavigation(href: string, origin: string, download = false): boolean {
	if (localLink(href, origin)) return true;
	if (!download) return false;
	try {
		const url = new URL(href, origin);
		return url.protocol === 'data:' || (url.protocol === 'blob:' && url.origin === origin);
	} catch {
		return false;
	}
}

/** Cover regular links, middle-clicks and popups in older views and saved content. */
export function guardLocalNavigation(onBlocked: () => void) {
	const handleLink = (event: MouseEvent) => {
		const link = event.composedPath().find((el) => el instanceof HTMLAnchorElement);
		if (!(link instanceof HTMLAnchorElement) || !link.hasAttribute('href')) return;
		link.removeAttribute('ping');
		if (localNavigation(link.href, location.origin, link.hasAttribute('download'))) return;
		event.preventDefault();
		event.stopImmediatePropagation();
		onBlocked();
	};
	const original = window.open;
	const openLocal: typeof window.open = (url, target, features) => {
		if (!url || !localLink(String(url), location.origin)) {
			onBlocked();
			return null;
		}
		return original.call(window, url, target, features);
	};
	window.open = openLocal;
	document.addEventListener('click', handleLink, true);
	document.addEventListener('auxclick', handleLink, true);
	return () => {
		if (window.open === openLocal) window.open = original;
		document.removeEventListener('click', handleLink, true);
		document.removeEventListener('auxclick', handleLink, true);
	};
}
