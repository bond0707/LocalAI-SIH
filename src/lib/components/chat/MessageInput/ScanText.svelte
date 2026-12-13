<script lang="ts">
	import { onDestroy } from 'svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	export let attach: (name: string, content: string) => boolean;
	let picker: HTMLInputElement;
	let show = false;
	let busy = false;
	let text = '';
	let name = '';
	let error = '';
	let pages = 0;
	let ocrPages = 0;
	let request: AbortController;

	export const open = () => picker.click();

	export async function scan(file: File) {
		if (!file) return;
		request?.abort();
		const current = new AbortController();
		request = current;
		show = true;
		name = file.name;
		text = '';
		error = '';
		busy = true;
		try {
			if (file.size > 20 * 1024 * 1024) throw new Error('Choose a file up to 20 MB.');
			const body = new FormData();
			body.append('file', file);
			const response = await fetch(WEBUI_API_BASE_URL + '/files/scan', {
				method: 'POST',
				headers: { Authorization: 'Bearer ' + localStorage.token },
				body,
				signal: current.signal
			});
			const result = await response.json();
			if (!response.ok) throw new Error(result.detail || 'Scan failed.');
			if (current.signal.aborted) return;
			text = result.text;
			pages = result.pages;
			ocrPages = result.ocr_pages;
		} catch (err) {
			if (!current.signal.aborted) error = err instanceof Error ? err.message : 'Scan failed.';
		} finally {
			if (!current.signal.aborted) busy = false;
		}
	}

	$: if (!show) {
		request?.abort();
		text = '';
	}
	onDestroy(() => request?.abort());
</script>

<input
	type="file"
	hidden
	bind:this={picker}
	accept=".png,.jpg,.jpeg,.tif,.tiff,.webp,.bmp,.pdf"
	on:change={() => {
		const file = picker.files?.[0];
		picker.value = '';
		if (file) scan(file);
	}}
/>
<Modal bind:show>
	<div class="flex flex-col gap-4 p-6">
		<div>
			<h2 class="text-lg font-semibold">Scan text</h2>
			<div class="truncate text-sm text-gray-500">{name}</div>
		</div>
		{#if busy}
			<p role="status" class="text-sm">Reading pages on the local server…</p>
		{:else if error}
			<p role="alert" class="text-sm text-red-600 dark:text-red-400">{error}</p>
		{:else}
			<p class="text-sm text-gray-600 dark:text-gray-300">
				{pages}
				{pages === 1 ? 'page' : 'pages'} with text · {ocrPages} read by OCR. Check names, numbers and
				units before attaching. Only the text below goes into chat.
			</p>
			<textarea
				aria-label="Extracted text"
				bind:value={text}
				spellcheck="false"
				class="h-[42vh] resize-y rounded-xl border border-gray-200 dark:border-gray-700 bg-transparent p-3 text-sm"
			></textarea>
		{/if}
		<div class="flex items-center justify-end gap-3 text-sm">
			<button type="button" on:click={() => (show = false)}>Cancel</button>
			{#if error}
				<button
					type="button"
					class="rounded-xl bg-gray-900 text-white px-4 py-2 dark:bg-gray-100 dark:text-black"
					on:click={open}>Choose another file</button
				>
			{:else}
				<button
					type="button"
					disabled={busy || !text.trim()}
					class="rounded-xl bg-gray-900 text-white px-4 py-2 dark:bg-gray-100 dark:text-black disabled:opacity-40"
					on:click={() => {
						if (attach(name + '.txt', text.trim())) show = false;
					}}>Attach text</button
				>
			{/if}
		</div>
	</div>
</Modal>
