// The rubric's frontend (spec-assignment-rubric.md §6): helpers, the editor's
// builder, the grading panel and the learner views.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const api = vi.hoisted(() => ({
	call: vi.fn(),
	success: vi.fn(),
	error: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	call: api.call,
	toast: { success: api.success, error: api.error },
	Button: defineComponent({
		props: ['disabled', 'loading', 'variant', 'size'],
		emits: ['click'],
		setup:
			(props, { emit, attrs, slots }) =>
			() =>
				h(
					'button',
					{ ...attrs, disabled: props.disabled, onClick: () => emit('click') },
					[slots.icon?.(), slots.default?.()]
				),
	}),
	FormControl: defineComponent({
		props: [
			'modelValue',
			'label',
			'type',
			'options',
			'disabled',
			'placeholder',
		],
		emits: ['update:modelValue'],
		setup:
			(props, { emit, attrs }) =>
			() =>
				props.type === 'select'
					? h(
							'select',
							{
								...attrs,
								disabled: props.disabled,
								value: props.modelValue,
								onChange: (e: Event) =>
									emit(
										'update:modelValue',
										(e.target as HTMLSelectElement).value
									),
							},
							props.options.map((o: { label: string; value: string }) =>
								h('option', { value: o.value }, o.label)
							)
					  )
					: h('input', {
							...attrs,
							'data-label': props.label,
							type: props.type === 'checkbox' ? 'checkbox' : 'text',
							disabled: props.disabled,
							checked: props.type === 'checkbox' ? props.modelValue : undefined,
							value: props.type === 'checkbox' ? undefined : props.modelValue,
							onInput: (e: Event) =>
								emit('update:modelValue', (e.target as HTMLInputElement).value),
							onChange: (e: Event) =>
								props.type === 'checkbox' &&
								emit(
									'update:modelValue',
									(e.target as HTMLInputElement).checked
								),
					  }),
	}),
}))

import {
	clearAction,
	confirmStatusClear,
	keyedLevels,
	rubricProblem,
	type Rubric,
} from '@/utils/rubric'
import RubricBuilder from '@/components/RubricBuilder.vue'
import RubricGrading from '@/components/RubricGrading.vue'
import GradedRubric from '@/components/GradedRubric.vue'
import RubricPreview from '@/components/RubricPreview.vue'
import AssignmentObtainedMarks from '@/components/AssignmentObtainedMarks.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}
;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s
const global = { mocks: { __: (s: string) => s } }

afterEach(() => {
	vi.clearAllMocks()
	vi.restoreAllMocks()
})

const level = (key: string, marks: number) => ({
	key,
	label: key,
	description: `${key} work`,
	marks,
})
// Adds up to 20: 12 + 8.
const RUBRIC: Rubric = {
	description: 'How it is judged.',
	criteria: [
		{
			key: 'c1',
			question: 'Argument',
			description: '',
			levels: [level('c1-low', 0), level('c1-high', 12)],
		},
		{
			key: 'c2',
			question: 'Style',
			description: '',
			levels: [level('c2-low', 4), level('c2-high', 8)],
		},
	],
}
const assignmentWith = (extra = {}) => ({
	use_rubric: 1,
	max_marks: 20,
	rubric: JSON.stringify(RUBRIC),
	...extra,
})

describe('rubric helpers', () => {
	it('keys levels highest first, a 0-mark last level 0, single digits only', () => {
		const many = {
			...RUBRIC.criteria[0],
			levels: Array.from({ length: 11 }, (_, i) => level(`l${i}`, i)),
		}
		expect(keyedLevels(many).map((k) => k.key)).toEqual([
			'1',
			'2',
			'3',
			'4',
			'5',
			'6',
			'7',
			'8',
			'9',
			'',
			'0',
		])
		expect(
			keyedLevels(RUBRIC.criteria[1]).map((k) => [k.key, k.level.key])
		).toEqual([
			['1', 'c2-high'],
			['2', 'c2-low'],
		])
	})

	it('says why a rubric can not be saved yet, and nothing when it can', () => {
		expect(rubricProblem(assignmentWith())).toBeNull()
		expect(rubricProblem(assignmentWith({ max_marks: 25 }))).toContain(
			'add up to 25 (now 20)'
		)
		expect(
			rubricProblem(assignmentWith({ rubric: { criteria: [] } }))
		).toContain('Add a criterion')
		expect(
			rubricProblem(assignmentWith({ use_rubric: 0, max_marks: 25 }))
		).toBeNull()
	})

	it('names the clear by whether the assignment has an end date', () => {
		expect(
			clearAction({ enable_scheduling: 1, schedule_end: '2026-12-01 10:00' })
				.label
		).toBe('Clear evaluation')
		expect(clearAction({ enable_scheduling: 0 }).label).toBe(
			'Send back for revision'
		)
		expect(clearAction({}).confirm).toContain('replaces the current one')
	})

	it('confirms only a graded submission set back to Not Graded', () => {
		const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
		const resource = (from: string, to: string) => ({
			originalDoc: { status: from },
			doc: { status: to },
		})
		expect(confirmStatusClear(resource('Not Graded', 'Pass'), {})).toBe(true)
		expect(confirmStatusClear(resource('Pass', 'Fail'), {})).toBe(true)
		expect(confirm).not.toHaveBeenCalled()
		expect(confirmStatusClear(resource('Pass', 'Not Graded'), {})).toBe(false)
		expect(confirm).toHaveBeenCalledOnce()
	})
})

