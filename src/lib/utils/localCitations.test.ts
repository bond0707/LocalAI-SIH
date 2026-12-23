import { describe, expect, it } from 'vitest';
import { citationPath, groupSources } from './localCitations';

describe('stored citations', () => {
	it('keeps each excerpt with its own metadata when some scores are missing', () => {
		const [group] = groupSources([
			{ source: { id: 'report' }, document: ['intro'] },
			{ source: { id: 'report' }, document: ['body'], metadata: [{ page: 2 }], distances: [0.7] }
		]);
		expect(group.documents).toEqual([
			{ document: 'intro', metadata: {}, distance: undefined },
			{ document: 'body', metadata: { page: 2 }, distance: 0.7 }
		]);
	});
	it('only creates an app path from a file identifier', () => {
		expect(citationPath({ file_id: 'local-id', page: 0 })).toBe('/files/local-id/content#page=1');
		expect(citationPath({ source: 'https://outside.invalid' })).toBeNull();
		expect(citationPath({ file_id: '../other' })).toBeNull();
		expect(citationPath({ file_id: 'file', page: -1 })).toBe('/files/file/content');
	});
});
