export type OutputFile = { type: string; name: string; data: string };

const MAX_DOWNLOADS = 100;

/**
 * Parse a data URI line to extract type, name, and data.
 * Supports both image data URIs (data:image/png;base64,...) and
 * document data URIs (data:<mime>;name=<filename>;base64,...).
 * Returns null if the line is not a recognized data URI.
 */
function parseDataUri(line: string): OutputFile | null {
	if (!line.startsWith('data:')) return null;
	// Match: data:<mime>;name=<filename>;base64,<payload>
	const named =
		/^data:([\w.+/-]{1,128});name=([\w][\w .-]{0,120});base64,[a-zA-Z0-9+/]*={0,2}$/.exec(line);
	if (named) return { type: named[1], name: named[2], data: line };
	// Match: data:image/png;base64,<payload> (legacy matplotlib format)
	if (/^data:image\/png;base64,[a-zA-Z0-9+/]+={0,2}$/.test(line))
		return { type: 'image/png', name: 'plot.png', data: line };
	return null;
}

export function readPythonOutput(output: { stdout?: unknown; result?: unknown; stderr?: unknown }) {
	const files: OutputFile[] = [];
	let skipped = false;
	const text = (value: unknown) => {
		if (typeof value !== 'string') return '';
		return value
			.split(/\r?\n/)
			.filter((line) => {
				const file = parseDataUri(line);
				if (!file) return true;
				if (files.length < MAX_DOWNLOADS) files.push(file);
				else skipped = true;
				return false;
			})
			.join('\n')
			.trimEnd();
	};
	const stdout = text(output.stdout);
	const result = text(output.result);
	const stderr = [
		typeof output.stderr === 'string' ? output.stderr : '',
		skipped ? 'Only the first 100 output files are shown.' : ''
	]
		.filter(Boolean)
		.join('\n');
	return { stdout, result, stderr, files };
}
