<script lang="ts">
	import { getContext } from 'svelte';
	import { groupSources, type ChatSource, type LocalCitation } from '$lib/utils/localCitations';

	import CitationModal from './Citations/CitationModal.svelte';

	const i18n = getContext('i18n');

	export let id = '';
	export let sources: ChatSource[] = [];

	let showCitations = false;
	let showCitationModal = false;
	let selectedCitation: LocalCitation | null = null;

	export const showSourceModal = (sourceId: string | number) => {
		const index = Number(String(sourceId).split('#')[0]) - 1;
		if (citations[index]) {
			selectedCitation = citations[index];
			showCitationModal = true;
		}
	};

	$: citations = groupSources(sources);
	$: distances = citations.flatMap((c) =>
		c.documents.flatMap((doc) => (doc.distance === undefined ? [] : [doc.distance]))
	);
	$: inRange = distances.filter((d) => d >= -1 && d <= 1).length;
	$: showPercentage = inRange === distances.length;
	$: showRelevance =
		distances.length > 0 &&
		!(distances.length > 1 && (inRange === 1 || inRange === distances.length - 1));

	const decodeString = (str: string) => {
		try {
			return decodeURIComponent(str);
		} catch (e) {
			return str;
		}
	};
</script>

<CitationModal
	bind:show={showCitationModal}
	citation={selectedCitation}
	{showPercentage}
	{showRelevance}
/>

{#if citations.length > 0}
	{@const urlCitations = citations.filter((c) => /^https?:\/\//i.test(c.name))}
	<div class=" py-1 -mx-0.5 w-full flex gap-1 items-center flex-wrap">
		<button
			class="text-xs font-normal text-gray-600 dark:text-gray-300 px-3.5 h-8 rounded-full hover:bg-gray-100 dark:hover:bg-gray-800 transition flex items-center gap-1 border border-gray-50 dark:border-gray-850/30"
			aria-label={citations.length === 1
				? $i18n.t('Toggle 1 source')
				: $i18n.t('Toggle {{COUNT}} sources', { COUNT: citations.length })}
			aria-expanded={showCitations}
			on:click={() => {
				showCitations = !showCitations;
			}}
		>
			{#if urlCitations.length > 0}
				<div class="flex -space-x-1 items-center">
					<!-- LICENSE covers this Open WebUI fallback logo.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					<img
						src="/static/favicon.png"
						alt=""
						class="size-4 rounded-full shrink-0 border border-white dark:border-gray-850 bg-white dark:bg-gray-900"
					/>
				</div>
			{/if}
			<div>
				{#if citations.length === 1}
					{$i18n.t('1 Source')}
				{:else}
					{$i18n.t('{{COUNT}} Sources', {
						COUNT: citations.length
					})}
				{/if}
			</div>
		</button>
	</div>
{/if}

{#if showCitations}
	<div class="py-1.5">
		<div class="text-xs gap-2 flex flex-col">
			{#each citations as citation, idx}
				<button
					id={`source-${id}-${idx + 1}`}
					aria-label={$i18n.t('View source: {{name}}', {
						name: decodeString(citation.name)
					})}
					class="no-toggle outline-hidden flex dark:text-gray-300 bg-transparent text-gray-600 rounded-xl gap-1.5 items-center"
					on:click={() => {
						showCitationModal = true;
						selectedCitation = citation;
					}}
				>
					<div class=" font-normal bg-gray-50 dark:bg-gray-850 rounded-md px-1">
						{idx + 1}
					</div>
					<div
						class="flex-1 truncate hover:text-black dark:text-white/60 dark:hover:text-white transition text-left"
					>
						{decodeString(citation.name)}
					</div>
				</button>
			{/each}
		</div>
	</div>
{/if}
