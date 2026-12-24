<script lang="ts">
	import { getContext } from 'svelte';
	import { Popover } from 'bits-ui';
	import type { Tokens } from 'marked';
	import { decodeString } from '$lib/utils';
	import Source from './Source.svelte';

	export let token: Tokens.Generic;
	export let sourceIds: string[] = [];
	export let onClick = (_id: string | number) => {};

	const i18n = getContext('i18n');
	let open = false;

	function sourceName(value: string) {
		const title = decodeString(value);
		if (/^https?:\/\//i.test(title)) {
			try {
				return new URL(title).host.replace(/^www\./i, '');
			} catch {
				return title;
			}
		}
		return title;
	}

	$: ids = Array.isArray(token.ids) ? token.ids : [];
	$: valid =
		ids.length > 0 &&
		ids.every(
			(id: number) =>
				Number.isSafeInteger(id) && id >= 1 && id <= sourceIds.length && !!sourceIds[id - 1]
		);
	$: sources = valid
		? ids.map((id: number, index: number) => ({
				id: token.citationIdentifiers?.[index] ?? id,
				number: id,
				title: sourceName(sourceIds[id - 1])
			}))
		: [];

	function select(id: string | number) {
		open = false;
		onClick(id);
	}
</script>

{#if !sources.length}
	<span>{token.raw}</span>
{:else if sources.length === 1}
	<Source {...sources[0]} {onClick} />
{:else}
	<Popover.Root bind:open>
		<Popover.Trigger
			aria-label={$i18n.t('Toggle {{COUNT}} sources', { COUNT: sources.length })}
			class="text-[0.625rem] inline-flex max-w-full items-center gap-1 translate-y-[2px] px-2 py-0.5 dark:bg-white/5 dark:text-white/80 dark:hover:text-white bg-gray-50 text-black/80 hover:text-black transition rounded-xl"
		>
			<span class="max-w-44 truncate">{sources[0].title}</span>
			<span class="dark:text-white/50 text-black/50">+{sources.length - 1}</span>
		</Popover.Trigger>
		<Popover.Portal>
			<Popover.Content
				role="dialog"
				aria-label={$i18n.t('Sources')}
				class="z-[999] max-h-64 overflow-y-auto rounded-xl bg-gray-50 p-1 shadow-lg dark:bg-gray-850"
				align="start"
				sideOffset={6}
			>
				{#each sources as source}
					<div><Source {...source} onClick={select} /></div>
				{/each}
			</Popover.Content>
		</Popover.Portal>
	</Popover.Root>
{/if}
