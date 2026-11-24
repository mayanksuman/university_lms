// A batch's thumbnail, like a course's: an image (the batch's meta_image), or a
// colour (card_gradient), picked with the course's picker minus its icon.
// Kept apart from upstream's tests (FORK_GUIDELINES.md, section 1).
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

vi.stubGlobal('__', (text: string) => text)
;(String.prototype as any).format ??= function (
	this: string,
	...args: unknown[]
) {
	return this.replace(/{(\d+)}/g, (match, i) =>
		String(args[Number(i)] ?? match),
	)
}

import BatchCard from '@/pages/Batches/components/BatchCard.vue'
import CourseThumbnailPicker from '@/components/InlineEdit/CourseThumbnailPicker.vue'

const card = (batch: Record<string, unknown>) =>
	mount(BatchCard, {
		props: { batch: { title: 'B', instructors: [], ...batch }, to: '/b' },
		global: { stubs: { CardLink: true, CardInstructors: true, Tooltip: true } },
	})

describe('the batch card thumbnail', () => {
	it("shows the batch's image", () => {
		const img = card({ meta_image: '/files/b one.png' }).find('img')
		expect(img.attributes('src')).toBe('/files/b%20one.png')
	})

	it('shows its colour without an image', () => {
		const wrapper = card({ card_gradient: 'Green' })
		expect(wrapper.find('img').exists()).toBe(false)
		expect(wrapper.html()).toMatch(/green/i)
	})
})

describe('the thumbnail picker for a batch', () => {
	it('offers no icon', () => {
		const picker = (noIcon: boolean) =>
			mount(CourseThumbnailPicker, {
				props: { noIcon },
				global: {
					stubs: { Popover: true, Tooltip: true },
					mocks: { __: (t: string) => t },
				},
			})
		expect(picker(false).find('[aria-label="Thumbnail icon"]').exists()).toBe(
			true,
		)
		expect(picker(true).find('[aria-label="Thumbnail icon"]').exists()).toBe(
			false,
		)
	})
})
