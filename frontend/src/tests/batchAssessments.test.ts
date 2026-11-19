// The batch settings' Evaluator, Opens and Closes columns and their edit dialog,
// and the programming exercise page's window notice (lms/lms/batch_assessment.py).
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'

const api = vi.hoisted(() => ({ fetch: vi.fn(), call: vi.fn() }))

vi.mock('frappe-ui', async () => {
	const { reactive, defineComponent, h } = await import('vue')
	return {
		createResource: (options: {
			url: string
			params?: Record<string, unknown>
			auto?: boolean
			makeParams?: () => Record<string, unknown>
		}) => {
			const resource = reactive({
				data: null as unknown,
				reload: async () => {
					resource.data = await api.fetch(
						options.url,
						options.makeParams?.() ?? options.params,
					)
				},
			})
			if (options.auto) resource.reload()
			return resource
		},
		call: api.call,
		toast: { success: vi.fn(), error: vi.fn() },
		Button: defineComponent({
			props: ['label', 'ariaLabel'],
			emits: ['click'],
			setup:
				(props, { emit, attrs }) =>
				() =>
					h(
						'button',
						{ ...attrs, onClick: (e: Event) => emit('click', e) },
						props.label,
					),
		}),
		Dialog: defineComponent({
			props: ['open'],
			setup:
				(props, { slots }) =>
				() =>
					props.open
						? h('div', { role: 'dialog' }, [
								slots.default?.(),
								slots.actions?.(),
							])
						: null,
		}),
		FormControl: defineComponent({
			props: ['modelValue', 'label'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit }) =>
				() =>
					h('input', {
						'aria-label': props.label,
						value: props.modelValue,
						onInput: (e: Event) =>
							emit('update:modelValue', (e.target as HTMLInputElement).value),
					}),
		}),
	}
})

vi.mock('@/components/Controls/MultiLink.vue', () => ({
	default: defineComponent({
		props: ['modelValue', 'searchParams', 'extraOptions'],
		setup: (props) => () =>
			h('select', {
				'data-query': props.searchParams?.query,
				'data-value': (props.modelValue || []).join(','),
				'data-labels': (props.extraOptions || [])
					.map((o: { label: string }) => o.label)
					.join(','),
			}),
	}),
}))

import BatchAssessmentSettingCell from '@/components/BatchAssessmentSettingCell.vue'
import AssessmentWindowNotice from '@/components/AssessmentWindowNotice.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}
;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s
const global = { mocks: { __: (s: string) => s } }

afterEach(() => {
	api.fetch.mockReset()
	api.call.mockReset()
})

const settings = [
	{
		assessment_type: 'LMS Assignment',
		assessment_name: 'essay',
		needs_evaluator: true,
		has_own_window: true,
		evaluators: ['ta@example.com', 'ravi@example.com'],
		evaluator_names: ['Tara Assistant', 'Ravi Kumar'],
		evaluator_name: 'Tara Assistant, Ravi Kumar',
		schedule_start: null,
		schedule_end: '2026-12-01 18:00:00',
		own_start: '2026-11-01 09:00:00',
		own_end: null,
		can_edit: true,
		can_choose_evaluator: true,
	},
	{
		assessment_type: 'LMS Programming Exercise',
		assessment_name: 'sorting',
		needs_evaluator: false,
		has_own_window: false,
		evaluators: [],
		evaluator_names: [],
		evaluator_name: null,
		schedule_start: null,
		schedule_end: null,
		own_start: null,
		own_end: null,
		can_edit: true,
		can_choose_evaluator: true,
	},
]

const cell = (batch: string, column: string, name: string, type: string) =>
	mount(BatchAssessmentSettingCell, {
		props: {
			batch,
			column,
			row: { assessment_type: type, assessment_name: name, title: name },
		},
		global,
	})

