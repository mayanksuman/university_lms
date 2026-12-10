// The assignment editor's grading fields, which this fork adds. The form copies
// them from a loaded assignment only when it has them, so an assignment upstream's
// form knows nothing about saves exactly as before.
export const GRADING_FIELDS = [
	'max_marks',
	'passing_percentage',
	'use_rubric',
	'rubric',
	'group_work',
	'max_group_marks',
	'max_individual_marks',
] as const

export const gradingFields = (doc: Record<string, unknown>) =>
	Object.fromEntries(GRADING_FIELDS.filter((field) => field in doc).map((field) => [field, doc[field]]))
