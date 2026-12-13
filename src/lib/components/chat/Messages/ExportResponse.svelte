<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ArrowDownTray from '$lib/components/icons/ArrowDownTray.svelte';

	export let content: string;
	let show = false;
	let busy = false;
	const formats = [
		['Word', 'docx'],
		['Excel', 'xlsx'],
		['PowerPoint', 'pptx']
	];

	async function download(format: string) {
		show = false;
		if (busy) return;
		busy = true;
		try {
			if (content.length > 100000) throw new Error('Export up to 100,000 characters at once.');
			const response = await fetch(WEBUI_API_BASE_URL + '/utils/export', {
				method: 'POST',
				headers: {
					'Content-Type': 'application/json',
					Authorization: 'Bearer ' + localStorage.token
				},
				body: JSON.stringify({ format, content }),
				mode: 'same-origin',
				redirect: 'error'
			});
			if (!response.ok) {
				const message = (await response.json()).detail;
				throw new Error(typeof message === 'string' ? message : 'Unable to export this response.');
			}
			const url = URL.createObjectURL(await response.blob());
			const link = document.createElement('a');
			link.href = url;
			link.download = 'response.' + format;
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 30000);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : 'Unable to export this response.');
		} finally {
			busy = false;
		}
	}
</script>

<Dropdown bind:show align="start">
	<button
		type="button"
		title="Download response"
		aria-label="Download response"
		disabled={busy}
		class="flex cursor-pointer items-center rounded-lg p-1.5 text-gray-500 hover:bg-black/5 hover:text-black dark:hover:bg-white/5 dark:hover:text-white"
	>
		{#if busy}<Spinner className="size-4" />{:else}<ArrowDownTray className="size-4" />{/if}
	</button>
	<div slot="content">
		<DropdownMenu className="z-[99999] min-w-44">
			{#each formats as [name, extension]}
				<button
					type="button"
					class="flex w-full items-center justify-between gap-4 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-gray-100 dark:hover:bg-gray-800"
					on:click={() => download(extension)}
				>
					{name} <span class="text-xs text-gray-500">.{extension}</span>
				</button>
			{/each}
		</DropdownMenu>
	</div>
</Dropdown>
