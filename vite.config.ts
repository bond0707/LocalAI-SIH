import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

import { viteStaticCopy } from 'vite-plugin-static-copy';

const backendTarget = process.env.WEBUI_BACKEND_URL || 'http://127.0.0.1:8080';
if (!/^http:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):\d{1,5}\/?$/.test(backendTarget)) {
	throw new Error('Development requires a loopback WEBUI_BACKEND_URL.');
}

// Bind the browser bundle to the staged Python runtime, including optional wheels.
// Type checks can run on a fresh tree before the first offline build.
const manifest = 'static/pyodide/offline.json';
const runtimeDigest = existsSync(manifest)
	? createHash('sha256').update(readFileSync(manifest)).digest('hex')
	: '';

export default defineConfig({
	plugins: [
		sveltekit(),
		viteStaticCopy({
			targets: [
				{
					src: 'node_modules/onnxruntime-web/dist/*.jsep.*',

					dest: 'wasm'
				}
			]
		})
	],
	define: {
		LOCALAI_RUNTIME_DIGEST: JSON.stringify(runtimeDigest),
		APP_VERSION: JSON.stringify(process.env.npm_package_version),
		APP_BUILD_HASH: JSON.stringify(process.env.APP_BUILD_HASH || 'dev-build')
	},
	build: {
		sourcemap: false
	},
	server: {
		proxy: {
			'/api': {
				target: backendTarget,
				changeOrigin: false,
				ws: true
			},
			'/ollama': {
				target: backendTarget,
				changeOrigin: false
			},
			'/openai': {
				target: backendTarget,
				changeOrigin: false
			},
			'/oauth': {
				target: backendTarget,
				changeOrigin: false
			},
			'/ws': {
				target: backendTarget,
				changeOrigin: false,
				ws: true
			}
		}
	},
	worker: {
		format: 'es'
	},
	esbuild: {
		pure: ['console.log', 'console.debug', 'console.info', 'console.error']
	}
});
