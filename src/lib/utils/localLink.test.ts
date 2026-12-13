import { describe, expect, it } from 'vitest';

import { localLink } from './localLink';

describe('links in messages', () => {
	const origin = 'https://chat.intra:8443';

	it('permits the current local app and in-document links', () => {
		for (const link of ['#section', '/notes/123', '/c/abc', origin + '/api/v1/files/a/content']) {
			expect(localLink(link, origin)).toBe(true);
		}
	});

	it('keeps off-site links, alternate ports and non-HTTP schemes inert', () => {
		for (const link of [
			'',
			'https://elsewhere.invalid',
			'//elsewhere.invalid',
			'/\\elsewhere.invalid',
			'http://chat.intra:8443',
			'https://chat.intra',
			'https://user@chat.intra:8443',
			'file:///tmp/example',
			'data:text/html,hi',
			'blob:https://chat.intra:8443/id',
			'javascript:void(0)'
		]) {
			expect(localLink(link, origin)).toBe(false);
		}
	});
});
