/** The offline app only exports local blobs. */
declare module 'file-saver' {
	export function saveAs(data: Blob, filename?: string, options?: { autoBom?: boolean }): void;
	const fileSaver: { saveAs: typeof saveAs };
	export default fileSaver;
}
