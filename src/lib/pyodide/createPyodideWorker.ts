import { PyodideSandboxHost } from './pyodideSandboxHost';

export const createPyodideWorker = (): Worker => new PyodideSandboxHost() as unknown as Worker;

// Only distribution wheels in the local manifest can be loaded. Standard
// library modules (including re, csv and json) require no additional assets.
export function pythonPackages(code: string) {
	const packages = new Set<string>();
	const names: Record<string, string> = {
		numpy: 'numpy',
		pandas: 'pandas',
		matplotlib: 'matplotlib',
		scipy: 'scipy',
		sklearn: 'scikit-learn',
		sympy: 'sympy',
		regex: 'regex',
		pytz: 'pytz',
		PIL: 'pillow',
		bs4: 'beautifulsoup4',
		seaborn: 'seaborn',
		openpyxl: 'openpyxl',
		docx: 'python-docx',
		pptx: 'python-pptx',
		xlsxwriter: 'xlsxwriter',
		fpdf: 'fpdf2'
	};
	for (const match of code.matchAll(/\b(?:from|import)\s+(\w+)/g)) {
		if (Object.hasOwn(names, match[1])) packages.add(names[match[1]]);
	}
	return [...packages];
}
