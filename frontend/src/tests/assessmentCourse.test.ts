// An assessment's author-picked Course (lms/lms/assessment_course.py): the field on
// the quiz and exercise forms, and the lesson editor's picker with its course filter.
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const route = vi.hoisted(() => ({ params: {} as Record<string, string> }))
vi.mock('@/router', () => ({
	default: { currentRoute: { value: route } },
}))
vi.mock('@/components/Controls/Link.vue', () => ({
	default: defineComponent({
		props: ['modelValue', 'doctype', 'filters', 'label'],
		emits: ['update:modelValue'],
		setup:
			(props, { emit }) =>
			() =>
				h('select', {
					'data-doctype': props.doctype,
					'data-filters': JSON.stringify(props.filters ?? null),
					'data-label': props.label,
					onChange: (e: Event) =>
						emit('update:modelValue', (e.target as HTMLSelectElement).value),
				}),
	}),
}))
vi.mock('@/components/Controls/BooleanSwitch.vue', () => ({
	default: defineComponent({
		props: ['modelValue', 'label', 'size', 'description'],
		emits: ['update:modelValue'],
		setup:
			(props, { emit }) =>
			() =>
				h('input', {
					type: 'checkbox',
					'aria-label': props.label,
					checked: props.modelValue,
					onChange: (e: Event) =>
						emit('update:modelValue', (e.target as HTMLInputElement).checked),
				}),
	}),
}))

import AssessmentPicker from '@/components/AssessmentPicker.vue'
import AssessmentCourseField from '@/components/AssessmentCourseField.vue'

;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s
const mocks = { __: (s: string) => s }

describe('AssessmentPicker', () => {
	it("filters by the editor's course only when asked", async () => {
		route.params = { courseName: 'python-101' }
		const wrapper = mount(AssessmentPicker, {
			props: { doctype: 'LMS Quiz', label: 'Select a quiz' },
			global: { mocks },
		})
		const select = () => wrapper.get('select')
		expect(select().attributes('data-filters')).toBe('null')
		expect(select().attributes('data-label')).toBe('Select a quiz')
		await wrapper.get('input[aria-label="Filter by course"]').setValue(true)
		expect(JSON.parse(select().attributes('data-filters')!)).toEqual({
			course: 'python-101',
		})
	})

	it('offers no filter outside a course', () => {
		route.params = {}
		const wrapper = mount(AssessmentPicker, {
			props: { doctype: 'LMS Programming Exercise' },
			global: { mocks },
		})
		expect(wrapper.find('input').exists()).toBe(false)
	})
})

describe('AssessmentCourseField', () => {
	it('is an optional Course picker, emitting null when cleared', async () => {
		const wrapper = mount(AssessmentCourseField, {
			props: { modelValue: 'python-101', doctype: 'LMS Quiz' },
			global: {
				mocks,
				config: { globalProperties: { $pinia: reactive({}) as never } },
			},
		})
		const select = wrapper.get('select')
		expect(select.attributes('data-doctype')).toBe('LMS Course')
		expect(select.attributes('required')).toBeUndefined()
		await select.trigger('change')
		expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([null])
	})
})
