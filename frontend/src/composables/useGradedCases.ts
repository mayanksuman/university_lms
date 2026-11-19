// fork: staff opening someone else's programming exercise submission see every
// case it was graded on, the hidden ones whole, from the server's staff-only
// lms.lms.exercise_grading.get_graded_cases. The learner's own page never asks:
// it shows their Run on the visible cases and a count of the graded ones.
import { call } from 'frappe-ui'
import { watch, type Ref } from 'vue'
import type { TestCaseResult } from '@/components/ProgrammingExercises/ExerciseTestCases.vue'

type GradedCase = {
	idx: number
	hidden: number
	input: string
	expected_output: string | null
	output: string | null
	status: string
}

export function useGradedCases(options: {
	submission: () => string | null | undefined
	ownsSubmission: () => boolean
	results: Ref<TestCaseResult[]>
}) {
	watch(
		() => [options.submission(), options.ownsSubmission()] as const,
		async ([name, owns]) => {
			if (!name || name === 'new' || owns) return
			// Refused for the learner (their user can land after the submission).
			const rows: GradedCase[] | null = await call(
				'lms.lms.exercise_grading.get_graded_cases',
				{ submission: name },
			).catch(() => null)
			if (!Array.isArray(rows) || name !== options.submission()) return
			options.results.value = rows.map((row) => ({
				idx: row.idx,
				status: row.status === 'Passed' ? 'Passed' : 'Failed',
				// Shown whole: the panel keeps a hidden case to its verdict, which is
				// for the learner; staff need the input, answer and output.
				hidden: 0,
				input: row.input,
				output: row.output ?? '',
				expected_output: row.expected_output,
				elapsed: null,
			}))
		},
		{ immediate: true },
	)
}
