// Only the per-login fingerprint is script-readable. A change in another tab
// means its HttpOnly cookie may now belong to someone else.
const tabKey = 'localai.session';
let current: string | null = null;

function bindTab(hint: string | null) {
	if (!hint || sessionStorage.getItem(tabKey) !== hint) {
		sessionStorage.clear();
		if (hint) sessionStorage.setItem(tabKey, hint);
	}
	current = hint;
}

export function startBrowserSession() {
	const hint = localStorage.getItem('token');
	// Discard old bearer credentials and never copy them to session storage.
	if (hint && !/^local-[0-9a-f]{64}$/.test(hint)) localStorage.removeItem('token');
	for (const key of Object.keys(localStorage)) {
		if (key.startsWith('chat-input') || key === 'selectedTerminalId' || key === 'redirectPath')
			localStorage.removeItem(key);
	}
	bindTab(localStorage.getItem('token'));
}

export function setBrowserLogin(hint: string | null) {
	bindTab(hint);
	if (hint) localStorage.setItem('token', hint);
	else localStorage.removeItem('token');
}

export function browserSessionChanged() {
	return current !== localStorage.getItem('token');
}
