import runner from './runner.js?raw';

type Job = {
	id: string;
	code?: string;
	packages?: string[];
	files?: { name: string; data: ArrayBuffer }[];
	type?: string;
	path?: string;
	dir?: string;
};

declare const LOCALAI_RUNTIME_DIGEST: string;
type Wheel = { file_name: string; depends: string[]; sha256: string };
type RuntimeManifest = {
	core: Record<string, string>;
	info: Record<string, unknown>;
	packages: Record<string, Wheel>;
};
export const MAX_FILES = 100;
const MAX_CODE = 256 * 1024;
const MAX_OUTPUT = 2 * 1024 * 1024;
export const MAX_INPUT = 20 * 1024 * 1024;
const asset = async (name: string, expected: string, signal: AbortSignal) => {
	if (!crypto.subtle || !expected)
		throw new Error('Python requires local HTTPS or localhost and a verified build.');
	if (!/^[\w.+-]+$/.test(name)) throw new Error('Invalid local runtime asset');
	const response = await fetch('/pyodide/' + name, {
		signal,
		credentials: 'omit',
		mode: 'same-origin',
		redirect: 'error'
	});
	if (!response.ok) throw new Error('Missing Python runtime asset: ' + name);
	const bytes = await response.arrayBuffer();
	const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
	const actual = Array.from(hash, (n) => n.toString(16).padStart(2, '0')).join('');
	if (actual !== expected) throw new Error('Python runtime checksum mismatch: ' + name);
	return bytes;
};

async function prepare(packages: string[], signal: AbortSignal) {
	const manifest = await asset('offline.json', LOCALAI_RUNTIME_DIGEST, signal);
	const { core, ...lock }: RuntimeManifest = JSON.parse(new TextDecoder().decode(manifest));
	const needed = new Map<string, string>([
		['python_stdlib.zip', core['python_stdlib.zip']],
		['pyodide.asm.mjs', core['pyodide.asm.mjs']],
		['pyodide.asm.wasm', core['pyodide.asm.wasm']]
	]);
	const add = (name: string) => {
		const wheel = lock.packages[name];
		if (!wheel?.file_name) throw new Error('Python package is not staged locally: ' + name);
		if (needed.has(wheel.file_name)) return;
		needed.set(wheel.file_name, wheel.sha256);
		wheel.depends.forEach(add);
	};
	packages.forEach(add);
	const entries = await Promise.all(
		[...needed].map(async ([name, hash]) => [name, await asset(name, hash, signal)] as const)
	);
	const loader = new TextDecoder().decode(await asset('pyodide.js', core['pyodide.js'], signal));
	return { source: loader + '\n' + runner, assets: Object.fromEntries(entries), lock };
}

// Only the virtual input directory is shared within a conversation. Python,
// its Javascript bridge, and writable runtime state die after each execution.
export class PyodideSandboxHost extends EventTarget {
	onmessage: ((event: MessageEvent) => void) | null = null;
	onerror: ((event: Event) => void) | null = null;
	private inputs = new Map<string, ArrayBuffer | null>([
		['/mnt', null],
		['/mnt/uploads', null]
	]);
	private active: { id: string; stop: () => void; cancel: () => void } | null = null;
	private closed = false;

	private reply(data: object) {
		const event = new MessageEvent('message', { data });
		this.onmessage?.(event);
		this.dispatchEvent(event);
	}

	private files(job: Job) {
		const path = job.path || job.dir || '/mnt/uploads';
		const parts = path.split('/');
		if (
			path.length > 1024 ||
			parts.length > 18 ||
			!path.startsWith('/') ||
			(path !== '/' && !parts.slice(1).every(safeName))
		)
			throw new Error('Invalid file path');
		const prefix = path === '/' ? '/' : path + '/';
		switch (job.type) {
			case 'fs:read': {
				const data = this.inputs.get(path);
				return data ? { data: data.slice(0) } : { error: 'File not found' };
			}
			case 'fs:list': {
				const entries = [];
				for (const [key, data] of this.inputs) {
					if (!key.startsWith(prefix)) continue;
					const name = key.slice(prefix.length);
					if (name && !name.includes('/'))
						entries.push({ name, type: data ? 'file' : 'directory', size: data?.byteLength ?? 0 });
				}
				return { entries };
			}
			case 'fs:upload':
			case 'fs:mkdir': {
				if (!prefix.startsWith('/mnt/uploads/'))
					throw new Error('Use /mnt/uploads for local files.');
				const next = new Map(this.inputs);
				if (job.type === 'fs:mkdir') {
					const parent = path.slice(0, path.lastIndexOf('/'));
					if (next.get(parent) !== null || (next.has(path) && next.get(path) !== null))
						throw new Error('Invalid folder location.');
					next.set(path, null);
				} else {
					if (next.get(path) !== null) throw new Error('Select a folder for uploads.');
					for (const file of job.files ?? []) addInput(next, prefix, file);
				}
				checkInputs(next);
				this.inputs = next;
				break;
			}
			case 'fs:delete':
				if (!path.startsWith('/mnt/uploads/')) break;
				for (const key of this.inputs.keys())
					if (key === path || key.startsWith(prefix)) this.inputs.delete(key);
				break;
		}
		return { success: true };
	}

