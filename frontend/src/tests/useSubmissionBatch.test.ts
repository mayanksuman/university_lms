import { beforeEach, describe, expect, it, vi } from 'vitest'

const route = vi.hoisted(() => ({
	value: { query: {} as Record<string, unknown> },
}))
vi.mock('@/router', () => ({ default: { currentRoute: route } }))

import { submissionBatch, withBatch } from '@/composables/useSubmissionBatch'

describe('useSubmissionBatch', () => {
	beforeEach(() => {
		route.value = { query: {} }
	})

	it('reads the batch the page was opened for', () => {
		expect(submissionBatch()).toBeUndefined()
		route.value = { query: { batch: 'aiml-d' } }
		expect(submissionBatch()).toBe('aiml-d')
		route.value = { query: { batch: ['a', 'b'] } }
		expect(submissionBatch()).toBeUndefined()
	})

	it("adds the batch to a batch page's links, keeping their query", () => {
		const quiz = { name: 'QuizPage', params: { quizID: 'q1' } }
		expect(withBatch(quiz, 'aiml-d')).toEqual({
			...quiz,
			query: { batch: 'aiml-d' },
		})
		expect(withBatch({ ...quiz, query: { x: '1' } }, 'aiml-d').query).toEqual({
			x: '1',
			batch: 'aiml-d',
		})
		expect(withBatch(quiz, null)).toBe(quiz)
	})
})
