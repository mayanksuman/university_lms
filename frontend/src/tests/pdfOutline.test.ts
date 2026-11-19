// @vitest-environment node
import { describe, expect, it } from 'vitest'
import {
	findOutlineItem,
	outlinePath,
	type OutlineItem,
} from '@/utils/pdfOutline'

// Module 1 > Introduction (p3), Module 1 > Review (p4),
// Module 2 > Introduction (p40), Module 2 > Autoencoders (p45)
const items: OutlineItem[] = [
	{ id: 0, title: 'Module 1', page: 2, depth: 0, parentId: null },
	{ id: 1, title: 'Introduction', page: 3, depth: 1, parentId: 0 },
	{ id: 2, title: 'Review', page: 4, depth: 1, parentId: 0 },
	{ id: 3, title: 'Module 2', page: 39, depth: 0, parentId: null },
	{ id: 4, title: 'Introduction', page: 40, depth: 1, parentId: 3 },
	{ id: 5, title: 'Autoencoders', page: 45, depth: 1, parentId: 3 },
]

describe('pdf outline paths', () => {
	it('names a bookmark by its titles from the top', () => {
		expect(outlinePath(items, items[4])).toEqual(['Module 2', 'Introduction'])
		expect(outlinePath(items, items[0])).toEqual(['Module 1'])
	})

	it('tells repeated titles apart by their path', () => {
		expect(findOutlineItem(items, ['Module 2', 'Introduction'])?.page).toBe(40)
		expect(findOutlineItem(items, ['Module 1', 'Introduction'])?.page).toBe(3)
	})

	it('falls back to the last title when the outline was reorganised', () => {
		expect(findOutlineItem(items, ['Part B', 'Autoencoders'])?.page).toBe(45)
	})

	it('finds nothing for an unknown or empty path', () => {
		expect(findOutlineItem(items, ['Module 9', 'Nope'])).toBeUndefined()
		expect(findOutlineItem(items, [])).toBeUndefined()
		expect(findOutlineItem(items, undefined)).toBeUndefined()
	})
})
