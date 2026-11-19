// Comments in the annotated download. pdf.js (4.10) can't write a sticky note
// (a /Text annotation), so the viewer saves each comment as a free-text
// placeholder, which pdf.js adds to its page's /Annots, and this appends an
// incremental update redefining each placeholder as a sticky note.

// pdf.js saves only storage keys with its editors' prefix.
export const NOTE_MARK = 'pdfjs_internal_editor_lms_comment_'

export interface CommentNote {
	marker: string // the placeholder's text, found again in the saved file
	rect: number[] // in PDF points
	text: string
	date: Date // when it was written: readers show it, Firefox's as 1970 if missing
	author?: string // who wrote it: readers show it as the note's title
}

// A PDF date string, in UTC: D:YYYYMMDDHHmmSSZ.
export const pdfDate = (d: Date) =>
	`D:${d.toISOString().replace(/\D/g, '').slice(0, 14)}Z`

// A PDF text string any reader shows: UTF-16BE, as hex.
function utf16Hex(s: string) {
	let hex = 'FEFF'
	for (let i = 0; i < s.length; i++)
		hex += s.charCodeAt(i).toString(16).padStart(4, '0')
	return `<${hex.toUpperCase()}>`
}

export function addCommentNotes(bytes: Uint8Array, notes: CommentNote[]) {
	if (!notes.length) return bytes
	const text = new TextDecoder('latin1').decode(bytes)
	const startxref = Number(/startxref\s+(\d+)\s+%%EOF\s*$/.exec(text)?.[1])
	// The last trailer: a classic one, or an xref stream's dictionary.
	const tail = text.slice(startxref)
	const trailer = tail.startsWith('xref')
		? tail.slice(tail.indexOf('trailer'))
		: tail.slice(0, tail.indexOf('stream'))
	const pick = (re: RegExp) => re.exec(trailer)?.[0]
	const root = pick(/\/Root\s+\d+\s+\d+\s+R/)
	const size = pick(/\/Size\s+\d+/)
	if (Number.isNaN(startxref) || !root || !size)
		throw new Error('PdfViewer: no trailer to add the comments to')
	const keep = [
		root,
		size,
		pick(/\/Info\s+\d+\s+\d+\s+R/),
		pick(/\/ID\s*\[[^\]]*\]/),
	]

	let out = '' // ASCII only: its length is its size in bytes
	const xref: string[] = []
	for (const note of notes) {
		// pdf.js writes "N 0 obj\n<< … /Contents (marker) …": the marker is ASCII.
		const at = text.lastIndexOf(`/Contents (${note.marker})`)
		const objAt = at < 0 ? -1 : text.lastIndexOf(' 0 obj', at)
		const num =
			objAt < 0 ? null : /(\d+)$/.exec(text.slice(objAt - 12, objAt))?.[1]
		if (!num) throw new Error('PdfViewer: a comment was not saved by pdf.js')
		const offset = bytes.length + out.length
		xref.push(`${num} 1\n${String(offset).padStart(10, '0')} 00000 n \n`)
		const rect = note.rect.map((v) => +v.toFixed(2)).join(' ')
		out +=
			`${num} 0 obj\n<< /Type /Annot /Subtype /Text /Rect [${rect}] ` +
			`/Contents ${utf16Hex(note.text)} /Name /Comment /C [1 0.83 0.23] ` +
			`/M (${pdfDate(note.date)}) /CreationDate (${pdfDate(note.date)}) ` +
			(note.author ? `/T ${utf16Hex(note.author)} ` : '') +
			`/F 28 /Open false >>\nendobj\n`
	}
	const xrefAt = bytes.length + out.length
	out +=
		`xref\n${xref.join('')}trailer\n<< ${keep.filter(Boolean).join(' ')} ` +
		`/Prev ${startxref} >>\nstartxref\n${xrefAt}\n%%EOF\n`

	const result = new Uint8Array(bytes.length + out.length)
	result.set(bytes)
	result.set(new TextEncoder().encode(out), bytes.length)
	return result
}
