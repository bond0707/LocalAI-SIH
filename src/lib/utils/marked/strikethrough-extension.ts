import type { MarkedExtension } from 'marked';

export const disableSingleTilde: MarkedExtension = {
	tokenizer: {
		del(src) {
			// Marked uses false to delegate to its built-in tokenizer. A single
			// tilde stays literal, including in paths and approximate values.
			return src.startsWith('~~') ? false : undefined;
		}
	}
};
