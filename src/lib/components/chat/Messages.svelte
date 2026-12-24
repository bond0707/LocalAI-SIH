<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { settings, user as _user, temporaryChatEnabled, type Model } from '$lib/stores';
	import { refreshChatList } from '$lib/stores/chatList';
	import { tick, getContext, onDestroy } from 'svelte';

	import { toast } from 'svelte-sonner';
	import { deleteChatMessageById, updateChatById } from '$lib/apis/chats';
	import {
		childIds,
		createMessagesList,
		lastDescendant,
		type ChatMessage,
		type ChatHistory
	} from '$lib/utils/chatHistory';

	import Message from './Messages/Message.svelte';
	import Loader from '../common/Loader.svelte';
	import Spinner from '../common/Spinner.svelte';

	import ChatPlaceholder from './ChatPlaceholder.svelte';

	const i18n = getContext('i18n');

	export let className = 'h-full flex pt-18';

	export let chatId = '';
	export let user = $_user;

	export let prompt;
	export let history: ChatHistory = { currentId: null, messages: {} };
	export let selectedModels: string[] = [];
	export let atSelectedModel: Model | undefined = undefined;

	let messages: ChatMessage[] = [];

	export let setInputText: Function = () => {};

	export let sendMessage: Function;
	export let continueResponse: Function;
	export let regenerateResponse: Function;
	export let mergeResponses: Function;

	export let showMessage: Function = () => {};
	export let submitMessage: Function = () => {};
	export let addMessages: Function = () => {};
	export let onToolCallResolved = (_event: unknown) => {};
	export let forkHandler: Function | null = null;

	export let readOnly = false;
	export let allowDelete = true;
	export let compactPreview = false;
	export let editCodeBlock = true;

	export let topPadding = false;
	export let bottomPadding = false;
	export let autoScroll = false;
	export let messagesContainerId = 'messages-container';

	export let onSelect = (_event: { type: string; data: string }) => {};
	export let onInsertToNote: ((content: string) => void) | null = null;

	export let messagesCount: number | null = 8;
	let messagesLoading = false;

	const getMessagesContainer = () => document.getElementById(messagesContainerId);

	const cancelRebuild = () => {
		if (pendingRebuild !== null) cancelAnimationFrame(pendingRebuild);
		pendingRebuild = null;
	};
	onDestroy(cancelRebuild);

	const loadMoreMessages = async () => {
		if (messagesCount === null || messagesLoading) return;
		const element = getMessagesContainer();
		const previousScrollHeight = element?.scrollHeight ?? 0;

		messagesLoading = true;
		messagesCount += 8;

		buildMessages();

		await tick();

		if (element) {
			element.scrollTop += element.scrollHeight - previousScrollHeight;
		}

		messagesLoading = false;
	};

	let pendingRebuild: number | null = null;
	let lastCurrentId: string | null = null;
	const buildMessages = () => {
		messages = createMessagesList(history, history.currentId, messagesCount);
	};

	const handleHistoryChange = (next: ChatHistory) => {
		// Changing the selected reply is immediate. Coalesce streaming text changes.
		if (!next.currentId || next.currentId !== lastCurrentId) {
			lastCurrentId = next.currentId;
			cancelRebuild();
			buildMessages();
		} else if (pendingRebuild === null) {
			pendingRebuild = requestAnimationFrame(() => {
				pendingRebuild = null;
				buildMessages();
			});
		}
	};

	$: handleHistoryChange(history);
	$: previousId = messages[0]?.parentId;
	$: canLoadMore =
		messagesCount !== null &&
		previousId &&
		history.messages[previousId] &&
		!messages.some((message) => message.id === previousId);

	$: if (autoScroll && bottomPadding) {
		(async () => {
			await tick();
			scrollToBottom();
		})();
	}

	const scrollToBottom = () => {
		const element = getMessagesContainer();
		if (element) {
			element.scrollTop = element.scrollHeight;

			// Follow-up scroll to account for content-visibility: auto re-layouts
			requestAnimationFrame(() => {
				if (element) {
					element.scrollTop = element.scrollHeight;
				}
			});
		}
	};

	export const scrollToTop = async () => {
		messagesCount = null;
		buildMessages();
		await tick();

		const element = getMessagesContainer();
		if (!element) return;

		element.scrollTo({ top: 0, behavior: 'smooth' });
		requestAnimationFrame(() => {
			element.scrollTo({ top: 0, behavior: 'smooth' });
			requestAnimationFrame(() => {
				element.scrollTo({ top: 0, behavior: 'smooth' });
			});
		});
	};

	const updateChat = async () => {
		if ($temporaryChatEnabled || readOnly || !chatId) return;
		const savedId = chatId;
		const snapshot = history;
		const sent = new Map(Object.values(snapshot.messages).map((m) => [m.id, m.content]));
		const res = await updateChatById(localStorage.token, savedId, {
			history: snapshot,
			messages: createMessagesList(snapshot, snapshot.currentId)
		});
		// A later edit, a streamed token, or a chat switch can complete before the save.
		if (savedId !== chatId || history !== snapshot) return;
		const saved: ChatHistory | undefined = res?.chat?.history;
		if (saved?.messages) {
			for (const [id, message] of Object.entries(saved.messages)) {
				const local = history.messages[id];
				if (typeof message?.content === 'string' && local && local.content === sent.get(id)) {
					local.content = message.content;
				}
			}
			history = history;
		}
		await refreshChatList(localStorage.token);
	};

	const gotoMessage = async (message: ChatMessage, idx: number) => {
		const siblings = childIds(history, message.parentId);
		if (!Number.isInteger(idx) || siblings.length === 0) return;
		const target = siblings[Math.max(0, Math.min(idx, siblings.length - 1))];
		if (target === message.id) return;
		const leaf = lastDescendant(history, target);
		if (!leaf) return;
		history.currentId = leaf;
		await tick();
		if ($settings?.scrollOnBranchChange ?? true) {
			const element = getMessagesContainer();
			autoScroll =
				!!element && element.scrollHeight - element.scrollTop <= element.clientHeight + 50;
			scrollToBottom();
		}
	};

	const stepMessage = (message: ChatMessage, by: number) => {
		const idx = childIds(history, message.parentId).indexOf(message.id);
		if (idx !== -1) return gotoMessage(message, idx + by);
	};
	const showPreviousMessage = (message: ChatMessage) => stepMessage(message, -1);
	const showNextMessage = (message: ChatMessage) => stepMessage(message, 1);

	const editMessage = async (
		messageId: string,
		{ content, files, output }: Partial<Pick<ChatMessage, 'content' | 'files' | 'output'>>,
		submit = true
	) => {
		if (readOnly || !history.messages[messageId]) return;
		if (submit && history.messages[messageId].role === 'user' && !selectedModels.some(Boolean)) {
			toast.error($i18n.t('Model not selected'));
			return;
		}
		if (history.messages[messageId].role === 'user') {
			if (content === undefined) return;
			if (submit) {
				// New user message
				let userPrompt = content;
				let userMessageId = uuidv4();

				let userMessage = {
					id: userMessageId,
					parentId: history.messages[messageId].parentId,
					childrenIds: [],
					role: 'user',
					content: userPrompt,
					...(files && { files: files }),
					models: selectedModels,
					timestamp: Math.floor(Date.now() / 1000) // Unix epoch
				};

				let messageParentId = history.messages[messageId].parentId;

				if (messageParentId !== null) {
					history.messages[messageParentId].childrenIds = [
						...history.messages[messageParentId].childrenIds,
						userMessageId
					];
				}

				history.messages[userMessageId] = userMessage;
				history.currentId = userMessageId;

				await tick();
				await sendMessage(history, userMessageId);
			} else {
				// Edit user message
				history.messages[messageId].content = content;
				history.messages[messageId].files = files;
				await updateChat();
			}
		} else {
			if (submit) {
				// New response message (Save As Copy)
				const responseMessageId = uuidv4();
				const message = history.messages[messageId];
				const parentId = message.parentId;

				const responseMessage = {
					...message,
					id: responseMessageId,
					parentId: parentId,
					childrenIds: [],
					files: undefined,
					content: output !== undefined ? '' : (content ?? message.content),
					...(output !== undefined ? { output } : {}),
					timestamp: Math.floor(Date.now() / 1000) // Unix epoch
				};

				history.messages[responseMessageId] = responseMessage;
				history.currentId = responseMessageId;

				// Append messageId to childrenIds of parent message
				if (parentId !== null) {
					history.messages[parentId].childrenIds = [
						...history.messages[parentId].childrenIds,
						responseMessageId
					];
				}

				await updateChat();
			} else {
				// Edit response message
				if (content !== undefined) {
					history.messages[messageId].originalContent = history.messages[messageId].content;
					history.messages[messageId].content = content;
				}
				if (output !== undefined) {
					history.messages[messageId].output = output;
					history.messages[messageId].content = '';
				}
				await updateChat();
			}
		}
	};

	const saveMessage = async (messageId: string, message: ChatMessage) => {
		if (!history.messages?.[messageId]) {
			return;
		}

		history.messages[messageId] = message;
		await updateChat();
	};

	const deleteMessage = async (messageId: string) => {
		if (readOnly || !history.messages[messageId]) return;
		const activeChatId = chatId;
		const snapshot = history;
		const messageToDelete = history.messages[messageId];
		const parentMessageId = messageToDelete.parentId;
		const childMessageIds = messageToDelete.childrenIds ?? [];

		// Collect all grandchildren
		const grandchildrenIds = childMessageIds.flatMap(
			(childId) => history.messages[childId]?.childrenIds ?? []
		);

		// Update parent's children
		if (parentMessageId && history.messages[parentMessageId]) {
			history.messages[parentMessageId].childrenIds = [
				...history.messages[parentMessageId].childrenIds.filter((id) => id !== messageId),
				...grandchildrenIds
			];
		}

		// Update grandchildren's parent
		grandchildrenIds.forEach((grandchildId) => {
			if (history.messages[grandchildId]) {
				history.messages[grandchildId].parentId = parentMessageId;
			}
		});

		// Delete the message and its children
		[messageId, ...childMessageIds].forEach((id) => {
			delete history.messages[id];
		});

		history.currentId = lastDescendant(history, parentMessageId);
		history = history;

		if (!$temporaryChatEnabled) {
			const res = await deleteChatMessageById(localStorage.token, chatId, messageId);
			if (chatId !== activeChatId || history !== snapshot) return;
			if (res?.chat?.history) {
				history = res.chat.history;
			}

			await refreshChatList(localStorage.token);
		}
	};

	const triggerScroll = () => {
		if (autoScroll) {
			const element = getMessagesContainer();
			if (element) {
				autoScroll = element.scrollHeight - element.scrollTop <= element.clientHeight + 50;
				setTimeout(() => {
					scrollToBottom();
				}, 100);
			}
		}
	};
