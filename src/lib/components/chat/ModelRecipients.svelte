<script lang="ts">
	import { onMount } from 'svelte';
	import { getAllUsers } from '$lib/apis/users';
	import { getGroups } from '$lib/apis/groups';
	import { user } from '$lib/stores';
	import Spinner from '$lib/components/common/Spinner.svelte';

	type Target = { type: 'user' | 'group'; id: string };
	type Entry = Target & { name: string; detail: string; active: boolean };
	type Account = { id: string; name: string; email: string; role: string };
	type Group = { id: string; name: string; member_count?: number };

	export let recipients: Target[];
	export let shared = false;
	export let busy = false;
	export let onChange: (target: Target, enabled: boolean) => Promise<void>;

	let entries: Entry[] = [];
	let query = '';
	let loading = true;
	let failed = false;
	let limit = 30;
	const key = (target: Target) => target.type + '/' + target.id;
	$: granted = new Set(recipients.map(key));
	$: lookup = new Map(entries.map((entry) => [key(entry), entry]));
	$: selected = recipients.map(
		(recipient): Entry =>
			lookup.get(key(recipient)) ?? {
				...recipient,
				name: 'Unavailable ' + recipient.type,
				detail: recipient.id,
				active: false
			}
	);
	$: matches = [
		...selected,
		...entries.filter((entry) => entry.active && !granted.has(key(entry)))
	].filter((entry) =>
		(entry.name + ' ' + entry.detail + ' ' + entry.type)
			.toLowerCase()
			.includes(query.trim().toLowerCase())
	);

	async function load() {
		loading = true;
		failed = false;
		try {
			const [accounts, groups]: [{ users: Account[] }, Group[]] = await Promise.all([
				getAllUsers(localStorage.token),
				getGroups(localStorage.token)
			]);
			entries = [
				...groups.map(
					(group): Entry => ({
						id: group.id,
						name: group.name,
						type: 'group',
						active: true,
						detail:
							'Group · ' +
							(group.member_count ?? 0) +
							(group.member_count === 1 ? ' member' : ' members')
					})
				),
				...accounts.users
					.filter((account) => account.id !== $user?.id)
					.map(
						(account): Entry => ({
							id: account.id,
							name: account.name,
							type: 'user',
							detail: account.email,
							active: ['user', 'admin'].includes(account.role)
						})
					)
			];
		} catch {
			failed = true;
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		void load();
	});
</script>

<div class="mx-2 mb-3 rounded-xl bg-gray-50 p-3 text-xs dark:bg-gray-800">
	{#if loading}
		<div class="flex items-center gap-2">
			<Spinner className="size-4" />Loading accounts and groups
		</div>
	{:else if failed}
		<p role="alert">
			Could not read the local directory. <button class="underline" on:click={load}>Retry</button>
		</p>
	{:else}
		<p class="mb-2 leading-relaxed text-gray-600 dark:text-gray-300">
			{#if shared}
				All users have access. Clear All users to restrict access to the owner and selected
				recipients.
			{:else}
				Grants take effect immediately. A group grant includes current and future members.
			{/if}
		</p>
		<input
			type="search"
			class="mb-1 w-full rounded-lg border border-gray-200 bg-white px-2 py-1.5 text-sm dark:border-gray-700 dark:bg-gray-900"
			placeholder="Find an account or group"
			aria-label="Find an account or group"
			bind:value={query}
			on:input={() => (limit = 30)}
		/>
		<div class="max-h-52 overflow-y-auto">
			{#each matches.slice(0, limit) as entry (key(entry))}
				{@const enabled = granted.has(key(entry))}
				<div class="flex items-center justify-between gap-3 py-1.5">
					<div class="min-w-0">
						<div class="truncate font-medium">{entry.name}</div>
						<div class="truncate text-gray-500 dark:text-gray-400">{entry.detail}</div>
					</div>
					<button
						class="rounded-lg border border-gray-300 px-3 py-1.5 font-medium hover:bg-gray-100 disabled:opacity-50 dark:border-gray-600 dark:hover:bg-gray-700"
						type="button"
						disabled={busy}
						aria-label={(enabled ? 'Revoke access for ' : 'Grant access to ') + entry.name}
						on:click={() => onChange({ id: entry.id, type: entry.type }, !enabled)}
						>{enabled ? 'Revoke' : 'Grant'}</button
					>
				</div>
			{:else}
				<p class="py-2 text-gray-500 dark:text-gray-400">
					{query.trim()
						? 'No matching accounts or groups.'
						: 'Add accounts or groups in Admin Panel → Users.'}
				</p>
			{/each}
			{#if matches.length > limit}
				<button class="w-full py-2 font-medium underline" on:click={() => (limit += 30)}
					>Show more</button
				>
			{/if}
		</div>
	{/if}
</div>
