// Marking a quiz submission (spec-quiz-evaluation.md): only Open Ended marks go
// to the server, and the page shows who last marked it.
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ call: vi.fn() }))
const assigned = vi.hoisted(() => ({ name: null as string | null, params: [] as unknown[] }))
vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	return {
		call: api.call,
		// QuizMarkedBy's "Marking assigned to" (lms.lms.batch_assessment.get_assigned_evaluator).
		createResource: (options: { makeParams: () => unknown }) => {
			const resource = reactive({
				data: null as string | null,
				reload: () => {
					assigned.params.push(options.makeParams())
					resource.data = assigned.name
				},
			})
			return resource
		},
	}
})

import { saveQuizMarks } from '@/utils/quizMarking'
import QuizMarkedBy from '@/components/QuizMarkedBy.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

describe('saveQuizMarks', () => {
	it('sends only the Open Ended marks, then reloads', async () => {
		const reload = vi.fn()
		await saveQuizMarks({
			doc: {
				name: 'QS-1',
				result: [
					{ name: 'r1', question_type: 'Open Ended', marks: '3.5' },
					{ name: 'r2', question_type: 'Choices', marks: 1 },
				],
			},
			reload,
		})
		expect(api.call).toHaveBeenCalledWith('lms.lms.quiz_evaluation.mark_quiz_submission', {
			submission: 'QS-1',
			marks: { r1: 3.5 },
		})
		expect(reload).toHaveBeenCalled()
	})
})

describe('QuizMarkedBy', () => {
	const mountWith = (submission: Record<string, unknown>) =>
		mount(QuizMarkedBy, { props: { submission }, global: { mocks: { __: (s: string) => s } } })

	it('names who marked it and when', () => {
		const text = mountWith({
			evaluator: 'ta@example.com',
			evaluator_name: 'Tara Assistant',
			evaluated_on: '2026-11-20 10:30:00',
		}).text()
		expect(text).toBe('Marked by Tara Assistant on 20 Nov 2026, 10:30 AM')
	})

	it('shows nothing before anyone marked it', () => {
		expect(mountWith({ evaluator: null }).find('[data-testid="quiz-marked-by"]').exists()).toBe(false)
	})
})

describe('QuizMarkedBy for staff', () => {
	it("names who the learner's batch assigned to mark it", () => {
		assigned.name = 'Tara Assistant'
		const wrapper = mount(QuizMarkedBy, {
			props: { submission: { name: 'QS-9' } },
			global: {
				mocks: { __: (s: string) => s },
				provide: { $user: { data: { is_evaluator: true } } },
			},
		})
		expect(assigned.params).toContainEqual({ submission: 'QS-9' })
		expect(wrapper.get('[data-testid="quiz-marking-assigned"]').text()).toBe(
			'Marking assigned to Tara Assistant'
		)
		assigned.name = null
	})
})
