import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import QuizReview from '@/components/Quiz/QuizReview.vue'
import type { QuizReviewQuestion } from '@/types/quiz'

vi.stubGlobal('__', (value: string) => value)
String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

const question = (values: Partial<QuizReviewQuestion>): QuizReviewQuestion => ({
	question: 'Q',
	type: 'Choices',
	answer: '',
	is_correct: null,
	marks: 0,
	marks_out_of: 5,
	options: [],
	accepted: [],
	...values,
})

const review = (values: Partial<QuizReviewQuestion>) =>
	mount(QuizReview, {
		props: { questions: [question(values)] },
		global: {
			mocks: { __: (value: string) => value },
			directives: {
				safeHtml: (el: HTMLElement, { value }) => {
					el.innerHTML = value
				},
			},
		},
	})

describe('QuizReview', () => {
	it('marks the pick and the right answer, with its explanation', () => {
		const text = review({
			answer: 'Three',
			is_correct: false,
			options: [
				{ text: 'Three', correct: false, chosen: true, explanation: null },
				{ text: 'Four', correct: true, chosen: false, explanation: '2+2' },
			],
		}).text()
		expect(text).toMatch(/Incorrect.*0 of 5/s)
		expect(text).toMatch(/Three.*Your answer.*Four.*Correct answer.*2\+2/s)
	})

	it('shows a typed answer as text beside the accepted ones', () => {
		const wrapper = review({
			type: 'User Input',
			answer: '<b>x</b>',
			is_correct: false,
			accepted: ['y', 'z'],
		})
		expect(wrapper.text()).toContain('<b>x</b>')
		expect(wrapper.text()).toContain('y, z')
	})

	it('gives an open-ended answer no marks', () => {
		const text = review({
			type: 'Open Ended',
			answer: '<p>Essay</p>',
			marks: null,
		}).text()
		expect(text).toContain('Graded by your instructor')
		expect(text).not.toContain('of 5')
	})
})
