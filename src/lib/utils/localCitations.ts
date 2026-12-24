/** Saved sources can come from an older installation. Only locally stored files are actionable. */
export type SourceMetadata = {
	file_id?: string;
	page?: number;
	name?: string;
	source?: string;
	parameters?: unknown;
	html?: boolean;
};

export type ChatSource = {
	source?: { id?: string; name?: string };
	document?: string[];
	metadata?: SourceMetadata[];
	distances?: number[];
};

export type CitationDocument = {
	document: string;
	metadata: SourceMetadata;
	distance?: number;
};

export type LocalCitation = {
	id: string;
	name: string;
	documents: CitationDocument[];
};

export function groupSources(sources: ChatSource[]): LocalCitation[] {
	if (!Array.isArray(sources)) return [];
	const groups = new Map<string, LocalCitation>();
	for (const source of sources) {
		if (!Array.isArray(source?.document)) continue;
		source.document.forEach((document, index) => {
			if (typeof document !== 'string') return;
			const metadata = source.metadata?.[index] ?? {};
			const distance = source.distances?.[index];
			// Within the same citation there could be multiple documents.
			const id = String(metadata.file_id ?? metadata.source ?? source.source?.id ?? 'N/A');
			const name = String(metadata.name || source.source?.name || metadata.source || id);
			const group = groups.get(id) ?? { id, name, documents: [] as CitationDocument[] };
			group.documents.push({
				document,
				metadata,
				distance: Number.isFinite(distance) ? distance : undefined
			});
			groups.set(id, group);
		});
	}
	return Array.from(groups.values());
}

export function citationPath(metadata?: SourceMetadata): string | null {
	const id = metadata?.file_id;
	if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,128}$/.test(id)) return null;
	const page = metadata?.page;
	const fragment =
		typeof page === 'number' && Number.isSafeInteger(page) && page >= 0
			? '#page=' + (page + 1)
			: '';
	return '/files/' + id + '/content' + fragment;
}
