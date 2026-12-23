import { describe, expect, it } from 'vitest';
import { readPythonOutput } from './output';

describe('Python results', () => {
	const file = 'data:application/octet-stream;name=total.txt;base64,NDI=';
	const plot = 'data:image/png;base64,dGVzdA==';

	it('keeps output text and download records separate', () => {
		const out = readPythonOutput({ stdout: 'Result 42\n' + file + '\r\n', result: plot });
		expect(out.stdout).toBe('Result 42');
		expect(out.result).toBe('');
		expect(out.files.map((entry) => entry.name)).toEqual(['total.txt', 'plot.png']);
	});

	it('leaves invalid file names and general data URLs as plain text', () => {
		const stdout = [file.replace('total.txt', '../total.txt'), 'data:text/html,example'].join('\n');
		expect(readPythonOutput({ stdout })).toEqual({ stdout, files: [], result: '', stderr: '' });
	});

	it('limits output controls and preserves Python errors', () => {
		const out = readPythonOutput({ stdout: (file + '\n').repeat(101), stderr: 'Warning' });
		expect(out.files).toHaveLength(100);
		expect(out.stderr).toMatch(/^Warning\nOnly the first 100/);
	});
});
