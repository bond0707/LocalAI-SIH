<script lang="ts">
	import { onDestroy } from 'svelte';
	import ModelRecipients from './ModelRecipients.svelte';
	import { toast } from 'svelte-sonner';
	import { models, user } from '$lib/stores';
	import { getModels, loadModel, unloadModel } from '$lib/apis';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Refresh from '$lib/components/icons/Refresh.svelte';

	type Recipient = { type: 'user' | 'group'; id: string };
	type LocalModel = {
		id: string;
		name: string;
		size: number;
		loaded: boolean;
		memory: number;
		vram: number;
		expires_at: number | null;
		capabilities: string[];
		shared?: boolean;
		can_share?: boolean;
		recipients?: Recipient[];
	};
	type Status = {
		models: LocalModel[];
		queue: { active: boolean; waiting: number; limit: number };
		keep_alive: number;
		default_keep_alive?: number;
		context: number;
		output: number;
		ocr_files: boolean;
		lan: boolean;
		online?: boolean;
		embedding?: { id: string; available: boolean; loaded: boolean; memory: number };
		audit?: { allowed_connections: number; blocked_attempts: number };
	};

	export let selectedModels: string[];
	let show = false;
	let status: Status | null = null;
	let error = '';
	let changing = '';
	let editing = '';
	let fetching = false;
	let timer: ReturnType<typeof setInterval> | undefined;
	let now = Date.now() / 1000;
	$: admin = $user?.role === 'admin';
	$: inUse = Boolean(status?.queue.active || status?.queue.waiting);

	const size = (bytes: number) => (bytes / 1024 ** 3).toFixed(1) + ' GiB';
	const duration = (seconds: number) => {
		const total = Math.ceil(Math.max(0, seconds));
		const mins = Math.floor(total / 60);
		return mins ? mins + 'm ' + (total % 60) + 's' : total + 's';
	};

	async function localRequest(path: string, body?: object) {
		const response = await fetch(WEBUI_BASE_URL + '/api/models/' + path, {
			method: body ? 'POST' : 'GET',
			headers: {
				Authorization: 'Bearer ' + localStorage.token,
				'Content-Type': 'application/json'
			},
			body: body ? JSON.stringify(body) : undefined,
			mode: 'same-origin',
			redirect: 'error'
		});
		const data = await response.json();
		if (!response.ok) throw new Error(data.detail || 'Could not reach the local server.');
		return data;
	}

	async function refresh(sync = false) {
		if (fetching) return;
		fetching = true;
		try {
			status = await localRequest('local');
			if (sync) models.set(await getModels(localStorage.token, null, false, true));
			now = Date.now() / 1000;
			error = '';
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not refresh local models.';
		} finally {
			fetching = false;
		}
	}

	function choose(id: string) {
		selectedModels = [id];
		show = false;
	}

	async function setMemorySaver(enabled: boolean) {
		if (!admin || !status?.default_keep_alive || changing || inUse || fetching) return;
		changing = 'memory';
		try {
			const result = await localRequest('memory', { release_after_reply: enabled });
			status = { ...status, keep_alive: result.keep_alive };
			toast.success(
				enabled
					? 'Future replies and searches will release the model when finished.'
					: 'Restored the server idle timeout.'
			);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : String(err));
			await refresh();
		} finally {
			changing = '';
		}
	}

	async function change(
		model: Pick<LocalModel, 'id' | 'loaded' | 'shared'>,
		grant?: { target: Recipient | 'all'; shared: boolean }
	) {
		if (changing || !admin) return;
		changing = model.id;
		try {
			if (grant) {
				await localRequest('share', { model: model.id, ...grant });
				toast.success(
					grant.target === 'all'
						? grant.shared
							? 'Shared with all signed-in users.'
							: 'Removed the All users grant. Specific grants remain.'
						: grant.shared
							? 'Model access granted.'
							: 'Grant removed. Other access still applies.'
				);
			} else {
				const action = model.loaded ? unloadModel : loadModel;
				await action(localStorage.token, model.id);
				toast.success(model.loaded ? 'Unload requested' : 'Model loaded');
			}
			await refresh(true);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : String(err));
			await refresh();
		} finally {
			changing = '';
		}
	}

	$: watchVisibility(show);

	function watchVisibility(visible: boolean) {
		clearInterval(timer);
		if (!visible) {
			editing = '';
			return;
		}
		refresh(true);
		timer = setInterval(() => {
			if (!changing && document.visibilityState === 'visible') refresh();
		}, 5000);
	}
	onDestroy(() => clearInterval(timer));
