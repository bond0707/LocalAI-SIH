import { expect, it } from 'vitest';
import { DEFAULT_PERMISSIONS, fillPermissions } from './permissions';

it('keeps edited flags separate from saved site settings', () => {
	const saved = { chat: { file_upload: true } };
	const flags = fillPermissions(saved);
	flags.chat.file_upload = false;
	expect(saved.chat.file_upload).toBe(true);
	expect(DEFAULT_PERMISSIONS.chat.file_upload).toBe(true);
	expect(fillPermissions(null).features.web_search).toBe(false);
});

it('stores only explicit group grants, including after a reset', () => {
	const flags = fillPermissions({ features: { notes: true } }, true);
	expect(flags.features.notes).toBe(true);
	expect(flags.features.code_interpreter).toBe(false);
	expect(flags.chat.file_upload).toBe(false);
	expect(fillPermissions({}, true).features.notes).toBe(false);
});
