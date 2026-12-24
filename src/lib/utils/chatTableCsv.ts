import { decode } from 'html-entities';
import type { Token, Tokens } from 'marked';

function displayText(token: Token): string {
	if (token.type === 'br') return '\n';
	if ('tokens' in token && token.tokens?.length) return token.tokens.map(displayText).join('');
	return 'text' in token && typeof token.text === 'string' ? token.text : token.raw;
}

function asCell(cell: Tokens.TableCell): string {
	const value = decode(cell.tokens.length ? cell.tokens.map(displayText).join('') : cell.text);
	// Treat formula-like model output as text. Keep ordinary signed numbers numeric.
	const numeric = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value);
	const text =
		!numeric && (/^[\t\r\n]/.test(value) || /^\s*[=+\-@＝＋－＠]/.test(value))
			? "'" + value
			: value;
	return '"' + text.replace(/"/g, '""') + '"';
}

export function chatTableCsv(table: Pick<Tokens.Table, 'header' | 'rows'>): string {
	return (
		'\uFEFF' + [table.header, ...table.rows].map((row) => row.map(asCell).join(',')).join('\r\n')
	);
}
