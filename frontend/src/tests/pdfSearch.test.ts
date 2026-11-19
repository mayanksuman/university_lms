import { describe, expect, it } from 'vitest'
import { findInPage, highlightMatches, pageText } from '@/utils/pdfSearch'

describe('pdfSearch', () => {
	it('joins text items, breaking lines with a space', () => {
		const items = [
			{ str: 'Remote', hasEOL: true },
			{ str: 'sensing  and' },
			{ str: ' GIS' },
		]
		expect(pageText(items)).toBe('Remote sensing and GIS')
	})

	it('finds every match, ignoring case, with text around it', () => {
		const hits = findInPage('GIS maps; gis layers', 'Gis', 4, 3)
		expect(hits).toEqual([
			{ page: 4, before: '', match: 'GIS', after: ' ma…' },
			{ page: 4, before: '…s; ', match: 'gis', after: ' la…' },
		])
	})

	it('treats runs of spaces in the query as one, and finds nothing for blanks', () => {
		expect(findInPage('remote sensing', ' remote   sensing ', 1)).toHaveLength(
			1
		)
		expect(findInPage('remote sensing', '   ', 1)).toEqual([])
	})
})

describe('highlightMatches', () => {
	// As pdf.js's TextLayer builds it: a span per text item, <br> at a line end.
	const layer = (html: string) => {
		const div = document.createElement('div')
		div.innerHTML = html
		return div
	}
	const marks = (div: HTMLElement) =>
		[...div.querySelectorAll('span.highlight')].map((m) => m.textContent)

	it('marks every match, across items and line breaks, ignoring case', () => {
		const div = layer(
			'<span>GIS and Remote</span><br><span>sensing; gis</span>'
		)
		expect(highlightMatches(div, 'remote sensing')).toBe(1)
		expect(marks(div)).toEqual(['Remote', 'sensing'])
		expect(highlightMatches(div, 'GIS')).toBe(2)
		expect(marks(div)).toEqual(['GIS', 'gis'])
		expect(div.textContent).toBe('GIS and Remotesensing; gis')
	})

	it('finds words written with ligatures, and clears with a blank query', () => {
		const div = layer('<span>ﬁeld  survey</span>')
		expect(highlightMatches(div, 'field survey')).toBe(1)
		expect(marks(div)).toEqual(['ﬁeld  survey'])
		expect(highlightMatches(div, '')).toBe(0)
		expect(div.innerHTML).toBe('<span>ﬁeld  survey</span>')
	})
})
