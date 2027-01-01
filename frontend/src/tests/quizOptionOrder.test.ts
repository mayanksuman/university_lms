import { describe, expect, it } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import QuizQuestionView from '@/components/Quiz/QuizQuestionView.vue'
import OptionRow from '@/components/Assessment/OptionRow.vue'

const letters = (option_order?: number[]) =>
	shallowMount(QuizQuestionView, {
		props: {
			details: {
				name: 'q',
				question: 'Q',
				type: 'Choices',
				option_1: 'one',
				option_2: 'two',
				option_3: 'three',
				option_order,
			},
			number: 1,
			total: 1,
			showsAnswers: false,
			verdicts: [],
			selectedOptions: [1],
			answeredEarlier: false,
			isMarkedForReview: false,
			isChecking: false,
			isSubmitting: false,
			preview: false,
			modelValue: null,
		},
		global: { directives: { safeHtml: {} } },
	})
		.findAllComponents(OptionRow)
		.map((row) => [row.props('letter'), row.props('state')])

describe('quiz option order', () => {
	it('letters the options by the place the attempt shows them in', () => {
		// Option 1 is picked and shown last.
		expect(letters([7, 3, 2, 9, 1])).toEqual([
			['A', 'idle'],
			['B', 'idle'],
			['C', 'selected'],
		])
	})

	it('keeps the written order without one', () => {
		expect(letters()[0]).toEqual(['A', 'selected'])
	})
})
