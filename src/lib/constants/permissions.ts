export const DEFAULT_PERMISSIONS = {
	workspace: {
		models: false,
		knowledge: false,
		prompts: false,
		tools: false,
		skills: false,
		models_import: false,
		models_export: false,
		prompts_import: false,
		prompts_export: false,
		tools_import: false,
		tools_export: false,
		skills_import: false,
		skills_export: false
	},
	sharing: {
		models: false,
		public_models: false,
		knowledge: false,
		public_knowledge: false,
		prompts: false,
		public_prompts: false,
		tools: false,
		public_tools: false,
		skills: false,
		public_skills: false,
		notes: false,
		public_notes: false,
		folders: false,
		public_chats: false,
		open_chats: false,
		public_calendars: false
	},
	access_grants: {
		allow_users: true,
		allow_groups: true
	},
	chat: {
		controls: true,
		valves: false,
		system_prompt: true,
		params: true,
		file_upload: true,
		web_upload: false,
		delete: true,
		delete_message: true,
		continue_response: true,
		regenerate_response: true,
		rate_response: false,
		edit: true,
		share: false,
		export: true,
		import: true,
		stt: false,
		tts: false,
		call: false,
		multiple_models: true,
		temporary: true,
		temporary_enforced: false
	},
	features: {
		api_keys: false,
		notes: true,
		channels: false,
		folders: true,
		direct_tool_servers: false,
		web_search: false,
		image_generation: false,
		code_interpreter: true,
		memories: true,
		automations: false,
		calendar: true,
		webhooks: false
	},
	settings: {
		interface: true
	}
} as const;

export type Permissions = {
	-readonly [Section in keyof typeof DEFAULT_PERMISSIONS]: {
		-readonly [Flag in keyof (typeof DEFAULT_PERMISSIONS)[Section]]: boolean;
	};
};

export type PermissionOverrides = {
	[Section in keyof Permissions]?: Partial<Permissions[Section]>;
};

export function fillPermissions(
	input: PermissionOverrides | null = {},
	group = false
): Permissions {
	// A missing group flag inherits site policy. Do not persist site defaults as new grants.
	function section<K extends keyof Permissions>(key: K): Permissions[K] {
		const flags = DEFAULT_PERMISSIONS[key];
		const overrides: Record<string, unknown> = input?.[key] ?? {};
		return Object.fromEntries(
			Object.entries(flags).map(([name, initial]) => [
				name,
				typeof overrides[name] === 'boolean' ? overrides[name] : !group && initial
			])
		) as Permissions[K];
	}
	return {
		workspace: section('workspace'),
		sharing: section('sharing'),
		access_grants: section('access_grants'),
		chat: section('chat'),
		features: section('features'),
		settings: section('settings')
	};
}
