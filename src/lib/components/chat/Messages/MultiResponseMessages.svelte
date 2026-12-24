<script lang="ts">
	import { onMount, tick, getContext } from 'svelte';
	import { mobile, models, settings } from '$lib/stores';
	import {
		lastDescendant,
		replyGroups,
		type ReplyGroup,
		type ChatHistory
	} from '$lib/utils/chatHistory';

	import ResponseMessage from './ResponseMessage.svelte';
	import { getOutputText } from './structuredOutput';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Merge from '$lib/components/icons/Merge.svelte';

	import Markdown from './Markdown.svelte';
	import Name from './Name.svelte';
	import Skeleton from './Skeleton.svelte';
	import { formatMessageTimestamp, formatMessageTimestampFull } from '$lib/utils';
	const i18n = getContext('i18n');

	export let chatId: string;
	export let history: ChatHistory;
	export let messageId: string;
	export let selectedModels: string[] = [];
	export let isLastMessage: boolean;
	export let readOnly = false;
	export let allowDelete = true;
	export let compactPreview = false;
	export let editCodeBlock = true;

	export let setInputText: Function = () => {};
	export let updateChat: Function;
	export let editMessage: Function;
	export let saveMessage: Function;

	export let submitMessage: Function;
	export let deleteMessage: Function;

	export let continueResponse: Function;
	export let regenerateResponse: Function;
	export let mergeResponses: Function;

	export let addMessages: Function;
	export let onToolCallResolved = (_event: unknown) => {};
	export let forkHandler: Function | null = null;

	export let triggerScroll: Function;

	export let topPadding = false;
	export let onInsertToNote: ((content: string) => void) | null = null;

	$: message = history.messages[messageId];
	$: parent = message?.parentId ? history.messages[message.parentId] : null;
	$: groups = replyGroups(history, messageId);
	$: selected = groups.find((group) => group.selectedId === messageId) ?? groups[0];
	$: showTabs = $settings?.displayMultiModelResponsesInTabs ?? $mobile;
	$: ready = groups.length > 1 && groups.every((group) => history.messages[group.selectedId]?.done);

	const selectVersion = async (id: string, persist = false) => {
		if (id === messageId) return;
		const leaf = lastDescendant(history, id);
		if (!leaf) return;
		history.currentId = leaf;
		if (persist && !readOnly) {
			await tick();
			await updateChat();
			triggerScroll();
		}
	};

	const gotoMessage = (group: ReplyGroup, position: number) => {
		if (!Number.isInteger(position)) return;
		const id = group.messageIds[Math.max(0, Math.min(position, group.messageIds.length - 1))];
		if (id) return selectVersion(id, true);
	};

	const mergeResponsesHandler = () => {
		if (!ready || readOnly) return;
		const responses = groups.map(({ selectedId }) => {
			const response = history.messages[selectedId];
			return getOutputText(response?.output) || response?.content || '';
		});
		mergeResponses(messageId, responses, chatId);
	};

	onMount(() => {
		if ($settings?.scrollOnBranchChange ?? true) {
			document.getElementById(`message-${messageId}`)?.scrollIntoView({ block: 'start' });
		}
	});
</script>

