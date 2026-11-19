import { describe, expect, it } from 'vitest'
import { addCommentNotes, NOTE_MARK } from '@/utils/pdfCommentNotes'

const date = new Date(Date.UTC(2026, 11, 9, 7, 5, 3))

const ascii = (s: string) => new TextEncoder().encode(s)
const text = (b: Uint8Array) => new TextDecoder('latin1').decode(b)

// What pdf.js's save leaves: its update, with a placeholder per comment, and a trailer.
function saved(trailer: string) {
	const body =
		'%PDF-1.7\n' +
		'7 0 obj\n<< /Type /Annot /Subtype /Ink >>\nendobj\n' +
		'42 0 obj\n<< /Type /Annot /Subtype /FreeText ' +
		`/Contents (${NOTE_MARK}c1) /F 4 >>\nendobj\n`
	return { bytes: ascii(body + trailer), at: body.length }
}

describe('addCommentNotes', () => {
	it('redefines a placeholder as a sticky note, in an update after the last one', () => {
		const table =
			'xref\n42 1\n0000000049 00000 n\ntrailer\n' +
			'<< /Prev 9 /Size 50 /Root 20 0 R /Info 1 0 R>>\nstartxref\nXREF\n%%EOF\n'
		const { bytes: raw, at } = saved(table)
		const bytes = ascii(text(raw).replace('XREF', String(at)))
		const out = text(
			addCommentNotes(bytes, [
				{
					marker: `${NOTE_MARK}c1`,
					rect: [10, 20, 30.004, 40],
					text: 'Label the axes — é',
					date,
					author: 'Ada',
				},
			])
		)
		expect(out.startsWith(text(bytes))).toBe(true) // the saved file is kept as is
		const update = out.slice(bytes.length)
		// The note is object 42 again, and the xref finds it there.
		const offset = Number(/42 1\n(\d{10}) 00000 n \n/.exec(update)![1])
		expect(out.slice(offset)).toMatch(
			/^42 0 obj\n<< \/Type \/Annot \/Subtype \/Text \/Rect \[10 20 30 40\]/
		)
		expect(update).toContain('/Contents <FEFF004C') // UTF-16: any text survives
		expect(update).toContain('2014') // the dash
		// Dated, or Firefox shows 1 January 1970.
		expect(update).toContain(
			'/M (D:20261209070503Z) /CreationDate (D:20261209070503Z)'
		)
		expect(update).toContain('/T <FEFF004100640061>') // by Ada
		expect(update).toContain(
			`<< /Root 20 0 R /Size 50 /Info 1 0 R /Prev ${at} >>`
		)
		const xrefAt = Number(/startxref\n(\d+)\n%%EOF\n$/.exec(update)![1])
		expect(out.slice(xrefAt)).toMatch(/^xref\n42 1\n/)
	})

	it('reads an xref stream trailer too', () => {
		const xrefStream =
			'51 0 obj\n<< /Type /XRef /Size 52 /Root 3 0 R /ID [<AB><CD>] /W [1 2 1] ' +
			'/Length 4>> stream\n....\nendstream\nendobj\n'
		const { bytes, at } = saved(xrefStream + 'startxref\nXREF\n%%EOF\n')
		const fixed = ascii(text(bytes).replace('XREF', String(at)))
		const update = text(
			addCommentNotes(fixed, [
				{ marker: `${NOTE_MARK}c1`, rect: [0, 0, 1, 1], text: 'x', date },
			])
		).slice(fixed.length)
		expect(update).toContain(
			`<< /Root 3 0 R /Size 52 /ID [<AB><CD>] /Prev ${at} >>`
		)
	})

	it('leaves the file alone without comments', () => {
		const bytes = ascii('%PDF')
		expect(addCommentNotes(bytes, [])).toBe(bytes)
	})
})