describe('RubricBuilder', () => {
	it('starts a rubric when turned on and shows its total against max marks', async () => {
		const assignment = reactive<Record<string, unknown>>({ max_marks: 10 })
		const wrapper = mount(RubricBuilder, { props: { assignment }, global })
		await wrapper.find('input[type="checkbox"]').setValue(true)
		expect(assignment.use_rubric).toBe(1)
		expect(wrapper.findAll('[data-testid="rubric-criterion"]')).toHaveLength(1)
		expect(wrapper.findAll('[data-testid="rubric-level"]')).toHaveLength(2)
		expect(wrapper.get('[data-testid="rubric-total"]').text()).toBe(
			'Total 0 / 10'
		)
		expect(wrapper.find('[data-testid="rubric-problem"]').exists()).toBe(true)
	})

	it('edits a loaded rubric in place, so the form saves it', async () => {
		const assignment = reactive<Record<string, unknown>>(assignmentWith())
		const wrapper = mount(RubricBuilder, { props: { assignment }, global })
		expect(wrapper.find('[data-testid="rubric-problem"]').exists()).toBe(false)
		await wrapper.find('[data-label="Criterion 1"]').setValue('Reasoning')
		expect((assignment.rubric as Rubric).criteria[0].question).toBe('Reasoning')
		await wrapper.find('[aria-label="Move down"]').trigger('click')
		expect((assignment.rubric as Rubric).criteria.map((c) => c.key)).toEqual([
			'c2',
			'c1',
		])
	})
})

