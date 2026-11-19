// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { isSafeExternalUrl, toPdfLink } from '@/utils/pdfLinks'

// A 600 × 800 page, PDF space flipped to viewport space (origin at top left),
// as pdf.js's viewport.convertToViewportRectangle does at scale 1.
const W = 600
const H = 800
const flip = ([x1, y1, x2, y2]: number[]) => [x1, H - y1, x2, H - y2]

const link = (extra: Record<string, unknown>) => ({
	id: '12R',
	subtype: 'Link',
	rect: [60, 720, 180, 760], // PDF space: x 60–180, y 720–760 from the bottom
	...extra,
})

describe('pdf links', () => {
	it('turns a named destination into an internal link, placed from the top left', () => {
		const l = toPdfLink(link({ dest: 'slide:ahp' }), flip, W, H, 'x')
		expect(l).toMatchObject({ id: '12R', kind: 'internal', dest: 'slide:ahp' })
		expect(l!.left).toBeCloseTo(0.1)
		expect(l!.top).toBeCloseTo(0.05) // 800 − 760 = 40 from the top
		expect(l!.width).toBeCloseTo(0.2)
		expect(l!.height).toBeCloseTo(0.05)
	})

	it('keeps an explicit destination as it is', () => {
		const dest = [{ num: 7, gen: 0 }, { name: 'Fit' }]
		expect(toPdfLink(link({ dest }), flip, W, H, 'x')).toMatchObject({
			kind: 'internal',
			dest,
		})
	})

	it('turns http, https and mailto into external links', () => {
		for (const url of [
			'https://www.iitj.ac.in',
			'http://example.org/a',
			'mailto:someone@example.org',
		]) {
			expect(toPdfLink(link({ url }), flip, W, H, 'x')).toMatchObject({
				kind: 'external',
				url,
			})
		}
	})

	it('turns a relative path into a file link', () => {
		expect(
			toPdfLink(
				link({ unsafeUrl: 'practice_set/practice_set.pdf#topic-1.1' }),
				flip,
				W,
				H,
				'x'
			)
		).toMatchObject({
			kind: 'file',
			path: 'practice_set/practice_set.pdf#topic-1.1',
		})
	})

	it('drops unsafe schemes and non-link annotations', () => {
		expect(
			toPdfLink(link({ unsafeUrl: 'javascript:alert(1)' }), flip, W, H, 'x')
		).toBeNull()
		expect(
			toPdfLink(link({ unsafeUrl: 'file:///etc/passwd' }), flip, W, H, 'x')
		).toBeNull()
		expect(
			toPdfLink(link({ url: 'javascript:alert(1)' }), flip, W, H, 'x')
		).toBeNull()
		expect(toPdfLink(link({}), flip, W, H, 'x')).toBeNull()
		expect(
			toPdfLink({ subtype: 'Widget', rect: [0, 0, 10, 10] }, flip, W, H, 'x')
		).toBeNull()
	})

	it('drops zero-size links and uses the fallback id', () => {
		expect(
			toPdfLink(link({ dest: 'a', rect: [5, 5, 5, 9] }), flip, W, H, 'x')
		).toBeNull()
		expect(
			toPdfLink({ ...link({ dest: 'a' }), id: undefined }, flip, W, H, 'p3-0')!
				.id
		).toBe('p3-0')
	})

	it('accepts only http, https and mailto as safe', () => {
		expect(isSafeExternalUrl('https://a.org')).toBe(true)
		expect(isSafeExternalUrl('ftp://a.org')).toBe(false)
		expect(isSafeExternalUrl('video/x.mp4')).toBe(false)
		expect(isSafeExternalUrl('javascript:void(0)')).toBe(false)
	})
})