describe('BatchAssessmentSettingCell', () => {
	it('names the evaluator, or Automatic, and shows the times in force', async () => {
		api.fetch.mockResolvedValue(settings)
		const essay = (column: string) =>
			cell('B-1', column, 'essay', 'LMS Assignment')
		const evaluator = essay('setting_evaluator')
		await flushPromises()
		expect(api.fetch).toHaveBeenCalledWith(
			'lms.lms.batch_assessment.get_batch_assessment_settings',
			{ batch: 'B-1' },
		)
		expect(evaluator.text()).toBe('Tara Assistant, Ravi Kumar')
		expect(essay('setting_closes').text()).toBe('1 Dec')
		// No batch time: the assignment's own, muted.
		const opens = essay('setting_opens')
		expect(opens.text()).toBe('1 Nov')
		expect(opens.find('span').classes()).toContain('text-ink-gray-6')
		expect(opens.find('span').attributes('title')).toBe(
			"1 Nov 2026, 9:00 AM (the assessment's own schedule)",
		)
		expect(
			cell(
				'B-1',
				'setting_evaluator',
				'sorting',
				'LMS Programming Exercise',
			).text(),
		).toBe('Automatic')
		expect(
			cell(
				'B-1',
				'setting_title',
				'sorting',
				'LMS Programming Exercise',
			).text(),
		).toBe('sorting · Programming Exercise')
	})

	it('edits one assessment in a dialog and saves it for the batch', async () => {
		api.fetch.mockResolvedValue(settings)
		api.call.mockResolvedValue(settings)
		const wrapper = cell('B-2', 'setting_edit', 'essay', 'LMS Assignment')
		await flushPromises()
		await wrapper.get('[data-testid="batch-assessment-edit"]').trigger('click')
		const picker = wrapper.get('select')
		expect(picker.attributes('data-query')).toBe(
			'lms.lms.batch_assessment.search_graders',
		)
		expect(picker.attributes('data-value')).toBe(
			'ta@example.com,ravi@example.com',
		)
		expect(picker.attributes('data-labels')).toBe('Tara Assistant,Ravi Kumar')
		await wrapper
			.get('input[aria-label="Submissions Open"]')
			.setValue('2026-11-25 09:30:00')
		await wrapper.findAll('button').at(-1)!.trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.batch_assessment.save_batch_assessment_setting',
			{
				batch: 'B-2',
				assessment_type: 'LMS Assignment',
				assessment_name: 'essay',
				evaluators: ['ta@example.com', 'ravi@example.com'],
				schedule_start: '2026-11-25 09:30:00',
				schedule_end: '2026-12-01 18:00:00',
			},
		)
		expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
	})

	it('offers no evaluator picker for an assessment marked automatically', async () => {
		api.fetch.mockResolvedValue(settings)
		const wrapper = cell(
			'B-3',
			'setting_edit',
			'sorting',
			'LMS Programming Exercise',
		)
		await flushPromises()
		await wrapper.get('[data-testid="batch-assessment-edit"]').trigger('click')
		expect(wrapper.find('select').exists()).toBe(false)
		expect(wrapper.text()).toContain('Automatic: no one needs to mark it.')
	})
})

describe('BatchAssessmentSettingCell for staff who are not instructors', () => {
	it('lets them change only when an open assessment closes', async () => {
		api.fetch.mockResolvedValue(
			settings.map((row) => ({ ...row, can_choose_evaluator: false })),
		)
		api.call.mockResolvedValue(settings)
		const wrapper = cell('B-4', 'setting_edit', 'essay', 'LMS Assignment')
		await flushPromises()
		await wrapper.get('[data-testid="batch-assessment-edit"]').trigger('click')
		expect(wrapper.text()).not.toContain('Tara Assistant')
		expect(wrapper.find('input[aria-label="Submissions Open"]').exists()).toBe(
			false,
		)
		await wrapper
			.get('input[aria-label="Submissions Close"]')
			.setValue('2026-12-05 18:00:00')
		await wrapper.findAll('button').at(-1)!.trigger('click')
		await flushPromises()
		expect(api.call.mock.calls[0][1]).toMatchObject({
			schedule_end: '2026-12-05 18:00:00',
		})
	})

	it('offers no edit where the server says they cannot (a closed assessment)', async () => {
		api.fetch.mockResolvedValue(
			settings.map((row) => ({
				...row,
				can_choose_evaluator: false,
				can_edit: false,
			})),
		)
		const wrapper = cell('B-5', 'setting_edit', 'essay', 'LMS Assignment')
		await flushPromises()
		expect(wrapper.find('[data-testid="batch-assessment-edit"]').exists()).toBe(
			false,
		)
	})
})

describe('AssessmentWindowNotice', () => {
	it("says when the learner's window closed, and nothing without one", async () => {
		api.fetch.mockResolvedValue({
			enable_scheduling: 1,
			schedule_block_reason: 'ended',
			schedule_end_iso: '2026-11-20T18:00:00+05:30',
		})
		const notice = mount(AssessmentWindowNotice, {
			props: { doctype: 'LMS Programming Exercise', name: 'sorting' },
			global,
		})
		await flushPromises()
		expect(api.fetch).toHaveBeenCalledWith(
			'lms.lms.batch_assessment.get_my_window',
			{ doctype: 'LMS Programming Exercise', name: 'sorting' },
		)
		expect(notice.text()).toMatch(/^Submissions closed on /)
		api.fetch.mockResolvedValue({ enable_scheduling: 0 })
		const none = mount(AssessmentWindowNotice, {
			props: { doctype: 'LMS Programming Exercise', name: 'other' },
			global,
		})
		await flushPromises()
		expect(none.text()).toBe('')
	})
})
