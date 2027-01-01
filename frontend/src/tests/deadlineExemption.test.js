import { expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'
import DeadlineExemption from '@/components/DeadlineExemption.vue'

const open = async (states) => {
	const { frappe, requests } = installFrappe(() => message(states))
	const wrapper = mount(DeadlineExemption, {
		props: { batch: 'b1', enrollment: 'e1', assessment: 'quiz:q1' },
		global: {
			plugins: [[FrappeVue, frappe]],
			mocks: { __: globalThis.__ },
		},
	})
	await flushPromises()
	return { wrapper, requests }
}

it('reopens a closed assessment for the student', async () => {
	const { wrapper, requests } = await open({
		'quiz:q1': { open_until: null, can_reopen: true },
	})
	await wrapper.find('button').trigger('click')
	await flushPromises()
	const sent = requests.find((each) =>
		methodOf(each).endsWith('reopen_assessment')
	)
	expect(JSON.parse(sent.data)).toEqual({
		batch: 'b1',
		enrollment: 'e1',
		assessment: 'quiz:q1',
	})
})

it('says until when it is open', async () => {
	const { wrapper } = await open({
		'quiz:q1': { open_until: '2027-01-02 14:35:00', can_reopen: false },
	})
	expect(wrapper.text()).toBe('Open until 14:35')
	expect(wrapper.find('button').exists()).toBe(false)
})

it('shows nothing to staff who cannot reopen it', async () => {
	const { wrapper } = await open({})
	expect(wrapper.text()).toBe('')
})
