<script lang="ts">
	import { config } from '$lib/stores';
	import { injectCsp } from '$lib/utils/csp';

	export let src: string | null = null;
	export let title = 'Embedded Content';
	export let initialHeight: number | null = null;
	export let iframeClassName = 'w-full rounded-2xl';

	// A model can provide a static preview, never a URL or an interactive
	// document with access to chat messages, the parent origin or its cookies.
	$: isHtml = src?.trimStart().startsWith('<');
</script>

{#if src && isHtml}
	<iframe
		{title}
		class={iframeClassName}
		style:height={initialHeight ? initialHeight + 'px' : undefined}
		srcdoc={injectCsp(src, $config?.ui?.iframe_csp ?? '')}
		sandbox=""
		referrerpolicy="no-referrer"
	></iframe>
{:else if src}
	<span>External embeds are unavailable offline.</span>
{/if}
