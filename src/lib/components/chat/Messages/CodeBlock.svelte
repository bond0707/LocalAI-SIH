<script lang="ts">
	import hljs from 'highlight.js';
	import { getContext, onMount, tick, onDestroy } from 'svelte';
	import { config, pyodideWorker as pyodideWorkerStore } from '$lib/stores';

	import { MAX_FILES, MAX_INPUT } from '$lib/pyodide/pyodideSandboxHost';
	import { readPythonOutput, type OutputFile } from '$lib/pyodide/output';
	import Clip from '$lib/components/icons/Clip.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import { createPyodideWorker, pythonPackages } from '$lib/pyodide/createPyodideWorker';
	import {
		copyToClipboard,
		initMermaid,
		renderMermaidDiagram,
		renderVegaVisualization,
		unescapeHtml
	} from '$lib/utils';

	import 'highlight.js/styles/github-dark.min.css';
	import equal from 'fast-deep-equal';

	import CodeEditor from '$lib/components/common/CodeEditor.svelte';
	import SvgPanZoom from '$lib/components/common/SVGPanZoom.svelte';

	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronUpDown from '$lib/components/icons/ChevronUpDown.svelte';
	import CommandLine from '$lib/components/icons/CommandLine.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n = getContext('i18n');

	export let id = '';
	export let edit = true;

	type CodeToken = { raw?: string; text?: string };

	export let onSave = (value: string) => {};
	export let onUpdate = (e: CodeToken, codeBlockId = '') => {};
	export let onPreview = (value: string) => {};

	export let save = false;
	export let run = true;
	export let preview = false;
	export let collapsed = false;

	export let token: CodeToken | undefined = undefined;
	export let lang = '';
	export let code = '';
	export let attributes: { output?: string } = {};

	export let className = '';
	export let editorClassName = '';
	export let stickyButtonsClassName = 'top-0';

	let cancelRun: (() => void) | null = null;
	let inputPicker: HTMLInputElement;
	let selectedFiles: File[] = [];
	let inputError = '';

	let _code = '';
	$: if (code) {
		updateCode();
	}

	const updateCode = () => {
		_code = code;
	};

	let _token: CodeToken | null = null;

	let renderHTML: string | null = null;
	let renderError: string | null = null;

	let highlightedCode = null;
	let executing = false;

	let stdout: string | null = null;
	let stderr: string | null = null;
	let result: string | null = null;
	let files: OutputFile[] | null = null;

	let copied = false;
	let saved = false;

	const collapseCodeBlock = () => {
		collapsed = !collapsed;
	};

	const saveCode = () => {
		saved = true;

		code = _code;
		onSave(code);

		setTimeout(() => {
			saved = false;
		}, 1000);
	};

	const copyCode = async () => {
		copied = true;
		await copyToClipboard(_code);

		setTimeout(() => {
			copied = false;
		}, 1000);
	};

	const previewCode = () => {
		onPreview(code);
	};

	const checkPythonCode = (str: string) => {
		// Check if the string contains typical Python syntax characters
		const pythonSyntax = [
			'def ',
			'else:',
			'elif ',
			'try:',
			'except:',
			'finally:',
			'yield ',
			'lambda ',
			'assert ',
			'nonlocal ',
			'del ',
			'True',
			'False',
			'None',
			' and ',
			' or ',
			' not ',
			' in ',
			' is ',
			' with '
		];

		for (let syntax of pythonSyntax) {
			if (str.includes(syntax)) {
				return true;
			}
		}

		// If none of the above conditions met, it's probably not Python code
		return false;
	};

	function displayOutput(output: Parameters<typeof readPythonOutput>[0]) {
		const parsed = readPythonOutput(output);
		stdout = parsed.stdout;
		stderr = parsed.stderr;
		result = parsed.result;
		files = parsed.files.length ? parsed.files : null;
		if (!stdout && !stderr && !result && !files) result = 'Finished with no output.';
	}

	$: isPython =
		($config?.features?.enable_code_execution ?? false) &&
		(['python', 'py'].includes(lang.toLowerCase()) || (lang === '' && checkPythonCode(code)));

	const selectInputs = () => {
		const next = [...selectedFiles, ...Array.from(inputPicker.files ?? [])];
		inputPicker.value = '';
		if (next.length > MAX_FILES || next.reduce((n, file) => n + file.size, 0) > MAX_INPUT) {
			inputError = 'Choose up to 100 files totaling 20 MiB or less.';
		} else if (new Set(next.map((file) => file.name)).size !== next.length) {
			inputError = 'Use different names for each file.';
		} else {
			inputError = '';
			selectedFiles = next;
		}
	};

	const executePython = async (source: string) => {
		if (executing) return;
		result = stdout = stderr = files = null;
		executing = true;
		const worker = $pyodideWorkerStore ?? createPyodideWorker();
		if (!$pyodideWorkerStore) pyodideWorkerStore.set(worker);
		const jobId = crypto.randomUUID();
		let stopped = false;
		const handleMessage = (event: MessageEvent) => {
			if (event.data?.id !== jobId) return;
			worker.removeEventListener('message', handleMessage);
			displayOutput(event.data);
			executing = false;
			cancelRun = null;
		};

		cancelRun = () => {
			stopped = true;
			worker.removeEventListener('message', handleMessage);
			worker.postMessage({ type: 'cancel', id: jobId });
			executing = false;
			stderr = 'Python stopped.';
			cancelRun = null;
		};
		try {
			// These files go directly to this invocation, never through chat uploads.
			const inputs = await Promise.all(
				selectedFiles.map(async (file) => ({
					name: file.name,
					data: await file.arrayBuffer()
				}))
			);
			if (stopped) return;
			if ($pyodideWorkerStore !== worker) {
				cancelRun?.();
				return;
			}
			worker.addEventListener('message', handleMessage);
			worker.postMessage({
				id: jobId,
				code: source,
				packages: pythonPackages(source),
				files: inputs
			});
		} catch {
			if (stopped) return;
			cancelRun?.();
			stderr = 'Could not read the selected files. Select them again and retry.';
		}
	};

	let mermaid: Awaited<ReturnType<typeof initMermaid>> | null = null;
	const renderMermaid = async (code: string) => {
		if (!mermaid) {
			mermaid = await initMermaid();
		}
		return await renderMermaidDiagram(mermaid, code);
	};

	const render = async () => {
		if (token) onUpdate(token, id);
		if (lang === 'mermaid' && (token?.raw ?? '').slice(-4).includes('```')) {
			try {
				renderHTML = await renderMermaid(code);
			} catch (error) {
				console.error('Failed to render mermaid diagram:', error);
				const errorMsg = error instanceof Error ? error.message : String(error);
				renderError = $i18n.t('Failed to render diagram') + `: ${errorMsg}`;
				renderHTML = null;
			}
		} else if (
			(lang === 'vega' || lang === 'vega-lite') &&
			(token?.raw ?? '').slice(-4).includes('```')
		) {
			try {
				renderHTML = await renderVegaVisualization(code, lang);
			} catch (error) {
				console.error('Failed to render Vega visualization:', error);
				const errorMsg = error instanceof Error ? error.message : String(error);
				renderError = $i18n.t('Failed to render visualization') + `: ${errorMsg}`;
				renderHTML = null;
			}
		}
	};

	$: if (token) {
		if (token.text !== _token?.text || token.raw !== _token?.raw) {
			_token = token;
		} else if (!equal(token, _token)) {
			_token = token;
		}
	}

	$: if (_token) {
		render();
	}

	$: if (attributes) {
		onAttributesUpdate();
	}

	const onAttributesUpdate = () => {
		if (attributes?.output) {
			try {
				const output = JSON.parse(unescapeHtml(attributes.output));
				displayOutput(output);
			} catch (error) {
				console.error('Error:', error);
			}
		}
	};

	onMount(async () => {
		if (token) {
			onUpdate(token, id);
		}
	});

	onDestroy(() => {
		cancelRun?.();
	});
