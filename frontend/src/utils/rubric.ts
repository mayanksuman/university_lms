// A rubric on an assignment, as LMS Assignment.rubric stores it (JSON), and the
// grading copy on a submission (rubric_scores). spec-assignment-rubric.md.

export interface RubricLevel {
	key: string
	label: string
	description: string
	marks: number
}

export interface RubricCriterion {
	key: string
	question: string
	description: string
	levels: RubricLevel[]
}

export interface Rubric {
	description: string
	criteria: RubricCriterion[]
}

export interface RubricScore {
	criterion: string
	criterion_question: string
	criterion_description: string
	level: string
	level_label: string
	level_description: string
	marks: number
	comment: string
}

const parse = <T>(value: unknown): T | null => {
	if (!value) return null
	if (typeof value !== 'string') return value as T
	try {
		return JSON.parse(value) as T
	} catch {
		return null
	}
}

export const parseRubric = (value: unknown): Rubric | null => {
	const rubric = parse<Rubric>(value)
	return rubric && Array.isArray(rubric.criteria) ? rubric : null
}

export const parseScores = (value: unknown): RubricScore[] => {
	const rows = parse<RubricScore[]>(value)
	return Array.isArray(rows) ? rows : []
}

const round = (n: number) => Math.round((Number(n) || 0) * 100) / 100

export const criterionMax = (criterion: RubricCriterion) =>
	Math.max(0, ...criterion.levels.map((level) => round(level.marks)))

export const rubricTotal = (rubric: Rubric | null) =>
	round((rubric?.criteria || []).reduce((sum, c) => sum + criterionMax(c), 0))

/** The rubric an assignment grades with: on, and with max marks. */
export const activeRubric = (
	assignment?: {
		use_rubric?: number | boolean
		max_marks?: number | null
		rubric?: unknown
	} | null
): Rubric | null =>
	assignment?.use_rubric && Number(assignment.max_marks) > 0
		? parseRubric(assignment.rubric)
		: null

/** A criterion's levels, highest first, each with its key: 1 for the highest,
 * 2 next, …; a last level worth 0 gets 0; only single digits. */
export const keyedLevels = (criterion: RubricCriterion) => {
	const levels = [...criterion.levels].sort((a, b) => b.marks - a.marks)
	return levels.map((level, index) => {
		const isZeroLast = index === levels.length - 1 && round(level.marks) === 0
		const key = isZeroLast ? '0' : index < 9 ? String(index + 1) : ''
		return { level, key }
	})
}

/** Why the editor can't save this rubric yet, or null. Mirrors lms/lms/rubric.py. */
export const rubricProblem = (assignment: {
	use_rubric?: number | boolean
	max_marks?: number | null
	rubric?: unknown
	group_work?: number | boolean
	max_group_marks?: number | null
}): string | null => {
	if (!assignment.use_rubric || !(Number(assignment.max_marks) > 0)) return null
	const rubric = parseRubric(assignment.rubric)
	if (!rubric?.criteria.length) return __('Add a criterion to the rubric.')
	for (const [i, c] of rubric.criteria.entries()) {
		if (!c.question?.trim())
			return __('Criterion {0} needs a question.').format(i + 1)
		if (c.levels.length < 2)
			return __('Criterion {0} needs at least 2 levels.').format(i + 1)
		if (
			c.levels.some(
				(l) =>
					!l.label?.trim() || !l.description?.trim() || !(Number(l.marks) >= 0)
			)
		)
			return __(
				'Each level of criterion {0} needs a label, a description and marks.'
			).format(i + 1)
	}
	const total = rubricTotal(rubric)
	// Group work: the rubric grades the group marks (lms/lms/group_work.py).
	const max = round(Number(assignment.group_work ? assignment.max_group_marks : assignment.max_marks))
	if (total !== max)
		return __('The rubric must add up to {0} (now {1}).').format(max, total)
	return null
}

/** How a clear reads: on an assignment without an end date it sends the work back for revision. */
// A Grade the server leaves Not Graded only waits for the tests (Manual + Automatic).
export const gradedMessage = (result?: { status?: string | null } | null) =>
	result?.status === 'Not Graded'
		? __('Manual part graded. The grade is complete once the tests have run.')
		: __('Graded')

export const clearAction = (
	assignment?: {
		enable_scheduling?: number | boolean
		schedule_end?: string | null
	} | null
) =>
	assignment?.enable_scheduling && assignment.schedule_end
		? {
				label: __('Clear evaluation'),
				confirm: __(
					'This deletes the grade, marks and rubric scores. Comments and PDF annotations are kept.'
				),
		  }
		: {
				label: __('Send back for revision'),
				confirm: __(
					'This deletes the current grade, marks and rubric scores. The learner can then change their answer and upload a new file, which replaces the current one and its annotations.'
				),
		  }

/** Before the panel saves a graded submission back to Not Graded with the status
 * dropdown (assignments without max marks), confirm the clear, as the buttons do. */
export const confirmStatusClear = (
	resource:
		| {
				originalDoc?: { status?: string } | null
				doc?: { status?: string } | null
		  }
		| null
		| undefined,
	assignment: Parameters<typeof clearAction>[0]
) =>
	!['Pass', 'Fail'].includes(resource?.originalDoc?.status ?? '') ||
	resource?.doc?.status !== 'Not Graded' ||
	window.confirm(clearAction(assignment).confirm)
