import { expect, it } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'
import BatchFreeze from '@/pages/Batches/components/gradebook/BatchFreeze.vue'

const open = async (props, archive = {}) => {
	const { frappe, requests } = installFrappe(() => message(archive))
	const wrapper = shallowMount(BatchFreeze, {
		props: {
			batch: 'b 1',
			frozen: false,
			incomplete: 0,
			buildWorkbook: async () => new TextEncoder().encode('PK').buffer,
			...props,
		},
		global: {
			plugins: [[FrappeVue, frappe]],
			mocks: { __: globalThis.__ },
		},
	})
	await flushPromises()
	const button = (label) =>
		wrapper
			.findAllComponents({ name: 'Button' })
			.find((each) => each.props('label') === label)
	return { wrapper, requests, button }
}

it('freezes, then sends the workbook for the archive', async () => {
	const { wrapper, requests } = await open({})
	wrapper.vm.format = 'zst'
	await wrapper.vm.run(wrapper.vm.freeze)
	const sent = requests.map((each) => [methodOf(each), JSON.parse(each.data)])
	expect(sent).toEqual([
		['lms.lms.gradebook.freeze_batch', { batch: 'b 1' }],
		[
			'lms.lms.batch_archive.build_archive',
			{ batch: 'b 1', fmt: 'zst', workbook: 'UEs=' },
		],
	])
	expect(wrapper.emitted('frozen')).toHaveLength(1)
})

it('waits until everything is graded', async () => {
	const { button } = await open({ incomplete: 2 })
	expect(button('Freeze batch').props('disabled')).toBe(true)
})

it.each([
	[{ ready: true, expires_on: '2027-01-03 10:00:00' }, 'until', 'Download'],
	[{ error: 'disk full' }, 'disk full', 'Build'],
	[{ building: true }, 'Building', null],
])('shows a frozen batch its archive: %o', async (archive, text, action) => {
	const { wrapper, button } = await open({ frozen: true }, archive)
	expect(wrapper.text()).toContain(text)
	for (const label of ['Download', 'Build'])
		expect(Boolean(button(`${label} archive`))).toBe(label === action)
	expect(button('Freeze batch')).toBeUndefined()
	wrapper.unmount()
})
