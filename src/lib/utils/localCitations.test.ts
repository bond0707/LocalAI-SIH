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
	it('keeps same-name files separate and preserves order when source metadata is missing', () => {
		const groups = groupSources([
			{ source: { name: 'Report', id: 'old' }, document: ['No metadata'] },
			{
				document: ['First', 'Other', 'Last'],
				metadata: [
					{ file_id: 'a', source: 'report.pdf' },
					{ file_id: 'b', source: 'report.pdf' },
					{ file_id: 'a', source: 'report.pdf' }
				]
			}
		]);
		expect(groups.map((entry) => entry.id)).toEqual(['old', 'a', 'b']);
		expect(groups[1].documents.map((entry) => entry.document)).toEqual(['First', 'Last']);
	});
	it('only creates an app path from a file identifier', () => {
		expect(citationPath({ file_id: 'local-id', page: 0 })).toBe('/files/local-id/content#page=1');
		expect(citationPath({ source: 'https://outside.invalid' })).toBeNull();
		expect(citationPath({ file_id: '../other' })).toBeNull();
		expect(citationPath({ file_id: 'file', page: -1 })).toBe('/files/file/content');
	});
});
