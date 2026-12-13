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

type Wheel = { file_name: string; depends: string[] };
const MAX_OUTPUT = 2 * 1024 * 1024;
const MAX_INPUT = 20 * 1024 * 1024;
const asset = async (name: string, signal: AbortSignal) => {
	if (!/^[\w.+-]+$/.test(name)) throw new Error('Invalid local runtime asset');
	const response = await fetch('/pyodide/' + name, {
		signal,
		credentials: 'omit',
		mode: 'same-origin',
		redirect: 'error'
	});
	if (!response.ok) throw new Error('Missing Python runtime asset: ' + name);
	return response;
};

async function prepare(packages: string[], signal: AbortSignal) {
	const lock: { packages: Record<string, Wheel> } = await (
		await asset('offline.json', signal)
	).json();
	const needed = new Set(['python_stdlib.zip', 'pyodide.asm.mjs', 'pyodide.asm.wasm']);
	const add = (name: string) => {
		const wheel = lock.packages[name];
		if (!wheel?.file_name) throw new Error('Python package is not staged locally: ' + name);
		if (needed.has(wheel.file_name)) return;
		needed.add(wheel.file_name);
		wheel.depends.forEach(add);
	};
	packages.forEach(add);
	const entries = await Promise.all(
		[...needed].map(
			async (name) => [name, await (await asset(name, signal)).arrayBuffer()] as const
		)
	);
	const loader = await (await asset('pyodide.js', signal)).text();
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
	private active: (() => void) | null = null;
	private closed = false;

	private reply(data: object) {
		const event = new MessageEvent('message', { data });
		this.onmessage?.(event);
		this.dispatchEvent(event);
	}

	private files(job: Job) {
		const path = job.path || job.dir || '/mnt/uploads';
		const parts = path.split('/');
		if (parts.includes('..') || parts.includes('.')) throw new Error('Invalid file path');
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
			case 'fs:mkdir':
				if (!prefix.startsWith('/mnt/uploads/'))
					throw new Error('Use /mnt/uploads for local files.');
				if (job.type === 'fs:mkdir') this.inputs.set(path, null);
				else {
					const next = new Map(this.inputs);
					for (const file of job.files ?? []) {
						if (!safeName(file.name)) throw new Error('Invalid file name');
						next.set(prefix + file.name, file.data);
					}
					if (next.size > 100 || totalBytes(next) > MAX_INPUT)
						throw new Error('Sandbox input limit reached.');
					this.inputs = next;
				}
				break;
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
			if (job.type?.startsWith('fs:')) {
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
		this.active = stop;
		try {
			const inputs = new Map(this.inputs);
			for (const file of job.files ?? []) {
				if (!safeName(file.name)) throw new Error('Invalid file name');
				inputs.set('/mnt/uploads/' + file.name, file.data);
			}
			if (totalBytes(inputs) > MAX_INPUT) throw new Error('Sandbox inputs exceed 20 MB.');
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
		this.active?.();
		this.inputs.clear();
		this.onmessage = null;
		this.onerror = null;
	}
}

const safeName = (name: string) =>
	Boolean(name) && !/[/\\\0]/.test(name) && name !== '.' && name !== '..';
const totalBytes = (files: Map<string, ArrayBuffer | null>) =>
	[...files.values()].reduce((sum, data) => sum + (data?.byteLength ?? 0), 0);
