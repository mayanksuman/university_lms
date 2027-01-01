import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import CourseThumbnailPicker from '@/components/InlineEdit/CourseThumbnailPicker.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import BatchCard from '@/pages/Batches/components/BatchCard.vue'

it('a batch picks a colour without icons', () => {
	const icons = (noIcon: boolean) =>
		mount(CourseThumbnailPicker, {
			props: { noIcon, tint: 'Red' },
			global: { mocks: { __: globalThis.__ }, stubs: { Popover: true } },
		}).find('[aria-label="Thumbnail icon"]')
	expect(icons(false).exists()).toBe(true)
	expect(icons(true).exists()).toBe(false)
})

it("a batch's card shows its image", () => {
	const wrapper = mount(BatchCard, {
		props: {
			batch: {
				name: 'B',
				title: 'B',
				meta_image: '/files/a b.png',
				instructors: [],
			},
		},
		global: {
			mocks: { __: globalThis.__ },
			directives: { prefetch: {} },
			stubs: { CardLink: true, CardInstructors: true, CourseThumbnail: true },
		},
	})
	expect(wrapper.find('course-thumbnail-stub').attributes('image')).toBe(
		'/files/a%20b.png'
	)
})
