// A build must also work on a disconnected host. The core Python runtime comes
// from the locked npm package. Optional wheels are supplied by the operator.
import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const dest = 'static/pyodide';
const source = 'node_modules/pyodide';
await mkdir(dest, { recursive: true });
const core = {};
for (const name of ['pyodide.js', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip']) {
	const bytes = await readFile(join(source, name));
	core[name] = createHash('sha256').update(bytes).digest('hex');
	await writeFile(join(dest, name), bytes);
}

const lock = JSON.parse(await readFile(join(source, 'pyodide-lock.json'), 'utf8'));
const extras = JSON.parse(await readFile(join(dest, 'pyodide-lock.json'), 'utf8'));
for (const name of ['black', 'mypy_extensions', 'pytokens', 'pathspec']) {
	lock.packages[name.replaceAll('_', '-')] = extras.packages[name];
}
lock.packages.black.depends = [
	'click',
	'packaging',
	'pathspec',
	'platformdirs',
	'mypy-extensions',
	'pytokens'
];

const available = {};
for (const [name, pkg] of Object.entries(lock.packages)) {
	const filename = pkg.file_name;
	if (!/^[\w.+-]+\.whl$/.test(filename)) continue;
	const path = join(process.env.LOCALAI_WHEELS || dest, filename);
	try {
		const bytes = await readFile(path);
		if (createHash('sha256').update(bytes).digest('hex') !== pkg.sha256) {
			throw new Error('Invalid local wheel checksum for ' + filename);
		}
		if (process.env.LOCALAI_WHEELS) await writeFile(join(dest, filename), bytes);
		available[name] = pkg;
	} catch (error) {
		if (error.code !== 'ENOENT') throw error;
	}
}
await writeFile(
	join(dest, 'offline.json'),
	JSON.stringify({ info: lock.info, core, packages: available })
);
console.log(
	'Prepared local Python runtime with ' + Object.keys(available).length + ' verified wheels.'
);