</script>

<div>
	<div
		class="relative {className} flex flex-col rounded-2xl border border-gray-100/30 dark:border-gray-850/30 my-0.5"
		dir="ltr"
	>
		{#if ['mermaid', 'vega', 'vega-lite'].includes(lang)}
			{#if renderHTML}
				<SvgPanZoom
					className=" rounded-2xl max-h-fit overflow-hidden"
					svg={renderHTML}
					content={_token?.text ?? code}
				/>
			{:else}
				<div class="p-3">
					{#if renderError}
						<div
							class="flex gap-2.5 border px-4 py-3 border-red-600/10 bg-red-600/10 rounded-2xl mb-2"
						>
							{renderError}
						</div>
					{/if}
					<pre>{code}</pre>
				</div>
			{/if}
		{:else}
			<div
				class="sticky {stickyButtonsClassName} left-0 right-0 py-1.5 px-3.5 gap-2 flex items-center justify-end w-full z-10 text-xs text-black dark:text-white bg-white dark:bg-black rounded-t-2xl"
			>
				<div class="flex-1 truncate">
					<Tooltip content={lang} placement="top-start">
						<span class=" truncate text-ellipsis">
							{lang}
						</span>
					</Tooltip>
				</div>

				<div class="flex items-center gap-0.5 shrink-0">
					<button
						class="flex gap-1 items-center bg-none border-none transition rounded-md px-1.5 py-0.5 bg-white dark:bg-black"
						on:click={collapseCodeBlock}
					>
						<div class=" -translate-y-[0.5px]">
							<ChevronUpDown className="size-3" />
						</div>

						<div>
							{collapsed ? $i18n.t('Expand') : $i18n.t('Collapse')}
						</div>
					</button>

					{#if isPython}
						{#if executing}
							<button
								type="button"
								aria-label="Stop Python"
								class="flex gap-1 items-center rounded-md px-1.5 py-0.5 font-medium text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950"
								on:click={() => cancelRun?.()}
							>
								<span class="size-2 bg-current rounded-[2px]"></span>Stop
							</button>
						{:else if run}
							<button
								class="flex gap-1 items-center run-code-button bg-none border-none transition rounded-md px-1.5 py-0.5 bg-white dark:bg-black"
								on:click={async () => {
									code = _code;
									await tick();
									executePython(code);
								}}
							>
								<div>
									{$i18n.t('Run')}
								</div>
							</button>
						{/if}
					{/if}

					{#if save}
						<button
							class="save-code-button bg-none border-none transition rounded-md px-1.5 py-0.5 bg-white dark:bg-black"
							on:click={saveCode}
						>
							{saved ? $i18n.t('Saved') : $i18n.t('Save')}
						</button>
					{/if}

					<button
						class="copy-code-button bg-none border-none transition rounded-md px-1.5 py-0.5 bg-white dark:bg-black"
						on:click={copyCode}>{copied ? $i18n.t('Copied') : $i18n.t('Copy')}</button
					>

					{#if preview && ['html', 'svg'].includes(lang)}
						<button
							class="flex gap-1 items-center run-code-button bg-none border-none transition rounded-md px-1.5 py-0.5 bg-white dark:bg-black"
							on:click={previewCode}
						>
							<div>
								{$i18n.t('Preview')}
							</div>
						</button>
					{/if}
				</div>
			</div>

			<div
				class="language-{lang} rounded-t-2xl -mt-8 {editorClassName
					? editorClassName
					: executing || stdout || stderr || result
						? ''
						: 'rounded-b-2xl'} overflow-hidden"
			>
				<div class=" pt-6.5 bg-white dark:bg-black"></div>

				{#if !collapsed}
					{#if edit}
						<CodeEditor
							value={code}
							{id}
							{lang}
							onSave={() => {
								saveCode();
							}}
							onChange={(value) => {
								_code = value;
							}}
						/>
					{:else}
						<pre
							class=" hljs p-4 px-5 overflow-x-auto"
							style="border-top-left-radius: 0px; border-top-right-radius: 0px; {(executing ||
								stdout ||
								stderr ||
								result) &&
								'border-bottom-left-radius: 0px; border-bottom-right-radius: 0px;'}"><code
								class="language-{lang} rounded-t-none whitespace-pre text-sm"
								>{#if lang && hljs.getLanguage(lang)}{@html hljs.highlight(code, {
										language: lang,
										ignoreIllegals: true
									}).value}{:else}{code}{/if}</code
							></pre>
					{/if}
				{:else}
					<div
						class="bg-white dark:bg-black dark:text-white rounded-b-2xl! pt-1 pb-2 px-4 flex flex-col gap-2 text-xs"
					>
						<span class="text-gray-500 italic">
							{$i18n.t('{{COUNT}} hidden lines', {
								COUNT: code.split('\n').length
							})}
						</span>
					</div>
				{/if}
			</div>

			{#if !collapsed}
				<div
					id="plt-canvas-{id}"
					class="bg-gray-50 dark:bg-black dark:text-white max-w-full overflow-x-auto scrollbar-hidden"
				/>

				{#if isPython && run}
					<div
						class="border-t border-gray-100 dark:border-gray-850 bg-white dark:bg-black px-3 py-2 text-xs"
					>
						<input
							type="file"
							class="hidden"
							aria-label="Python input files"
							multiple
							bind:this={inputPicker}
							on:change={selectInputs}
							disabled={executing}
						/>
						<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
							<button
								type="button"
								disabled={executing}
								class="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-gray-100 hover:bg-gray-200 dark:bg-gray-850 dark:hover:bg-gray-800 disabled:opacity-50"
								on:click={() => inputPicker.click()}
							>
								<Clip className="size-3.5" />Add local files
							</button>
							<span class="text-gray-500 dark:text-gray-400"
								>Browser only · <code>/mnt/uploads</code></span
							>
						</div>
						{#if inputError}<p role="alert" class="mt-1 text-red-600 dark:text-red-400">
								{inputError}
							</p>{/if}
						{#if selectedFiles.length}
							<div class="mt-2 flex flex-wrap gap-1.5">
								{#each selectedFiles as file}
									<button
										type="button"
										disabled={executing}
										aria-label={'Remove ' + file.name}
										class="flex max-w-full items-center gap-1 rounded-md border border-gray-200 dark:border-gray-700 px-2 py-1"
										on:click={() => {
											selectedFiles = selectedFiles.filter((item) => item !== file);
											inputError = '';
										}}
									>
										<span class="truncate">{file.name}</span><XMark />
									</button>
								{/each}
							</div>
						{/if}
					</div>
				{/if}

				{#if executing || stdout || stderr || result || files}
					<div
						class="bg-gray-50 dark:bg-black dark:text-white rounded-b-2xl! pt-2 pb-3 px-3.5 flex flex-col gap-2"
					>
						{#if executing}
							<div class=" ">
								<div class=" text-gray-500 text-xs mb-1">{$i18n.t('STDOUT/STDERR')}</div>
								<div class="text-sm">{$i18n.t('Running...')}</div>
							</div>
						{:else}
							{#if stdout || stderr}
								<div class=" ">
									<div class=" text-gray-500 text-xs mb-1">{$i18n.t('STDOUT/STDERR')}</div>
									<div
										class="text-sm font-mono whitespace-pre-wrap {(stdout?.split('\n').length ??
											0) > 100
											? `max-h-96`
											: ''}  overflow-y-auto"
									>
										{[stdout, stderr].filter(Boolean).join('\n')}
									</div>
								</div>
							{/if}
							{#if result || files}
								<div class=" ">
									<div class=" text-gray-500 text-xs mb-1">{$i18n.t('RESULT')}</div>
									{#if result}
										<div class="text-sm">{result}</div>
									{/if}
									{#if files}
										<div class="flex flex-col gap-2">
											{#each files as file}
												{#if file.type === 'image/png'}
													<img src={file.data} alt="Output" class=" w-full max-w-[36rem]" />
												{:else}
													<a
														href={file.data}
														download={file.name || 'download'}
														class="flex items-center gap-2 px-3 py-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors text-sm group"
													>
														<svg
															class="size-4 shrink-0 text-gray-500 dark:text-gray-400 group-hover:text-blue-500 transition-colors"
															fill="none"
															viewBox="0 0 24 24"
															stroke-width="1.5"
															stroke="currentColor"
														>
															<path
																stroke-linecap="round"
																stroke-linejoin="round"
																d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m.75 12 3 3m0 0 3-3m-3 3v-6m-1.5-9H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z"
															/>
														</svg>
														<span
															class="truncate text-gray-700 dark:text-gray-300 group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors"
														>
															{$i18n.t('Download')}
															{file.name || 'file'}
														</span>
													</a>
												{/if}
											{/each}
										</div>
									{/if}
								</div>
							{/if}
						{/if}
					</div>
				{/if}
			{/if}
		{/if}
	</div>
</div>