</script>

<button
	type="button"
	class="flex h-7 shrink-0 items-center gap-1.5 rounded-full border border-gray-200 bg-white/90 px-2.5 text-xs font-medium text-gray-700 transition hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
	aria-label="Local models"
	title="Local models and server memory"
	on:click={() => (show = true)}
>
	<svg
		class="size-4 text-emerald-700 dark:text-emerald-400"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="1.8"
		stroke-linejoin="round"
		aria-hidden="true"
	>
		<rect x="3" y="3.5" width="18" height="7" rx="2" />
		<rect x="3" y="13.5" width="18" height="7" rx="2" />
		<path d="M6.5 7h1m-1 10h1M11 7h6m-6 10h6" stroke-linecap="round" />
	</svg>
	<span class="hidden sm:inline">Local models</span>
</button>

<Modal bind:show>
	<div class="flex max-h-[85dvh] flex-col overflow-hidden text-sm text-gray-800 dark:text-gray-100">
		<header class="flex items-center justify-between gap-3 px-5 pb-3 pt-5">
			<div>
				<h2 class="text-lg font-semibold tracking-tight">Local models</h2>
				<p class="text-xs text-gray-500 dark:text-gray-400">
					{status?.lan ? 'Private network server' : 'Local server'} · {status?.models.length ?? 0} available
				</p>
			</div>
			<div class="flex items-center gap-1">
				<button
					class="rounded-full p-2 hover:bg-gray-100 dark:hover:bg-gray-800"
					aria-label="Refresh models"
					disabled={fetching || !!changing}
					on:click={() => refresh(true)}
				>
					{#if fetching}<Spinner className="size-4" />{:else}<Refresh />{/if}
				</button>
				<button
					class="rounded-full p-2 hover:bg-gray-100 dark:hover:bg-gray-800"
					aria-label="Close local models"
					on:click={() => (show = false)}><XMark className="size-5" /></button
				>
			</div>
		</header>
		{#if error}
			<p role="alert" class="mx-5 mb-4 rounded-xl bg-red-500/10 p-3 text-red-600 dark:text-red-300">
				{error}
			</p>
		{/if}
		{#if status}
			<div
				class="mx-5 mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl bg-gray-50 px-3 py-2.5 text-xs text-gray-600 dark:bg-gray-800 dark:text-gray-300"
				aria-live="polite"
			>
				<span class="inline-flex items-center gap-1.5 font-medium">
					<span class="size-2 rounded-full {inUse ? 'bg-amber-500' : 'bg-emerald-500'}"></span>
					{inUse ? 'Busy' : 'Idle'} · {status.queue.waiting} waiting
				</span>
				<span
					>{status.keep_alive
						? 'Release after ' + duration(status.keep_alive) + ' idle'
						: 'Release after each reply'}</span
				>
				<span>{status.context.toLocaleString()} context tokens</span>
				{#if !status.ocr_files}<span class="text-amber-700 dark:text-amber-400"
						>Check OCR files</span
					>{/if}
			</div>
			<div class="min-h-0 flex-1 overflow-y-auto px-3">
				{#if admin && status.default_keep_alive !== undefined}
					<div
						class="mx-2 mb-2 flex items-center justify-between gap-3 rounded-xl border border-gray-200 px-3 py-2.5 text-xs dark:border-gray-700"
					>
						<div>
							<div class="font-medium">Memory saver</div>
							<p id="memory-saver-description" class="mt-1 text-gray-500 dark:text-gray-400">
								{#if status.default_keep_alive === 0}
									Always on. The server releases models after each reply or search.
								{:else}
									Release after each reply or search for everyone. The next request may take longer.
									{#if status.keep_alive === 0}Resets on server restart.{/if}
								{/if}
							</p>
						</div>
						<button
							type="button"
							role="switch"
							aria-label="Memory saver"
							aria-describedby="memory-saver-description"
							aria-checked={status.keep_alive === 0}
							disabled={!status.default_keep_alive || inUse || !!changing || fetching}
							class="flex h-5 w-9 shrink-0 items-center rounded-full p-0.5 transition-colors disabled:opacity-60 {status.keep_alive ===
							0
								? 'bg-emerald-600'
								: 'bg-gray-300 dark:bg-gray-600'}"
							on:click={() => setMemorySaver(status?.keep_alive !== 0)}
						>
							<span
								class="size-4 rounded-full bg-white shadow-sm transition-transform {status.keep_alive ===
								0
									? 'translate-x-4 rtl:-translate-x-4'
									: ''}"
							></span>
						</button>
					</div>
				{/if}
				{#if admin && status.audit && status.embedding}
					{@const embedding = status.embedding}
					<details
						class="mx-2 mb-2 rounded-xl border border-gray-200 px-3 text-xs dark:border-gray-700"
					>
						<summary class="cursor-pointer py-2.5 font-medium">
							Server checks
							{#if !status.online || !embedding.available || !status.ocr_files}
								<span class="ml-1 text-amber-700 dark:text-amber-400">· Setup needed</span>
							{:else if status.audit.blocked_attempts}
								<span class="ml-1 text-amber-700 dark:text-amber-400">· Blocked connections</span>
							{:else if embedding.loaded}
								<span class="ml-1 text-gray-500 dark:text-gray-400">· Search model loaded</span>
							{/if}
						</summary>
						<div class="mb-3 space-y-2 leading-relaxed text-gray-600 dark:text-gray-300">
							<p>
								Ollama {status.online ? 'ready' : 'unavailable'} · OCR {status.ocr_files
									? 'weights verified'
									: 'weights missing or invalid'}
							</p>
							<div class="flex items-center justify-between gap-2">
								<p class="min-w-0 break-words">
									Search · {embedding.id}
									{embedding.loaded
										? ' · ' + size(embedding.memory) + ' in memory'
										: embedding.available
											? ' · Ready'
											: ' · Missing'}
								</p>
								{#if embedding.loaded}
									<button
										type="button"
										aria-label="Unload search model"
										class="rounded-lg border border-gray-200 px-3 py-1.5 font-medium hover:bg-gray-100 disabled:opacity-50 dark:border-gray-700 dark:hover:bg-gray-800"
										disabled={inUse || !!changing || fetching}
										on:click={() => change(embedding)}>Unload</button
									>
								{/if}
							</div>
							<p class="border-t border-gray-100 pt-2 dark:border-gray-800">
								Python connections since startup
								<span class="block font-medium text-gray-800 dark:text-gray-100">
									{status.audit.allowed_connections} allowed locally · {status.audit
										.blocked_attempts} blocked
								</span>
							</p>
							<p class="text-gray-500 dark:text-gray-400">
								These counters exclude browsers, Ollama and native libraries. Check the network
								firewall for full coverage.
							</p>
						</div>
					</details>
				{/if}
				{#if !status.models.length}
					<div class="px-3 py-8 text-center text-gray-500">
						{admin
							? 'No chat models found. Check the local Ollama service and staged model files.'
							: 'Ask an administrator to share a local model with your account.'}
					</div>
				{:else}
					<button
						class="w-full rounded-2xl px-3 py-3 text-left hover:bg-gray-50 dark:hover:bg-gray-800"
						aria-pressed={selectedModels.includes('local-auto')}
						on:click={() => choose('local-auto')}
					>
						<span class="font-medium">Auto · local</span>
						{#if selectedModels.includes('local-auto')}<span
								class="ml-2 text-xs font-medium text-emerald-700 dark:text-emerald-400"
								>Selected</span
							>{/if}
						<span class="mt-0.5 block text-xs text-gray-500 dark:text-gray-400"
							>Choose by task and reuse a loaded model when possible.</span
						>
					</button>
				{/if}
				{#each status.models as model (model.id)}
					<div
						class="flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2 border-t border-gray-100 px-1 py-1.5 dark:border-gray-800"
					>
						<button
							class="min-w-0 flex-1 rounded-xl px-2 py-2 text-left hover:bg-gray-50 dark:hover:bg-gray-800"
							aria-pressed={selectedModels.includes(model.id)}
							on:click={() => choose(model.id)}
							title={model.id}
						>
							<span class="flex items-center gap-2">
								<span class="truncate font-medium">{model.name}</span>
								{#if selectedModels.includes(model.id)}<span
										class="shrink-0 text-xs font-medium text-emerald-700 dark:text-emerald-400"
										>Selected</span
									>{/if}
							</span>
							<span class="mt-0.5 block text-xs text-gray-500 dark:text-gray-400">
								{size(model.size)} on disk{model.capabilities.includes('vision')
									? ' · Vision'
									: ''}{model.capabilities.includes('tools') ? ' · Tools' : ''}
							</span>
							{#if model.loaded}
								<span class="mt-1 block text-xs text-emerald-700 dark:text-emerald-400">
									Loaded · {size(model.memory)} in memory{model.vram
										? ' · ' + size(model.vram) + ' GPU'
										: ''}
									{#if model.expires_at && model.expires_at > now && model.expires_at - now < 86400 && !inUse}
										· {duration(model.expires_at - now)} left{/if}
								</span>
							{/if}
						</button>
						{#if admin}
							<div class="flex shrink-0 items-center justify-between gap-3 px-2 pb-2 sm:pb-0">
								{#if model.can_share}
									<label class="flex cursor-pointer items-center gap-1.5 text-xs">
										<input
											type="checkbox"
											class="size-3.5 rounded accent-emerald-600"
											aria-label={'Share ' + model.id + ' with all signed-in users'}
											checked={model.shared}
											disabled={!!changing || fetching}
											on:change={() => change(model, { target: 'all', shared: !model.shared })}
										/>
										All users
									</label>
									<button
										type="button"
										class="rounded-lg px-1.5 py-1 text-xs font-medium hover:bg-gray-100 dark:hover:bg-gray-800"
										aria-label={'Manage access for ' + model.id}
										aria-expanded={editing === model.id}
										on:click={() => (editing = editing === model.id ? '' : model.id)}
										>Access{model.recipients?.length
											? ' (' + model.recipients.length + ')'
											: ''}</button
									>
								{/if}
								<button
									class="flex h-8 w-[4.7rem] items-center justify-center rounded-xl border border-gray-200 text-xs font-medium hover:bg-gray-100 disabled:opacity-50 dark:border-gray-700 dark:hover:bg-gray-800"
									disabled={inUse || !!changing || fetching}
									aria-label={(model.loaded ? 'Unload ' : 'Load ') + model.id}
									on:click={() => change(model)}
								>
									{#if changing === model.id}<Spinner className="size-4" />{:else}{model.loaded
											? 'Unload'
											: 'Load'}{/if}
								</button>
							</div>
						{/if}
					</div>
					{#if admin && model.can_share && editing === model.id}
						<ModelRecipients
							recipients={model.recipients ?? []}
							shared={!!model.shared}
							busy={!!changing || fetching}
							onChange={(target, shared) => change(model, { target, shared })}
						/>
					{/if}
				{/each}
			</div>
			<footer
				class="border-t border-gray-100 px-5 py-4 text-xs leading-relaxed text-gray-500 dark:border-gray-800 dark:text-gray-400"
			>
				{#if admin}
					Use Access for people and groups, or All users for everyone signed in. Chats and files
					stay private. Memory controls affect everyone and are available when idle.
				{:else}
					Select a model to use it for the next message. The server loads it on demand.
				{/if}
			</footer>
		{/if}
	</div>
</Modal>
