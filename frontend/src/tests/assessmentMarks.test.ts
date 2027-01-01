import { describe, expect, it } from 'vitest'
import { reactive } from 'vue'
import { mount } from '@vue/test-utils'
import AssignmentMarksInput from '@/components/AssignmentMarksInput.vue'
import SubmissionMarks from '@/components/SubmissionMarks.vue'

describe('assignment marks', () => {
	it('passes or fails by the marks typed, and empty is not graded', async () => {
		const submission = reactive({ status: 'Not Graded', obtained_marks: 0 })
		const input = mount(AssignmentMarksInput, {
			props: {
				submission,
				assignment: { max_marks: 10, passing_percentage: 40 },
			},
		}).find('input')
		expect(input.element.value).toBe('')
		for (const [typed, status, marks] of [
			['4', 'Pass', 4],
			['3.5', 'Fail', 3.5],
			['0', 'Fail', 0],
			['', 'Not Graded', 0],
		]) {
			await input.setValue(typed)
			expect(submission).toEqual({ status, obtained_marks: marks })
		}
	})

	it('shows marks only once graded, and only when there are marks', () => {
		const text = (submission: object) =>
			mount(SubmissionMarks, { props: { submission } }).text()
		expect(text({ status: 'Fail', obtained_marks: 0, max_marks: 10 })).toBe(
			'0 of 10 marks'
		)
		expect(text({ status: 'Not Graded', max_marks: 10 })).toBe('')
		expect(text({ status: 'Pass', max_marks: 0 })).toBe('')
	})
})
