// fork: the course's optional code: set on its Settings tab, shown below the title on its card.
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'

const form = vi.hoisted(() => ({
	resource: { doc: null as any },
	meta: {},
	markDirty: vi.fn(),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ user: null }) }))
vi.mock('@/composables/useRecordForm', () => ({ injectCourseForm: () => form }))
vi.mock('@/composables/useFlowChanges', () => ({
	useCourseFlowChanges: vi.fn(),
}))
vi.mock('@/composables/useCourseActions', () => ({ COURSE_ACTIONS: Symbol() }))
vi.mock('@/pages/Courses/CoursePublishSettings.vue', () => ({ default: { template: '<i />' } }))
vi.mock('@/components/InlineEdit/CourseThumbnailPicker.vue', () => ({
	default: { template: '<i />' },
}))
vi.mock('@/components/InlineEdit/PeopleGroup.vue', () => ({ default: { template: '<i />' } }))
vi.mock('@/components/InlineEdit/SearchPreview.vue', () => ({ default: { template: '<i />' } }))
vi.mock('@/components/InlineEdit/SettingField.vue', () => ({
	default: {
		props: ['label', 'modelValue'],
		emits: ['update:modelValue'],
		template:
			'<input :data-label="label" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
	},
}))

import CourseCard from '@/components/CourseCard.vue'
import CourseForm from '@/pages/Courses/CourseForm.vue'

describe('the course code', () => {
	it('is shown, and a change waits for the form to save', async () => {
		form.resource.doc = reactive({ name: 'ml', course_code: 'CE 101' })
		const wrapper = mount(CourseForm, {
			props: { course: { data: {} } as any },
			global: {
				mocks: { __: (globalThis as any).__ },
				provide: { $user: { data: {} } },
			},
		})
		const input = wrapper.get<HTMLInputElement>('[data-label="Course code"]')
		expect(input.element.value).toBe('CE 101')
		await input.setValue('CE 102')
		expect(form.resource.doc.course_code).toBe('CE 102')
		expect(form.markDirty).toHaveBeenCalled()
	})
	it('is below the title on the card, and absent when there is none', () => {
		const card = (course: object) =>
			mount(CourseCard, {
				props: { course: { title: 'Machine Learning', ...course } },
				global: {
					mocks: { __: (globalThis as any).__ },
					stubs: { CardLink: { template: '<a><slot /></a>' }, CardInstructors: true },
				},
			})
		const belowTitle = (course: object) =>
			card(course).get('h3').element.parentElement?.nextElementSibling
		expect(belowTitle({ course_code: 'CE 101' })?.textContent?.trim()).toBe('CE 101')
		expect(belowTitle({ course_code: null })).toBeNull()
	})
})
