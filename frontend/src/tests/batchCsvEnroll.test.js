import { expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message } from './helpers/frappe'
import BatchCsvEnroll from '@/components/Enrollment/BatchCsvEnroll.vue'

it('enrolls each row by itself and keeps a failed one for the next try', async () => {
	let refuse = true
	const { requests, frappe } = installFrappe((req) => {
		const { email } = JSON.parse(req.data)
		if (email === 'b@x.com' && refuse) throw new Error('No seats left')
		return message({ replaced: email === 'a@x.com' ? 'OLD-1' : null })
	})
	const wrapper = mount(BatchCsvEnroll, {
		props: { batch: 'B' },
		global: {
			plugins: [[FrappeVue, frappe]],
			mocks: { __: globalThis.__ },
			stubs: {
				FormShell: {
					template: '<div><slot /><slot name="actions" /></div>',
				},
			},
		},
	})
	const input = wrapper.find('input[type=file]')
	Object.defineProperty(input.element, 'files', {
		value: [
			{
				text: async () =>
					'Email,Name\na@x.com,"Rao, Asha"\n\nb@x.com,Bo\n',
			},
		],
	})
	await input.trigger('change')
	await flushPromises()
	const enroll = () =>
		wrapper
			.findAll('button')
			.find(
				(b) =>
					b.text().startsWith('Enroll') &&
					b.text().includes('learners')
			)
	expect(enroll().text()).toBe('Enroll 2 learners')
	await enroll().trigger('click')
	await flushPromises()
	expect(JSON.parse(requests[0].data)).toMatchObject({
		batch: 'B',
		full_name: 'Rao, Asha',
		roll_number: '',
	})
	expect(wrapper.text()).toContain('Roll number was OLD-1')
	expect(enroll().text()).toBe('Enroll 1 learners')
	refuse = false
	await enroll().trigger('click')
	await flushPromises()
	expect(requests).toHaveLength(3)
	expect(enroll()).toBeUndefined()
	expect(wrapper.emitted('enrolled')).toHaveLength(2)
})
