import type { OutputItem } from '../components/chat/Messages/structuredOutput';
import type { ChatSource } from './localCitations';

export type MessageFile = {
	type: string;
	id?: string;
	url?: string;
	content_type?: string;
	name?: string;
	size?: number;
	status?: string;
	itemId?: string;
};

export type ChatMessage = {
	id: string;
	parentId: string | null;
	childrenIds: string[];
	role: string;
	content: string;
	timestamp?: number;
	done?: boolean;
	model?: string;
	modelName?: string;
	selectedModelId?: string;
	modelIdx?: number;
	models?: string[];
	files?: MessageFile[];
	output?: OutputItem[];
	sources?: ChatSource[];
	originalContent?: string;
	info?: Record<string, unknown>;
	meta?: Record<string, unknown>;
	statusHistory?: { done?: boolean; action?: string; description?: string; hidden?: boolean }[];
	error?: boolean | { content?: string };
	embeds?: string[];
	followUps?: string[];
	favorite?: boolean;
	code_executions?: { id: string }[];
	merged?: { status?: boolean | string; content?: string; timestamp?: number };
};

export type ChatHistory = {
	currentId: string | null;
	messages: Record<string, ChatMessage>;
};

function readMessage(history: ChatHistory, id: string | null | undefined) {
	return id && Object.hasOwn(history.messages, id) ? history.messages[id] : undefined;
}

/** The viewport may load one page. Send and save the full selected branch. */
export function createMessagesList(
	history: ChatHistory,
	messageId: string | null | undefined,
	limit: number | null = null
): ChatMessage[] {
	const branch: ChatMessage[] = [];
	const visited = new Set<string>();
	let message = readMessage(history, messageId);
	while (message && !visited.has(message.id) && (limit === null || branch.length < limit)) {
		visited.add(message.id);
		branch.push(message);
		message = readMessage(history, message.parentId);
	}
	return branch.reverse();
}

export function childIds(history: ChatHistory, parentId: string | null): string[] {
	if (parentId === null) {
		return Object.values(history.messages)
			.filter((message) => message?.parentId === null)
			.map((message) => message.id);
	}
	const ids = readMessage(history, parentId)?.childrenIds;
	if (!Array.isArray(ids)) return [];
	return ids.filter((id) => readMessage(history, id)?.parentId === parentId);
}

/** Follow the newest valid child, stopping at incomplete or circular saved links. */
export function lastDescendant(history: ChatHistory, startId: string | null): string | null {
	let id = startId;
	if (id !== null && !readMessage(history, id)) return null;
	const visited = new Set<string>();
	while (true) {
		if (id !== null) visited.add(id);
		const next = childIds(history, id).at(-1);
		if (!next || visited.has(next)) return id;
		id = next;
	}
}

export type ReplyGroup = {
	model: string;
	index: number;
	messageIds: string[];
	position: number;
	selectedId: string;
};

/** Group alternative replies without modifying older messages that lack a model index. */
export function replyGroups(history: ChatHistory, activeId: string): ReplyGroup[] {
	const active = readMessage(history, activeId);
	const parent = readMessage(history, active?.parentId);
	if (!active || !parent?.models?.length) return [];
	const groups = parent.models.map((model, index) => ({
		model,
		index,
		messageIds: [] as string[],
		position: 0,
		selectedId: ''
	}));
	for (const id of childIds(history, parent.id)) {
		const message = history.messages[id];
		const group =
			(message.modelIdx !== undefined ? groups[message.modelIdx] : undefined) ??
			groups.find((item) => item.model === message.model);
		if (!group) continue;
		group.messageIds.push(id);
		if (group.selectedId !== activeId) {
			group.position = group.messageIds.length - 1;
			group.selectedId = id;
		}
	}
	return groups.filter((group) => group.messageIds.length);
}
