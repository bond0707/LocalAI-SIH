<script lang="ts">
	import { getContext } from 'svelte';

	const i18n = getContext('i18n');

	export let id: string | number;
	export let title: string;
	export let number: number;
	export let onClick: (id: string | number) => void;
</script>

<button
	type="button"
	aria-label={$i18n.t('View source: {{title}}', { title: number + ' · ' + title })}
	class="text-[0.625rem] max-w-full w-fit translate-y-[2px] px-2 py-0.5 dark:bg-white/5 dark:text-white/80 dark:hover:text-white bg-gray-50 text-black/80 hover:text-black transition rounded-xl"
	on:click={() => onClick(id)}
>
	<span class="block truncate max-w-44" {title}>{number} · {title}</span>
</button>