	postMessage(job: Job) {
		// Match Worker semantics. Some callers register listeners after posting.
		queueMicrotask(() => {
			if (this.closed) return;
			if (job.type === 'cancel') {
				if (this.active?.id === job.id) this.active.cancel();
			} else if (job.type?.startsWith('fs:')) {
				try {
					this.reply({ id: job.id, type: job.type, ...this.files(job) });
				} catch (err) {
					this.reply({ id: job.id, type: job.type, error: String(err) });
				}
			} else if (this.active) {
				this.reply({ id: job.id, stderr: 'A local calculation is already running.' });
			} else {
				void this.execute(job);
			}
		});
	}

	private async execute(job: Job) {
		const iframe = document.createElement('iframe');
		iframe.setAttribute('sandbox', 'allow-scripts');
		iframe.title = 'Local Python sandbox';
		iframe.hidden = true;
		const channel = new MessageChannel();
		const controller = new AbortController();
		const stop = () => {
			clearTimeout(timeout);
			controller.abort();
			channel.port1.close();
			iframe.remove();
			this.active = null;
		};
		const fail = (stderr: string) => {
			if (controller.signal.aborted) return;
			stop();
			this.reply({ id: job.id, stderr });
		};
		const timeout = setTimeout(() => fail('Python stopped after 30 seconds.'), 30000);
		this.active = { id: job.id, stop, cancel: () => fail('Python stopped.') };
		try {
			if (typeof job.code !== 'string' || job.code.length > MAX_CODE)
				throw new Error('Python code must be at most 262,144 characters.');
			const inputs = new Map(this.inputs);
			for (const file of job.files ?? []) addInput(inputs, '/mnt/uploads/', file);
			checkInputs(inputs);
			const files = Array.from(inputs, ([path, data]) => ({ path, data }));
			const packages = [...new Set(job.packages ?? [])];
			const { source, assets, lock } = await prepare(packages, controller.signal);
			if (controller.signal.aborted) return;

			channel.port1.onmessage = ({ data }) => {
				if (controller.signal.aborted) return;
				stop();
				const output = (value: unknown) =>
					typeof value === 'string' ? value.slice(0, MAX_OUTPUT) : '';
				this.reply({
					id: job.id,
					stdout: output(data?.stdout),
					stderr: output(data?.stderr),
					result: output(data?.result)
				});
			};
			iframe.onload = () => {
				iframe.onload = null;
				iframe.contentWindow?.postMessage(
					{
						source,
						job: { code: job.code, files, packages, assets, lock }
					},
					'*',
					[channel.port2, ...Object.values(assets)]
				);
			};
			iframe.onerror = () => fail('Cannot open the local sandbox.');
			iframe.src = '/sandbox.html';
			document.body.appendChild(iframe);
		} catch (err) {
			fail(err instanceof Error ? err.message : String(err));
		}
	}

	terminate() {
		this.closed = true;
		this.active?.stop();
		this.inputs.clear();
		this.onmessage = null;
		this.onerror = null;
	}
}

const safeName = (name: string) =>
	typeof name === 'string' &&
	name.length > 0 &&
	name.length <= 255 &&
	!/[/\\\0]/.test(name) &&
	name !== '.' &&
	name !== '..';

function addInput(
	inputs: Map<string, ArrayBuffer | null>,
	prefix: string,
	file: { name: string; data: ArrayBuffer }
) {
	const path = prefix + file.name;
	if (
		!safeName(file.name) ||
		path.length > 1024 ||
		path.split('/').length > 18 ||
		inputs.get(path) === null ||
		!(file.data instanceof ArrayBuffer)
	)
		throw new Error('Invalid input file.');
	inputs.set(path, file.data);
}

function checkInputs(inputs: Map<string, ArrayBuffer | null>) {
	// The two permanent directories are not part of the user allowance.
	if (inputs.size > MAX_FILES + 2 || totalBytes(inputs) > MAX_INPUT)
		throw new Error('Python accepts up to 100 items and 20 MiB of input.');
}

const totalBytes = (files: Map<string, ArrayBuffer | null>) =>
	[...files.values()].reduce((sum, data) => sum + (data?.byteLength ?? 0), 0);
