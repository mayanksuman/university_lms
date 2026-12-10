// The assignment editor's grading fields: shown with the server's defaults, and
// sent only once set, so an untouched assignment saves as upstream's form does.
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { defineComponent, h, reactive } from 'vue'
import AssignmentGradingFields from '@/components/AssignmentGradingFields.vue'
import { gradingFields } from '@/utils/assignmentGrading'

const input = (testid: string) =>
	defineComponent({
		props: ['modelValue'],
		emits: ['update:modelValue'],
		setup:
			(props, { emit }) =>
			() =>
				h('input', {
					'data-testid': testid,
					value: props.modelValue,
					onInput: (e: Event) =>
						emit(
							'update:modelValue',
							Number((e.target as HTMLInputElement).value)
						),
				}),
	})

const mountWith = (assignment: Record<string, unknown>) =>
	mount(AssignmentGradingFields, {
		props: { assignment },
		global: {
			mocks: { __: (s: string) => s },
			stubs: {
				BooleanSwitch: true,
				MaxMarksInput: input('max'),
				PassingPercentageInput: input('passing'),
				RubricBuilder: true,
			},
		},
	})

describe('AssignmentGradingFields', () => {
	it("shows the server's defaults and sets a field only when edited", async () => {
		const assignment = reactive<Record<string, unknown>>({ title: 'Essay' })
		const wrapper = mountWith(assignment)
		expect(
			(wrapper.get('[data-testid="max"]').element as HTMLInputElement).value
		).toBe('0')
		expect(wrapper.find('[data-testid="passing"]').exists()).toBe(false)
		expect('max_marks' in assignment).toBe(false)
		await wrapper.get('[data-testid="max"]').setValue('20')
		expect(assignment.max_marks).toBe(20)
		expect(
			(wrapper.get('[data-testid="passing"]').element as HTMLInputElement).value
		).toBe('30')
	})

	it('copies only the grading fields a loaded assignment has', () => {
		expect(
			gradingFields({ title: 'Essay', max_marks: 20, passing_percentage: 40 })
		).toEqual({
			max_marks: 20,
			passing_percentage: 40,
		})
		expect(gradingFields({ title: 'Essay' })).toEqual({})
	})
})
