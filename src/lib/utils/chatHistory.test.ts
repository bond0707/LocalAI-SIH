import { describe, expect, it } from 'vitest';
import {
	childIds,
	createMessagesList,
	lastDescendant,
	replyGroups,
	type ChatHistory
} from './chatHistory';

function thread(count: number) {
	const history: ChatHistory = { currentId: null, messages: {} };
	for (let i = 0; i < count; i++) {
		const id = String(i);
		const parentId = history.currentId;
		if (parentId) history.messages[parentId].childrenIds.push(id);
		history.messages[id] = {
			id,
			parentId,
			content: id,
			childrenIds: [],
			role: i % 2 ? 'assistant' : 'user'
		};
		history.currentId = id;
	}
	return history;
}

describe('saved conversations', () => {
	it('keeps the complete active branch when the viewport only shows the latest replies', () => {
		const h = thread(14);
		const visible = createMessagesList(h, h.currentId, 8);
		expect(visible.map((m) => m.id)).toEqual(['6', '7', '8', '9', '10', '11', '12', '13']);
		expect(createMessagesList(h, h.currentId)).toHaveLength(14);
		expect(lastDescendant(h, null)).toBe('13');
	});

	it('keeps alternate responses and roots out of the chosen transcript', () => {
		const h = thread(4);
		h.messages.alt = { ...h.messages[1], id: 'alt', childrenIds: [] };
		h.messages[0].childrenIds.push('alt');
		h.messages.second = { ...h.messages[0], id: 'second', childrenIds: [] };
		expect(childIds(h, '0')).toEqual(['1', 'alt']);
		expect(lastDescendant(h, null)).toBe('second');
		expect(lastDescendant(h, '0')).toBe('alt');
		expect(lastDescendant(h, '1')).toBe('3');
		expect(createMessagesList(h, 'alt').map((m) => m.id)).toEqual(['0', 'alt']);
	});

	it('uses the active version of each model without rewriting older saved data', () => {
		const h = thread(2);
		h.messages[0].models = ['alpha', 'beta'];
		h.messages[1].model = 'alpha';
		h.messages.beta = { ...h.messages[1], id: 'beta', model: 'beta', modelIdx: 1 };
		h.messages.new = { ...h.messages[1], id: 'new', modelIdx: 0 };
		h.messages[0].childrenIds.push('beta', 'new', 'missing');
		expect(replyGroups(h, '1').map((group) => group.selectedId)).toEqual(['1', 'beta']);
		expect(replyGroups(h, 'beta').map((group) => group.selectedId)).toEqual(['new', 'beta']);
		expect(h.messages[1].modelIdx).toBeUndefined();
		expect(replyGroups(h, 'new')[0].position).toBe(1);
	});

	it('stops on missing, circular or inconsistent saved links', () => {
		const h = thread(3);
		h.messages[1].childrenIds.push('missing', '0');
		expect(lastDescendant(h, '1')).toBe('2');
		expect(lastDescendant(h, 'missing')).toBeNull();
		h.messages[0].parentId = '2';
		h.messages[2].childrenIds.push('0');
		expect(lastDescendant(h, '0')).toBe('2');
		expect(createMessagesList(h, '2').map((m) => m.id)).toEqual(['0', '1', '2']);
		expect(createMessagesList(h, null)).toEqual([]);
	});
});
