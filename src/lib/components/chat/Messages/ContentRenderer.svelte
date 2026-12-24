<script lang="ts">
	import type { Model } from '$lib/stores';
	import { groupSources, type ChatSource } from '$lib/utils/localCitations';
	import type { OutputItem } from './structuredOutput';
	import { onDestroy, onMount, tick, getContext } from 'svelte';
	const i18n = getContext('i18n');

	import Markdown from './Markdown.svelte';
	import StructuredOutputRenderer from './StructuredOutputRenderer.svelte';
	import {
		artifactCode,
		chatId as currentChatId,
		mobile,
		settings,
		showArtifacts,
		showControls,
		showEmbeds
	} from '$lib/stores';
	import FloatingButtons from '../ContentRenderer/FloatingButtons.svelte';
	import { replaceOutsideCode } from '$lib/utils';

	/**
	 * Extracts all top-level <details>...</details> blocks from content,
	 * handling nested <details> via depth tracking.
	 * Returns { detailsContent, plainContent }.
	 */
	const extractDetailsBlocks = (text: string) => {
		const blocks = [];
		let remaining = text;
		let result = '';
		const openTag = '<details';
		const closeTag = '</details>';

		while (true) {
			const start = remaining.indexOf(openTag);
			if (start === -1) {
				result += remaining;
				break;
			}

			result += remaining.slice(0, start);

			// Find matching closing tag with depth tracking
			let depth = 1;
			let idx = start + openTag.length;
			while (depth > 0 && idx < remaining.length) {
				if (remaining.startsWith(openTag, idx)) {
					depth++;
				} else if (remaining.startsWith(closeTag, idx)) {
					depth--;
				}
				if (depth > 0) idx++;
			}

			if (depth === 0) {
				const end = idx + closeTag.length;
				blocks.push(remaining.slice(start, end));
				remaining = remaining.slice(end);
			} else {
				// Unmatched opening tag, treat as plain text
				result += remaining.slice(start);
				remaining = '';
				break;
			}
		}

		return {
			detailsContent: blocks.join('\n'),
			plainContent: result.trim()
		};
	};

	export let id: string;
	export let chatId = '';
	export let content = '';
	export let output: OutputItem[] = [];
	export let messageId: string;
	export let done = true;
	export let model: Model | null = null;
	export let sources: ChatSource[] = [];

	export let save = false;
	export let preview = false;
	export let compactPreview = false;
	export let floatingButtons = true;

	export let editCodeBlock = true;
	export let topPadding = false;

	export let onSave = (e: { raw: string; oldContent: string; newContent: string }) => {};
	export let onSourceClick = (e: string | number) => {};
	export let onTaskClick = (e: unknown) => {};
	export let onToolCallResolved = (e: unknown) => {};
	export let onSetInputText = (text: string) => {};

	let contentContainerElement: HTMLDivElement;
	let floatingButtonsElement: FloatingButtons | undefined;

	// Use the same grouping and order as the source modal.
	$: sourceIds =
		model?.info?.meta?.capabilities?.citations === false
			? []
			: groupSources(sources).map((source) => source.name);

	const formatMessageContent = (messageContent: string) =>
		model?.info?.meta?.capabilities?.citations == false
			? replaceOutsideCode(messageContent, (segment) =>
					segment.replace(/\s*(\[(?:\d+(?:#[^,\]\s]+)?(?:,\s*\d+(?:#[^,\]\s]+)?)*)\])+/g, '')
				)
			: messageContent;

	let autoOpenedArtifactIds = new Set();

	const hasClosingCodeFence = (raw = '') => /(?:^|\n)```[ \t]*$/.test(raw.trimEnd());

	const markdownUpdateHandler = async (
		token: { lang?: string; raw?: string; text?: string },
		codeBlockId = ''
	) => {
		const { lang = '', raw = '', text: code = '' } = token;
		const normalizedLang = lang.toLowerCase();
		const isArtifact =
			['html', 'svg'].includes(normalizedLang) ||
			(normalizedLang === 'xml' && code.toLowerCase().includes('<svg'));
		const artifactId = codeBlockId || `${normalizedLang}:${raw}`;

		if (
			($settings?.detectArtifacts ?? true) &&
			!compactPreview &&
			isArtifact &&
			hasClosingCodeFence(raw) &&
			!autoOpenedArtifactIds.has(artifactId) &&
			!$mobile &&
			$currentChatId
		) {
			autoOpenedArtifactIds.add(artifactId);
			await tick();
			showArtifacts.set(true);
			showControls.set(true);
		}
	};

	const previewHandler = async (value: string) => {
		artifactCode.set(value);
		await showControls.set(true);
		await showArtifacts.set(true);
		await showEmbeds.set(false);
	};

	const updateButtonPosition = (event: MouseEvent) => {
		const target = event.target;
		if (!(target instanceof Node)) return;
		const buttonsContainerElement = document.getElementById(`floating-buttons-${id}`);
		if (!contentContainerElement?.contains(target) && !buttonsContainerElement?.contains(target)) {
			closeFloatingButtons();
			return;
		}

		setTimeout(async () => {
			await tick();

			if (!contentContainerElement?.contains(target)) return;

			let selection = window.getSelection();

			if (selection && selection.rangeCount > 0 && selection.toString().trim().length > 0) {
				const range = selection.getRangeAt(0);
				const rect = range.getBoundingClientRect();

				const parentRect = contentContainerElement.getBoundingClientRect();

				// Adjust based on parent rect
				const top = rect.bottom - parentRect.top;
				const left = rect.left - parentRect.left;

				if (buttonsContainerElement) {
					buttonsContainerElement.style.display = 'block';

					// Calculate space available on the right
					const spaceOnRight = parentRect.width - left;
					let halfScreenWidth = $mobile ? window.innerWidth / 2 : window.innerWidth / 3;

					if (spaceOnRight < halfScreenWidth) {
						const right = parentRect.right - rect.right;
						buttonsContainerElement.style.right = `${right}px`;
						buttonsContainerElement.style.left = 'auto'; // Reset left
					} else {
						// Enough space, position using 'left'
						buttonsContainerElement.style.left = `${left}px`;
						buttonsContainerElement.style.right = 'auto'; // Reset right
					}
					buttonsContainerElement.style.top = `${top + 5}px`; // +5 to add some spacing
				}
			} else {
				closeFloatingButtons();
			}
		}, 0);
	};

	const closeFloatingButtons = () => {
		const buttonsContainerElement = document.getElementById(`floating-buttons-${id}`);
		if (buttonsContainerElement) {
			buttonsContainerElement.style.display = 'none';
		}

		if (floatingButtonsElement) {
			// check if closeHandler is defined

			if (typeof floatingButtonsElement?.closeHandler === 'function') {
				// call the closeHandler function
				floatingButtonsElement?.closeHandler();
			}
		}
	};

	const keydownHandler = (e: KeyboardEvent) => {
		if (e.key === 'Escape') {
			closeFloatingButtons();
		}
	};

	// Reactive listener attachment: re-attaches when floatingButtons
	// transitions from false → true (e.g. when message.done flips).
	let listenersAttached = false;

	function attachListeners() {
		if (!listenersAttached && contentContainerElement) {
			contentContainerElement.addEventListener('mouseup', updateButtonPosition);
			document.addEventListener('mouseup', updateButtonPosition);
			document.addEventListener('keydown', keydownHandler);
			listenersAttached = true;
		}
	}

	function detachListeners() {
		if (listenersAttached) {
			contentContainerElement?.removeEventListener('mouseup', updateButtonPosition);
			document.removeEventListener('mouseup', updateButtonPosition);
			document.removeEventListener('keydown', keydownHandler);
			listenersAttached = false;
		}
	}

	$: if (floatingButtons && contentContainerElement) {
		attachListeners();
	} else {
		detachListeners();
	}

	onDestroy(() => {
		detachListeners();
	});
</script>

<div bind:this={contentContainerElement}>
	{#if output?.length}
		<StructuredOutputRenderer
			{id}
			{chatId}
			{messageId}
			{output}
			{model}
			{save}
			{preview}
			{compactPreview}
			{done}
			{editCodeBlock}
			{topPadding}
			{sourceIds}
			renderMarkdown={$settings?.renderMarkdownInAssistantMessages ?? true}
			{formatMessageContent}
			{onSourceClick}
			{onTaskClick}
			{onToolCallResolved}
			{onSave}
			onUpdate={markdownUpdateHandler}
			onPreview={previewHandler}
		/>
	{:else if $settings?.renderMarkdownInAssistantMessages ?? true}
		<div class="markdown-prose">
			<Markdown
				{id}
				{chatId}
				{messageId}
				content={formatMessageContent(content)}
				{model}
				{save}
				{preview}
				{compactPreview}
				{done}
				{editCodeBlock}
				{topPadding}
				{sourceIds}
				{onSourceClick}
				{onTaskClick}
				{onToolCallResolved}
				{onSave}
				onUpdate={markdownUpdateHandler}
				onPreview={previewHandler}
			/>
		</div>
	{:else}
		{@const extracted = extractDetailsBlocks(content)}

		{#if extracted.detailsContent}
			<!-- Render structural blocks (tool calls, reasoning, etc.) through Markdown -->
			<div class="markdown-prose">
				<Markdown
					{id}
					{chatId}
					{messageId}
					content={extracted.detailsContent}
					{save}
					{preview}
					{compactPreview}
					{done}
					{onToolCallResolved}
				/>
			</div>
		{/if}
		{#if extracted.plainContent}
			<div class="whitespace-pre-wrap text-[0.9375rem]">{extracted.plainContent}</div>
		{/if}
	{/if}
</div>

{#if floatingButtons}
	<FloatingButtons
		bind:this={floatingButtonsElement}
		{id}
		actions={$settings?.floatingActionButtons ?? []}
		onSetInputText={(text) => {
			onSetInputText(text);
			closeFloatingButtons();
		}}
	/>
{/if}
