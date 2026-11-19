// A learner's marks on a graded submission.
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import SubmissionMarks from '@/components/SubmissionMarks.vue'

const render = (submission: Record<string, unknown> | null) =>
	mount(SubmissionMarks, {
		props: { submission },
		global: { mocks: { __: (s: string) => s } },
	})

describe('SubmissionMarks', () => {
	it('shows the marks against the ceiling stored on the submission', () => {
		const text = render({ status: 'Pass', obtained_marks: 17.5, max_marks: 20 }).text()
		expect(text).toContain('Marks')
		expect(text).toContain('17.5 / 20')
	})

	it('shows a programming exercise result too', () => {
		expect(render({ status: 'Failed', obtained_marks: 3.33, max_marks: 5 }).text()).toContain(
			'3.33 / 5'
		)
	})

	it('shows nothing before the submission is graded', () => {
		expect(render({ status: 'Not Graded', obtained_marks: 0, max_marks: 20 }).html()).not.toContain(
			'submission-marks'
		)
		expect(render({ status: '', obtained_marks: 0, max_marks: 5 }).html()).not.toContain(
			'submission-marks'
		)
	})

	it('shows nothing when marks are not tracked', () => {
		expect(render({ status: 'Pass', obtained_marks: 0, max_marks: 0 }).html()).not.toContain(
			'submission-marks'
		)
		expect(render(null).html()).not.toContain('submission-marks')
	})
})
