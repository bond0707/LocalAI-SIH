// See https://kit.svelte.dev/docs/types#app
// for information about these interfaces
// The root layout installs this exact writable store with setContext('i18n', i18n).
// Keep Svelte's generic overload for all other context keys.
declare module 'svelte' {
	export function getContext(key: 'i18n'): typeof import('$lib/i18n').default;
}

declare global {
	// The compiled shell supplies the theme function. The desktop shell is optional.
	interface Window {
		applyTheme?: () => void;
		WEBUI_VERSION?: string;
		electronAPI?: { load: (page: string) => void };
		showDirectoryPicker?: () => Promise<FileSystemDirectoryHandle>;
	}

	interface FileSystemDirectoryHandle {
		values(): AsyncIterableIterator<FileSystemFileHandle | FileSystemDirectoryHandle>;
	}

	namespace App {
		// interface Error {}
		// interface Locals {}
		// interface PageData {}
		// interface Platform {}
	}
}

export {};