</script>

<div class={className}>
	{#if Object.keys(history?.messages ?? {}).length == 0}
		<ChatPlaceholder modelIds={selectedModels} {atSelectedModel} {onSelect} />
	{:else}
		<div class="w-full pt-2">
			{#key chatId}
				<section class="w-full" aria-labelledby="chat-conversation">
					<h2 class="sr-only" id="chat-conversation">{$i18n.t('Chat Conversation')}</h2>
					{#if canLoadMore}
						<Loader on:visible={loadMoreMessages}>
							<div class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2">
								<Spinner className=" size-4" />
								<div class=" ">{$i18n.t('Loading...')}</div>
							</div>
						</Loader>
					{/if}
					<ul role="log" aria-live="polite" aria-relevant="additions" aria-atomic="false">
						{#each messages as message, messageIdx (message.id)}
							<Message
								{chatId}
								bind:history
								{selectedModels}
								messageId={message.id}
								idx={messageIdx}
								{user}
								{setInputText}
								{gotoMessage}
								{showPreviousMessage}
								{showNextMessage}
								{updateChat}
								{editMessage}
								{deleteMessage}
								{saveMessage}
								{submitMessage}
								{regenerateResponse}
								{continueResponse}
								{mergeResponses}
								{addMessages}
								{onToolCallResolved}
								{forkHandler}
								{allowDelete}
								{triggerScroll}
								{readOnly}
								{compactPreview}
								{editCodeBlock}
								{topPadding}
								{onInsertToNote}
							/>
						{/each}
					</ul>
				</section>
				<div class="pb-18" />
				{#if bottomPadding}
					<div class="  pb-6" />
				{/if}
			{/key}
		</div>
	{/if}
</div>
