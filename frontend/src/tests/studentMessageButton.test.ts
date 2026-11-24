// The batch dashboard student sheet's Send message (StudentMessageButton). Kept apart
// from upstream's tests (FORK_GUIDELINES.md, section 1).
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'

vi.stubGlobal('__', (text: string) => text)
// frappe's translation layer adds String.prototype.format at runtime.
;(String.prototype as any).format ??= function (this: string, ...args: unknown[]) {
	return this.replace(/{(\d+)}/g, (match, i) => String(args[Number(i)] ?? match))
}

const { call } = vi.hoisted(() => ({ call: vi.fn() }))
vi.mock('frappe-ui', () => ({
	call,
	toast: { success: vi.fn(), error: vi.fn() },
	Button: defineComponent({
		props: ['label', 'disabled', 'loading'],
		emits: ['click'],
		setup: (props, { emit }) => () =>
			h('button', { disabled: props.disabled, onClick: () => emit('click') }, props.label),
	}),
	Dialog: defineComponent({
		props: ['open'],
		setup: (props, { slots }) => () =>
			props.open ? h('div', { role: 'dialog' }, [slots.default?.(), slots.actions?.()]) : null,
	}),
	FormControl: defineComponent({
		props: ['modelValue', 'label'],
		emits: ['update:modelValue'],
		setup: (props, { emit }) => () =>
			h('input', {
				'aria-label': props.label,
				value: props.modelValue,
				onInput: (e: Event) => emit('update:modelValue', (e.target as HTMLInputElement).value),
			}),
	}),
}))

import StudentMessageButton from '@/components/StudentMessageButton.vue'

const button = (wrapper: ReturnType<typeof mount>, label: string) =>
	wrapper.findAll('button').find((b) => b.text() === label)!

describe('StudentMessageButton', () => {
	it('sends the subject and message, only once both are written', async () => {
		call.mockResolvedValue({ sent_to: 'Sia Learner' })
		const wrapper = mount(StudentMessageButton, {
			props: { batch: 'B1', enrollment: 'E1', name: 'Sia Learner' },
			global: { mocks: { __: (t: string) => t } },
		})
		await button(wrapper, 'Send message').trigger('click')
		expect(button(wrapper, 'Send').attributes('disabled')).toBeDefined()
		await wrapper.get('input[aria-label="Subject"]').setValue('Hello')
		await wrapper.get('input[aria-label="Message"]').setValue('See you')
		await button(wrapper, 'Send').trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.student_message.send_student_message', {
			batch: 'B1',
			enrollment: 'E1',
			subject: 'Hello',
			message: 'See you',
		})
		expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
	})
})
