<script context="module" lang="ts">
	import { marked, type Token } from 'marked';

	import markedExtension from '$lib/utils/marked/extension';
	import markedKatexExtension from '$lib/utils/marked/katex-extension';
	import { disableSingleTilde } from '$lib/utils/marked/strikethrough-extension';
	import { mentionExtension } from '$lib/utils/marked/mention-extension';
	import colonFenceExtension from '$lib/utils/marked/colon-fence-extension';
	import footnoteExtension from '$lib/utils/marked/footnote-extension';
	import citationExtension from '$lib/utils/marked/citation-extension';

	const options = {
		throwOnError: false
	};

	marked.use(markedKatexExtension(options));
	marked.use(markedExtension(options));
	marked.use(citationExtension());
	marked.use(footnoteExtension());
	marked.use(colonFenceExtension(options));
	marked.use(disableSingleTilde);
	marked.use({
		extensions: [
			mentionExtension({ triggerChar: '@' }),
			mentionExtension({ triggerChar: '#' }),
			mentionExtension({ triggerChar: '$' })
		]
	});
</script>

<script lang="ts">
	import { onDestroy } from 'svelte';
	import { replaceTokens, processResponseContent } from '$lib/utils';
	import { user, type Model } from '$lib/stores';

	import MarkdownTokens from './Markdown/MarkdownTokens.svelte';

	export let id = '';
	export let chatId = '';
	export let messageId = '';
	export let content = '';
	export let done = true;
	export let model: Model | null = null;
	export let save = false;
	export let preview = false;
	export let compactPreview = false;

	export let paragraphTag = 'p';
	export let editCodeBlock = true;
	export let topPadding = false;
	export let allowEmbeds = true;

	export let sourceIds: string[] = [];

	export let onSave = (_edit: { raw: string; oldContent: string; newContent: string }) => {};
	export let onUpdate = (
		_token: { lang?: string; raw?: string; text?: string },
		_codeBlockId?: string
	) => {};
	export let onPreview = (_value: string) => {};
	export let onSourceClick = (_id: string | number) => {};
	export let onTaskClick = (_event: unknown) => {};
	export let onToolCallResolved = (_event: unknown) => {};

	let tokens: Token[] = [];
	let pendingUpdate: number | null = null;
	let lastContent = '';
	let lastParsedContent = '';

	const parseTokens = () => {
		if (content === lastContent) return;
		lastContent = content;

		const processed = replaceTokens(processResponseContent(content), model?.name, $user?.name);
		if (processed === lastParsedContent) return;
		lastParsedContent = processed;

		tokens = marked.lexer(processed);
	};

	const cancelPendingUpdate = () => {
		if (pendingUpdate !== null) cancelAnimationFrame(pendingUpdate);
		pendingUpdate = null;
	};

	const updateHandler = (text: string, finished: boolean) => {
		if (!text) {
			cancelPendingUpdate();
			lastContent = lastParsedContent = '';
			tokens = [];
		} else if (finished) {
			cancelPendingUpdate();
			parseTokens();
		} else if (pendingUpdate === null) {
			// Coalesce streaming updates while showing the final result immediately.
			pendingUpdate = requestAnimationFrame(() => {
				pendingUpdate = null;
				parseTokens();
			});
		}
	};

	$: updateHandler(content, done);
	onDestroy(cancelPendingUpdate);
</script>

{#key id}
	<MarkdownTokens
		{tokens}
		{id}
		{chatId}
		{messageId}
		{done}
		{save}
		{preview}
		{compactPreview}
		{paragraphTag}
		{editCodeBlock}
		{sourceIds}
		{topPadding}
		{allowEmbeds}
		{onTaskClick}
		{onSourceClick}
		{onToolCallResolved}
		{onSave}
		{onUpdate}
		{onPreview}
	/>
{/key}
