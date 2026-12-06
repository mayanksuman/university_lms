// A grader moves on to the next ungraded submission of the assignment and batch.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'

const state = vi.hoisted(() => ({
	next: null as string | null,
	params: null as unknown,
	push: vi.fn(),
}))

vi.mock('frappe-ui', async () => {
	const { defineComponent, h } = await import('vue')
	return {
		Button: defineComponent({
			props: ['disabled'],
			emits: ['click'],
			setup:
				(p, { slots, emit }) =>
				() =>
					h('button', { disabled: p.disabled, onClick: () => emit('click') }, [
						slots.default?.(),
					]),
		}),
		createResource: (options: { makeParams: () => unknown }) => {
			const r = reactive({
				data: null as string | null,
				reload: () => {
					state.params = options.makeParams()
					r.data = state.next
				},
			})
			return r
		},
	}
})
vi.mock('@/router', () => ({ default: { push: state.push } }))

import NextUngradedButton from '@/components/NextUngradedButton.vue'

const mountButton = async (next: string | null, dirty = false) => {
	state.next = next
	const wrapper = mount(NextUngradedButton, {
		props: { assignmentID: 'ASG 1', submission: 'SUB-1', dirty },
		global: { mocks: { __: (m: string) => m } },
	})
	await flushPromises()
	return wrapper
}

describe('NextUngradedButton', () => {
	it('opens the next ungraded submission', async () => {
		const wrapper = await mountButton('SUB-7')
		expect(state.params).toEqual({ submission: 'SUB-1' })
		await wrapper.get('button').trigger('click')
		expect(state.push).toHaveBeenCalledWith({
			name: 'AssignmentSubmission',
			params: { assignmentID: 'ASG 1', submissionName: 'SUB-7' },
		})
	})

	it('waits for unsaved changes to be saved', async () => {
		const wrapper = await mountButton('SUB-7', true)
		expect(wrapper.get('button').attributes('disabled')).toBeDefined()
	})

	it('is not there when nothing else waits', async () => {
		const wrapper = await mountButton(null)
		expect(wrapper.find('button').exists()).toBe(false)
	})
})
