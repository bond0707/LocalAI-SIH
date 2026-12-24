import { describe, expect, it } from 'vitest';
import { Marked } from 'marked';
import { disableSingleTilde } from './strikethrough-extension';

describe('chat strikethrough', () => {
	const md = new Marked(disableSingleTilde);

	it('preserves literal tildes and strikes double pairs', () => {
		expect(md.parseInline('~/notes ~1~ ~~two~~ ~3~')).toBe('~/notes ~1~ <del>two</del> ~3~');
	});

	it('leaves code alone and supports formatting inside a strike', () => {
		expect(md.parseInline('`~~x~~` ~~**y**~~')).toBe(
			'<code>~~x~~</code> <del><strong>y</strong></del>'
		);
	});
});
