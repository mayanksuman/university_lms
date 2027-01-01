// Fork: a Jupyter notebook (.ipynb) read for display: its cells with their saved outputs.
// Nothing runs. HTML and JavaScript outputs are left out: only text and images.

export interface NotebookOutput {
	text?: string
	image?: string // a data: URL
}

export interface NotebookCell {
	type: 'markdown' | 'code' | 'raw'
	source: string
	outputs: NotebookOutput[]
}

const joined = (value: unknown): string =>
	Array.isArray(value) ? value.join('') : typeof value === 'string' ? value : ''

function output(raw: Record<string, unknown>): NotebookOutput | null {
	if (raw.output_type === 'stream') return { text: joined(raw.text) }
	if (raw.output_type === 'error')
		return { text: `${raw.ename}: ${raw.evalue}` }
	const data = (raw.data || {}) as Record<string, unknown>
	for (const type of ['image/png', 'image/jpeg', 'image/gif']) {
		const image = joined(data[type]).replace(/\s/g, '')
		if (image) return { image: `data:${type};base64,${image}` }
	}
	const text = joined(data['text/plain'])
	return text ? { text } : null
}

export function readNotebook(json: string): NotebookCell[] {
	const notebook = JSON.parse(json)
	const cells = Array.isArray(notebook?.cells) ? notebook.cells : []
	return cells.map((cell: Record<string, unknown>) => ({
		type:
			cell.cell_type === 'code' || cell.cell_type === 'markdown'
				? cell.cell_type
				: 'raw',
		source: joined(cell.source),
		outputs: Array.isArray(cell.outputs)
			? (cell.outputs as Record<string, unknown>[])
					.map(output)
					.filter((o): o is NotebookOutput => o !== null)
			: [],
	}))
}
