// Grading an assignment submission whose assignment tracks marks.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const api = vi.hoisted(() => ({ call: vi.fn(), success: vi.fn(), error: vi.fn() }))

vi.mock('frappe-ui', () => ({
	call: api.call,
	toast: { success: api.success, error: api.error },
	Button: defineComponent({
		props: ['disabled', 'loading', 'variant'],
		emits: ['click'],
		setup:
			(props, { emit, attrs, slots }) =>
			() =>
				h(
					'button',
					{ ...attrs, disabled: props.disabled, onClick: () => emit('click') },
					slots.default?.()
				),
	}),
	FormControl: defineComponent({
		props: ['modelValue', 'label', 'max', 'step', 'description', 'disabled'],
		emits: ['update:modelValue'],
		setup: (props, { emit, attrs }) => () =>
			h('input', {
				...attrs,
				'data-label': props.label,
				'data-description': props.description,
				'data-max': props.max,
				'data-step': props.step,
				disabled: props.disabled,
				value: props.modelValue,
				onInput: (e: Event) => emit('update:modelValue', (e.target as HTMLInputElement).value),
			}),
	}),
}))

import AssignmentObtainedMarks from '@/components/AssignmentObtainedMarks.vue'

// The app installs String.prototype.format with its translations.
String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

afterEach(() => {
	api.call.mockReset()
	api.success.mockReset()
	api.error.mockReset()
	vi.restoreAllMocks()
})

const mountWith = (
	maxMarks: number | null,
	submission = reactive({ name: 'SUB-1', status: 'Not Graded', obtained_marks: 0 as number | string }),
	passingPercentage: number | null = 40,
	locked = false
) => {
	const resource = { reload: vi.fn() }
	const wrapper = mount(AssignmentObtainedMarks, {
		props: {
			submission,
			assignment: { title: 'Essay', max_marks: maxMarks, passing_percentage: passingPercentage },
			resource,
			locked,
		},
		global: { mocks: { __: (s: string) => s } },
	})
	return { wrapper, submission, resource }
}

describe('AssignmentObtainedMarks', () => {
	it('is hidden when the assignment does not track marks', () => {
		expect(mountWith(0).wrapper.find('[data-testid="assignment-grading"]').exists()).toBe(false)
		expect(mountWith(null).wrapper.find('[data-testid="assignment-grading"]').exists()).toBe(false)
	})

	it('offers marks up to the maximum and states the passing percentage', () => {
		const input = mountWith(12.5).wrapper.find('input')
		expect(input.attributes('data-max')).toBe('12.5')
		expect(input.attributes('data-step')).toBe('0.01')
		expect(input.attributes('data-label')).toBe('Obtained marks (out of 12.5)')
		expect(input.attributes('data-description')).toContain('40%')
	})

	it('grades through the server at the entered marks, 0 included', async () => {
		api.call.mockResolvedValue({ status: 'Fail' })
		const { wrapper, submission, resource } = mountWith(20)
		await wrapper.find('input').setValue('0')
		expect(submission.obtained_marks).toBe('0')
		await wrapper.find('[data-testid="assignment-grade"]').trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith('lms.lms.grading.grade_submission', {
			submission: 'SUB-1',
			obtained_marks: 0,
		})
		expect(resource.reload).toHaveBeenCalled()
	})

	it('saves the comments with the grade, and says so only once saved', async () => {
		api.call.mockRejectedValueOnce(new Error('No'))
		const { wrapper } = mountWith(20)
		await wrapper.setProps({ comments: '<p>Check units.</p>' })
		await wrapper.find('input').setValue('12')
		await wrapper.find('[data-testid="assignment-grade"]').trigger('click')
		await flushPromises()
		expect(wrapper.emitted('graded')).toBeUndefined()
		api.call.mockResolvedValue({ status: 'Pass' })
		await wrapper.find('[data-testid="assignment-grade"]').trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenLastCalledWith('lms.lms.grading.grade_submission', {
			submission: 'SUB-1',
			obtained_marks: 12,
			comments: '<p>Check units.</p>',
		})
		expect(wrapper.emitted('graded')).toHaveLength(1)
	})

	it('offers Clear evaluation only on a graded submission, after confirming', async () => {
		expect(mountWith(20).wrapper.find('[data-testid="assignment-clear-evaluation"]').exists()).toBe(false)
		api.call.mockResolvedValue({ status: 'Not Graded' })
		const { wrapper } = mountWith(20, reactive({ name: 'SUB-1', status: 'Pass', obtained_marks: 12 }))
		vi.spyOn(window, 'confirm').mockReturnValue(false)
		await wrapper.find('[data-testid="assignment-clear-evaluation"]').trigger('click')
		expect(api.call).not.toHaveBeenCalled()
		vi.spyOn(window, 'confirm').mockReturnValue(true)
		await wrapper.find('[data-testid="assignment-clear-evaluation"]').trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith('lms.lms.grading.clear_evaluation', { submission: 'SUB-1' })
	})

	it('shows the server error when grading is refused', async () => {
		api.call.mockRejectedValue({ messages: ['Obtained marks (25) cannot exceed the max marks (20).'] })
		const { wrapper } = mountWith(20)
		await wrapper.find('[data-testid="assignment-grade"]').trigger('click')
		await flushPromises()
		expect(api.error).toHaveBeenCalledWith('Obtained marks (25) cannot exceed the max marks (20).')
	})

	it('is read-only when the grade is locked to someone else', () => {
		const { wrapper } = mountWith(20, reactive({ name: 'SUB-1', status: 'Pass', obtained_marks: 12 }), 40, true)
		expect(wrapper.find('input').attributes('disabled')).toBeDefined()
		for (const id of ['assignment-grade', 'assignment-clear-evaluation']) {
			expect(wrapper.find(`[data-testid="${id}"]`).attributes('disabled')).toBeDefined()
		}
	})
})
