<script lang="ts">
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';

	export let status: {
		urls?: string[];
		items?: { link: string; title?: string }[];
		query?: string;
	} = {};
	$: results = Array.isArray(status?.items)
		? status.items.map((item) => item?.title ?? item?.link)
		: Array.isArray(status?.urls)
			? status.urls
			: [];
	let state = false;
</script>

<Collapsible grow={true} className="w-full" buttonClassName="w-full" bind:open={state}>
	<div class="flex items-center gap-2 text-gray-500 transition">
		<slot />
		{#if state}
			<ChevronUp strokeWidth="2.5" className="size-3.5 " />
		{:else}
			<ChevronDown strokeWidth="2.5" className="size-3.5 " />
		{/if}
	</div>

	<div
		class="text-sm border border-gray-50 dark:border-gray-850/30 rounded-xl my-1.5 p-2 w-full"
		slot="content"
	>
		<!-- Keep archived search text readable without opening links or fetching remote icons. -->
		{#if status?.query}
			<div class="flex items-center gap-2 px-3 py-1">
				<Search />
				<div class="line-clamp-1">{status.query}</div>
			</div>
		{/if}
		{#each results as result}
			<div class="flex items-center gap-3 px-3 py-1">
				<img src="/static/favicon.png" alt="" class="size-3.5" />
				<div class="line-clamp-1">{result}</div>
			</div>
		{/each}
	</div>
</Collapsible>
