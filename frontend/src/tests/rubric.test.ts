import { expect, it } from 'vitest'
import { reactive } from 'vue'
import { mount } from '@vue/test-utils'
import RubricGrading from '@/components/RubricGrading.vue'
import { keyedLevels, rubricProblem, type Rubric } from '@/utils/rubric'

const criterion = (key: string, ...marks: number[]) => ({
	key,
	question: `How is ${key}?`,
	description: '',
	levels: marks.map((n) => ({
		key: `${key}${n}`,
		label: `L${n}`,
		description: 'Does this',
		marks: n,
	})),
})
const rubric: Rubric = {
	description: '',
	criteria: [criterion('style', 0, 2, 4), criterion('logic', 0, 6)],
}

it('sets the grade from the levels picked, and none is not graded', async () => {
	const submission = reactive({ status: 'Not Graded', rubric_scores: null })
	const assignment = { max_marks: 10, passing_percentage: 50 }
	const wrapper = mount(RubricGrading, {
		props: { rubric, submission, assignment },
		global: { mocks: { __: globalThis.__ } },
	})
	const pick = (key: string, level: string) =>
		(
			wrapper.vm as unknown as {
				change: (key: string, values: { level: string }) => void
			}
		).change(key, { level })
	pick('style', 'style2')
	await wrapper.vm.$nextTick()
	expect(wrapper.text()).toContain('Pick a level on every criterion.')
	pick('logic', 'logic6')
	expect(submission).toMatchObject({ status: 'Pass', obtained_marks: 8 })
	expect(JSON.parse(submission.rubric_scores!)).toEqual([
		{ criterion: 'style', level: 'style2', comment: '' },
		{ criterion: 'logic', level: 'logic6', comment: '' },
	])
	pick('style', '')
	pick('logic', '')
	expect(submission).toMatchObject({ status: 'Not Graded', obtained_marks: 0 })
})

it('numbers levels from the highest, and says why a rubric cannot be saved', () => {
	const keys = keyedLevels(rubric.criteria[0]).map(({ key }) => key)
	expect(keys).toEqual(['1', '2', '0'])
	const problem = (max_marks: number) =>
		rubricProblem({ use_rubric: 1, max_marks, rubric })
	expect(problem(10)).toBeNull()
	expect(problem(12)).toBe('The rubric must add up to 12 (now 10).')
})
