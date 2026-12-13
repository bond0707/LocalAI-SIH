// Runs once in a blob worker owned by an opaque, network-denied frame.
// The host supplies only packaged, same-origin assets and selected files.
// No RPC to the host is exposed to Python.
self.onmessage = async ({ data: job }) => {
	const { code, files, packages, assets, lock } = job;
	const reply = self.postMessage.bind(self);
	const limit = 2 * 1024 * 1024;
	let stdout = '';
	let stderr = '';
	let result = '';
	let moduleURL;

	try {
		const indexURL = 'http://127.0.0.1/pyodide/';
		// Pyodide expects fetch-shaped access to its stdlib, wasm and wheels.
		// This adapter only reads memory. CSP also denies native network APIs.
		self.fetch = async (resource) => {
			const url = resource instanceof Request ? resource.url : String(resource);
			const filename = url.slice(indexURL.length);
			if (!url.startsWith(indexURL) || !Object.hasOwn(assets, filename)) {
				throw new Error('Network access is disabled in the Python sandbox.');
			}
			return new Response(assets[filename], {
				headers: {
					'Content-Type': filename.endsWith('.wasm')
						? 'application/wasm'
						: 'application/octet-stream'
				}
			});
		};
		moduleURL = URL.createObjectURL(
			new Blob([assets['pyodide.asm.mjs']], { type: 'text/javascript' })
		);
		const loader =
			/** @type {typeof self & {loadPyodide: typeof import('pyodide').loadPyodide}} */ (self);
		const runtime = await loader.loadPyodide({
			indexURL,
			createPyodideModule: (await import(moduleURL)).default,
			lockFileContents: lock,
			packageBaseUrl: indexURL,
			packages,
			stdout: (text) => {
				if (stdout.length < limit) stdout += text.slice(0, limit - stdout.length) + '\n';
			},
			stderr: (text) => {
				if (stderr.length < limit) stderr += text.slice(0, limit - stderr.length) + '\n';
			}
		});
		const fs = runtime.FS;
		fs.mkdirTree('/mnt/uploads');
		fs.mkdirTree('/mnt/output');
		for (const file of files) {
			fs.mkdirTree(file.path.slice(0, file.path.lastIndexOf('/')));
			if (file.data) fs.writeFile(file.path, new Uint8Array(file.data));
			else fs.mkdirTree(file.path);
		}
		if (packages.includes('matplotlib')) {
			await runtime.runPythonAsync(
				[
					'import os, base64, io',
					'os.environ["MPLBACKEND"] = "Agg"',
					'import matplotlib.pyplot as plt',
					'def _show(*args, **kwargs):',
					'    buf = io.BytesIO()',
					'    plt.savefig(buf, format="png")',
					'    plt.clf()',
					'    print("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())',
					'plt.show = _show'
				].join('\n')
			);
		}
		const value = await runtime.runPythonAsync(code);
		if (value != null) result = String(value).slice(0, limit);
		for (const name of fs.readdir('/mnt/output')) {
			if (!/^[\w][\w .-]{0,120}$/.test(name)) continue;
			const path = '/mnt/output/' + name;
			const stat = fs.lstat(path);
			if (!fs.isFile(stat.mode)) continue;
			if (stat.size * 1.4 + stdout.length > limit) {
				stderr += 'Output file too large for this sandbox.\n';
				continue;
			}
			const bytes = fs.readFile(path);
			let binary = '';
			for (let i = 0; i < bytes.length; i += 8192) {
				binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
			}
			const type = name.endsWith('.png') ? 'image/png' : 'application/octet-stream';
			stdout += 'data:' + type + ';name=' + name + ';base64,' + btoa(binary) + '\n';
		}
	} catch (error) {
		stderr += error instanceof Error ? error.message : String(error);
	} finally {
		if (moduleURL) URL.revokeObjectURL(moduleURL);
		reply({ stdout, stderr, result });
	}
};
