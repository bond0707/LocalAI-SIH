import { describe, expect, it } from 'vitest';
import { marked, type Tokens } from 'marked';
import { chatTableCsv } from './chatTableCsv';

describe('chat table CSV export', () => {
	it('exports UTF-8 text, quotes, commas and formatted cells without link targets', () => {
		const [table] = marked.lexer(
			'| Café | Name |\n|--|--|\n| **a, "b"** | [R&amp;D](https://outside.invalid/) |'
		);
		expect(chatTableCsv(table as Tokens.Table)).toBe('\uFEFF"Café","Name"\r\n"a, ""b""","R&D"');
	});

	it('writes formula-like cells as text and preserves signed numbers', () => {
		const cells = (values: string[]) => values.map((text) => ({ text, tokens: [] }));
		const csv = chatTableCsv({
			header: cells(['=1+1', '  @example', '&#43;A1', '-12.5']),
			rows: [cells(['\t1', 'A\nB', '-A2', '+3.2e-3'])]
		});
		expect(csv).toBe(
			'\uFEFF"\'=1+1","\'  @example","\'+A1","-12.5"\r\n"\'\t1","A\nB","\'-A2","+3.2e-3"'
		);
	});
});