{#if parent && message}
	<div>
		{#if showTabs && !compactPreview}
			<div
				class="flex gap-2 overflow-x-auto w-full mb-4.5 border-b border-gray-200 dark:border-gray-850 text-sm"
			>
				{#each groups as group (group.index)}
					{@const model = $models.find((m) => m.id === group.model)}
					<button
						type="button"
						aria-pressed={selected === group}
						class="min-w-fit pb-1.5 px-2.5 transition border-b-2 {selected === group
							? 'dark:border-gray-300'
							: 'opacity-60 border-transparent'}"
						on:click={() => selectVersion(group.selectedId)}
					>
						{model?.name ?? group.model}
					</button>
				{/each}
			</div>
		{/if}
		<div
			class="flex snap-x snap-mandatory overflow-x-auto scrollbar-hidden"
			id="responses-container-{chatId}-{parent.id}"
		>
			{#each groups as group (group.index)}
				{#if !showTabs || group === selected}
					<div
						class="snap-center w-full max-w-full transition-all {compactPreview || showTabs
							? ''
							: 'm-1 border p-5 rounded-2xl ' +
								($mobile ? 'min-w-full ' : 'min-w-80 ') +
								(selected === group
									? 'bg-gray-50 dark:bg-gray-850 border-gray-100 dark:border-gray-800 border-2'
									: 'border-gray-100/30 dark:border-gray-850/30 border-dashed')}"
					>
						{#if !showTabs && !compactPreview}
							<button
								type="button"
								class="mb-3 text-xs text-gray-600 dark:text-gray-300 hover:underline"
								aria-pressed={selected === group}
								aria-label={$i18n.t('Use response from {{model}}', { model: group.model })}
								on:click={() => selectVersion(group.selectedId)}
							>
								{selected === group ? $i18n.t('Selected') : $i18n.t('Use this response')}
							</button>
						{/if}
						{#key group.selectedId}
							<ResponseMessage
								{chatId}
								{history}
								messageId={group.selectedId}
								{selectedModels}
								{isLastMessage}
								siblings={group.messageIds}
								gotoMessage={(_message: unknown, idx: number) => gotoMessage(group, idx)}
								showPreviousMessage={() => gotoMessage(group, group.position - 1)}
								showNextMessage={() => gotoMessage(group, group.position + 1)}
								{setInputText}
								{updateChat}
								{editMessage}
								{saveMessage}
								{deleteMessage}
								{submitMessage}
								{continueResponse}
								{regenerateResponse}
								{addMessages}
								{onToolCallResolved}
								{forkHandler}
								{readOnly}
								{compactPreview}
								{editCodeBlock}
								{allowDelete}
								{topPadding}
								{onInsertToNote}
							/>
						{/key}
					</div>
				{/if}
			{/each}
		</div>
		{#if !compactPreview && !readOnly}
			{#if ready}
				<div class="flex justify-end">
					<div class="w-full">
						{#if message.merged?.status}
							{@const merged = message.merged}

							<div class="w-full rounded-xl pl-5 pr-2 py-2 mt-2">
								<Name>
									{$i18n.t('Merged Response')}
								</Name>

								<div class="mt-1 w-full min-w-full">
									{#if (merged.content ?? '') === ''}
										<Skeleton />
									{:else}
										<div class="markdown-prose">
											<Markdown id={`merged`} content={merged.content ?? ''} />
										</div>
									{/if}
								</div>

								{#if merged.timestamp}
									<div
										class="mt-0.5 flex justify-start whitespace-nowrap text-gray-600 dark:text-gray-500"
									>
										<Tooltip
											className="flex self-center"
											content={formatMessageTimestampFull(merged.timestamp * 1000)}
											placement="bottom"
										>
											<time
												datetime={new Date(merged.timestamp * 1000).toISOString()}
												class="hover-reveal ml-1 shrink-0 whitespace-nowrap text-[0.6875rem] tabular-nums text-gray-400 dark:text-gray-600 select-none"
											>
												{formatMessageTimestamp(merged.timestamp * 1000)}
											</time>
										</Tooltip>
									</div>
								{/if}
							</div>
						{/if}
					</div>

					{#if isLastMessage}
						<div class=" shrink-0 text-gray-600 dark:text-gray-500 mt-1">
							<Tooltip content={$i18n.t('Merge Responses')} placement="bottom">
								<button
									type="button"
									id="merge-response-button"
									aria-label={$i18n.t('Merge Responses')}
									class="p-1 hover:bg-black/5 dark:hover:bg-white/5 rounded-lg dark:hover:text-white hover:text-black transition"
									on:click={() => {
										mergeResponsesHandler();
									}}
								>
									<Merge className=" size-5 " />
								</button>
							</Tooltip>
						</div>
					{/if}
				</div>
			{/if}
		{/if}
	</div>
{/if}