describe('RubricGrading', () => {
	const mountPanel = (
		submission: Record<string, unknown>,
		props: Record<string, unknown> = {}
	) => {
		const resource = { reload: vi.fn() }
		const wrapper = mount(RubricGrading, {
			props: {
				assignment: assignmentWith(),
				submission: reactive(submission),
				resource,
				...props,
			},
			global,
		})
		return { wrapper, resource }
	}
	const selects = (wrapper: ReturnType<typeof mount>) =>
		wrapper.findAll('select')

	it('lists keyed levels and grades once every criterion has one', async () => {
		api.call.mockResolvedValue({})
		const { wrapper, resource } = mountPanel({
			name: 'SUB-1',
			status: 'Not Graded',
		})
		expect(
			selects(wrapper)[0]
				.findAll('option')
				.map((o) => o.text())
		).toEqual(['Pick a level', '1 — c1-high (12)', '0 — c1-low (0)'])
		const grade = wrapper.get('[data-testid="rubric-grade"]')
		expect(grade.attributes('disabled')).toBeDefined()
		await selects(wrapper)[0].setValue('c1-high')
		await selects(wrapper)[1].setValue('c2-low')
		await wrapper.findAll('input')[1].setValue('Thin.')
		expect(wrapper.get('[data-testid="rubric-marks"]').text()).toBe(
			'Marks: 16 / 20'
		)
		await grade.trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith('lms.lms.grading.grade_submission', {
			submission: 'SUB-1',
			rubric_scores: [
				{ criterion: 'c1', level: 'c1-high', comment: '' },
				{ criterion: 'c2', level: 'c2-low', comment: 'Thin.' },
			],
		})
		expect(resource.reload).toHaveBeenCalled()
	})

	it('saves the overall comments with the grade', async () => {
		api.call.mockResolvedValue({})
		const { wrapper } = mountPanel(
			{ name: 'SUB-1', status: 'Not Graded' },
			{ comments: '<p>Overall fine.</p>' }
		)
		await selects(wrapper)[0].setValue('c1-high')
		await selects(wrapper)[1].setValue('c2-low')
		await wrapper.get('[data-testid="rubric-grade"]').trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.grading.grade_submission',
			expect.objectContaining({ comments: '<p>Overall fine.</p>' })
		)
		expect(wrapper.emitted('graded')).toHaveLength(1)
	})

	it('pre-selects stored picks that still exist, and writes comments into the stored rows', async () => {
		const rows = [
			{ criterion: 'c1', level: 'c1-high', comment: 'Strong.' },
			{ criterion: 'c2', level: 'gone', comment: '' },
		]
		const submission = {
			name: 'SUB-1',
			status: 'Pass',
			rubric_scores: JSON.stringify(rows),
		}
		const { wrapper } = mountPanel(submission)
		expect((selects(wrapper)[0].element as HTMLSelectElement).value).toBe(
			'c1-high'
		)
		expect((selects(wrapper)[1].element as HTMLSelectElement).value).toBe('')
		await wrapper.findAll('input')[0].setValue('Very strong.')
		const props = wrapper.props('submission') as { rubric_scores: string }
		expect(JSON.parse(props.rubric_scores)[0].comment).toBe('Very strong.')
	})

	it('keeps a changed pick while a comment is typed on a graded criterion', async () => {
		const { wrapper } = mountPanel({
			name: 'SUB-1',
			status: 'Pass',
			rubric_scores: [
				{ criterion: 'c1', level: 'c1-high', comment: '' },
				{ criterion: 'c2', level: 'c2-low', comment: '' },
			],
		})
		await selects(wrapper)[0].setValue('c1-low')
		await wrapper.findAll('input')[1].setValue('Thin.')
		expect((selects(wrapper)[0].element as HTMLSelectElement).value).toBe('c1-low')
	})

	it('before close disables picks and grading but not comments; locked disables all', () => {
		const before = mountPanel(
			{ name: 'SUB-1', status: 'Pass' },
			{ opensOn: '1 Dec 2026' }
		).wrapper
		expect(
			selects(before).every((s) => s.attributes('disabled') !== undefined)
		).toBe(true)
		expect(
			before
				.findAll('input')
				.every((i) => i.attributes('disabled') === undefined)
		).toBe(true)
		expect(
			before.get('[data-testid="rubric-clear"]').attributes('disabled')
		).toBeDefined()
		const locked = mountPanel(
			{ name: 'SUB-1', status: 'Pass' },
			{ locked: true }
		).wrapper
		expect(
			locked
				.findAll('input')
				.every((i) => i.attributes('disabled') !== undefined)
		).toBe(true)
	})

	it('sends back for revision after confirming, on an assignment without an end date', async () => {
		api.call.mockResolvedValue({})
		vi.spyOn(window, 'confirm').mockReturnValue(true)
		const { wrapper } = mountPanel({ name: 'SUB-1', status: 'Pass' })
		const clear = wrapper.get('[data-testid="rubric-clear"]')
		expect(clear.text()).toBe('Send back for revision')
		await clear.trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith('lms.lms.grading.clear_evaluation', {
			submission: 'SUB-1',
		})
	})
})

describe('learner views and the free-form panel', () => {
	it('shows the current rubric while it is active', () => {
		expect(
			mount(RubricPreview, {
				props: { assignment: assignmentWith() },
				global,
			}).text()
		).toContain('c1-high (12)')
		const off = mount(RubricPreview, {
			props: { assignment: assignmentWith({ use_rubric: 0 }) },
			global,
		})
		expect(off.find('[data-testid="rubric-preview"]').exists()).toBe(false)
	})

	it('shows the graded rubric and who graded it', () => {
		const rows = [
			{
				criterion: 'c1',
				criterion_question: 'Argument',
				level_label: 'High',
				level_description: 'Clear',
				marks: 12,
				comment: 'Strong.',
			},
		]
		const text = mount(GradedRubric, {
			props: {
				submission: {
					status: 'Pass',
					rubric_scores: JSON.stringify(rows),
					evaluator: 't@x.com',
					evaluator_name: 'Tara',
					evaluated_on: '2026-11-20 10:30:00',
				},
			},
			global,
		}).text()
		expect(text).toContain('High (12) — Clear')
		expect(text).toContain('Strong.')
		expect(text).toContain('Graded by Tara on 20 Nov 2026, 10:30 AM')
	})

	it('hides the free-form marks input while the rubric is on', () => {
		const props = {
			submission: { name: 'SUB-1', status: 'Not Graded' },
			resource: { reload: vi.fn() },
		}
		const on = mount(AssignmentObtainedMarks, {
			props: { ...props, assignment: assignmentWith() },
			global,
		})
		expect(on.find('[data-testid="assignment-grading"]').exists()).toBe(false)
		const off = mount(AssignmentObtainedMarks, {
			props: { ...props, assignment: assignmentWith({ use_rubric: 0 }) },
			global,
		})
		expect(off.find('[data-testid="assignment-grading"]').exists()).toBe(true)
	})
})
