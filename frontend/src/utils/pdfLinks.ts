// Links in PDFs shown by PdfViewer.vue: jumps to other pages (LaTeX \hyperlink,
// beamer navigation, citations), web links (\href, \url) and links to files
// that sat next to the PDF (\href{run:...}). Kept free of Vue and pdf.js so it
// can be unit tested; the component feeds it pdf.js link annotations.

export type PdfLinkKind = 'internal' | 'external' | 'file'

export interface PdfLink {
	id: string
	kind: PdfLinkKind
	// Position as fractions of the page's width and height, from its top left.
	left: number
	top: number
	width: number
	height: number
	dest?: unknown // internal: a named or explicit pdf.js destination
	url?: string // external: an http(s) or mailto address
	path?: string // file: the path relative to the PDF
}

// The fields of a pdf.js annotation this module reads.
export interface LinkAnnotation {
	id?: string
	subtype?: string
	rect?: number[]
	dest?: unknown
	url?: string
	unsafeUrl?: string
}

// Maps a PDF-space rectangle to viewport space ([x1, y1, x2, y2], any order),
// i.e. pdf.js's viewport.convertToViewportRectangle at scale 1.
export type RectConverter = (rect: number[]) => number[]

const SAFE_PROTOCOLS = new Set(['http:', 'https:', 'mailto:'])

export function isSafeExternalUrl(url: string): boolean {
	try {
		return SAFE_PROTOCOLS.has(new URL(url).protocol)
	} catch {
		return false // relative or malformed
	}
}

export function toPdfLink(
	a: LinkAnnotation,
	convert: RectConverter,
	pageWidth: number,
	pageHeight: number,
	fallbackId: string
): PdfLink | null {
	if (a.subtype !== 'Link' || !a.rect || !pageWidth || !pageHeight) return null

	let kind: PdfLinkKind
	const extra: Pick<PdfLink, 'dest' | 'url' | 'path'> = {}
	if (a.dest) {
		kind = 'internal'
		extra.dest = a.dest
	} else if (a.url && isSafeExternalUrl(a.url)) {
		kind = 'external'
		extra.url = a.url
	} else if (a.unsafeUrl && !/^[a-z][a-z0-9+.-]*:/i.test(a.unsafeUrl)) {
		// A relative path (LaTeX \href{run:...} or a plain relative \href): a
		// file that was meant to ship next to the PDF.
		kind = 'file'
		extra.path = a.unsafeUrl
	} else {
		return null // javascript:, file:, launch actions and the like
	}

	const [x1, y1, x2, y2] = convert(a.rect)
	const left = Math.min(x1, x2) / pageWidth
	const top = Math.min(y1, y2) / pageHeight
	const width = Math.abs(x2 - x1) / pageWidth
	const height = Math.abs(y2 - y1) / pageHeight
	if (!(width > 0 && height > 0)) return null

	return { id: a.id || fallbackId, kind, left, top, width, height, ...extra }
}
