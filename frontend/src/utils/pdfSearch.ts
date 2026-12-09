// Text search for PdfViewer: a page's text, and where a query occurs in it.

export interface SearchHit {
	page: number
	before: string
	match: string
	after: string
}

// A page's text from pdf.js getTextContent() items, whitespace collapsed.
export function pageText(items: { str?: string; hasEOL?: boolean }[]): string {
	return items
		.map((it) => (it.str ?? '') + (it.hasEOL ? ' ' : ''))
		.join('')
		.replace(/\s+/g, ' ')
		.trim()
}

// Every occurrence of `query` on `page`, ignoring case, with some text around it.
export function findInPage(
	text: string,
	query: string,
	page: number,
	around = 40
): SearchHit[] {
	const q = query.replace(/\s+/g, ' ').trim().toLowerCase()
	if (!q) return []
	const lower = text.toLowerCase()
	const hits: SearchHit[] = []
	for (let i = lower.indexOf(q); i !== -1; i = lower.indexOf(q, i + q.length)) {
		const start = Math.max(0, i - around)
		const end = Math.min(text.length, i + q.length + around)
		hits.push({
			page,
			before: (start > 0 ? '…' : '') + text.slice(start, i),
			match: text.slice(i, i + q.length),
			after: text.slice(i + q.length, end) + (end < text.length ? '…' : ''),
		})
	}
	return hits
}

// pdf.js's own find-highlight style (pdf_viewer.css: .textLayer .highlight).
const MARK = 'highlight'

export function clearHighlights(root: HTMLElement) {
	for (const mark of root.querySelectorAll(`span.${MARK}`)) {
		const parent = mark.parentNode as Node
		mark.replaceWith(...mark.childNodes)
		parent.normalize()
	}
}

// Wraps each match of `query` in a page's text layer in span.highlight,
// reading the text as pageText does: a line break and runs of spaces are one
// space, and ligatures like "ﬁ" are their letters (the text layer keeps them).
export function highlightMatches(root: HTMLElement, query: string): number {
	clearHighlights(root)
	const q = query.normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase()
	if (!q) return 0
	let text = ''
	const at: ([Text, number] | null)[] = [] // where each char of `text` came from
	const space = (from: [Text, number] | null) => {
		if (!text || text.endsWith(' ')) return
		text += ' '
		at.push(from)
	}
	const show = NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT
	const walker = document.createTreeWalker(root, show)
	for (let n = walker.nextNode(); n; n = walker.nextNode()) {
		if (n.nodeName === 'BR') space(null)
		if (!(n instanceof Text)) continue
		for (let k = 0; k < n.data.length; k++) {
			if (/\s/.test(n.data[k])) {
				space([n, k])
				continue
			}
			const c = n.data[k].normalize('NFKC').toLowerCase()
			text += c
			for (let j = 0; j < c.length; j++) at.push([n, k])
		}
	}
	// Per text node, the [start, end) spans to wrap.
	const spans = new Map<Text, [number, number][]>()
	let count = 0
	for (let i = text.indexOf(q); i !== -1; i = text.indexOf(q, i + q.length)) {
		count++
		const inMatch = new Map<Text, [number, number]>()
		for (const from of at.slice(i, i + q.length)) {
			if (!from) continue
			const [node, k] = from
			const s = inMatch.get(node)
			inMatch.set(node, s ? [s[0], k + 1] : [k, k + 1])
		}
		for (const [node, s] of inMatch) {
			if (!spans.has(node)) spans.set(node, [])
			spans.get(node)!.push(s)
		}
	}
	for (const [node, list] of spans) {
		// Last first, so splitting doesn't move the offsets still to do.
		for (const [start, end] of list.reverse()) {
			const mid = node.splitText(start)
			mid.splitText(end - start)
			const mark = document.createElement('span')
			mark.className = MARK
			mid.replaceWith(mark)
			mark.append(mid)
		}
	}
	return count
}
