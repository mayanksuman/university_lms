// Fork: the batch gradebook's rules, as pure functions. The server only sends raw marks
// (lms/lms/gradebook.py); the Gradebook tab, the learner's card and the spreadsheet all
// work the finals out here.

import Decimal from 'decimal.js'

export type MarkState = 'graded' | 'not_graded' | 'none'

export interface Mark {
	state: MarkState
	obtained: number | null
	maximum: number
	passed: boolean | null
}

export interface GradebookAssessment {
	row: string
	type: string
	name: string
	title: string
	group: string | null
	pass_fail: boolean
	max_marks?: number
	/** Anyone in the batch has been graded on it, or its window has closed. */
	in_play?: boolean
}

export interface GradeGroup {
	name: string
	weight: number
	best_of: number
}

export interface GroupResult {
	obtained: number
	maximum: number
	weight: number
	counted: Set<string>
	incomplete: boolean
}

export interface StudentResult {
	groups: Record<string, GroupResult>
	obtained: number
	maximum: number
	incomplete: boolean
	error: boolean
}

export type Cell = 'graded' | 'ng' | 'not_submitted' | 'blank'

const EPSILON = 1e-6

/**
 * Marks are worked out in decimal (decimal.js), not binary floating point: in binary,
 * 10% of 0 plus 90% of 55 is 49.50000000000001 and 2.135 is 2.13499…. 34 significant
 * digits, as IEEE decimal128. A division by 3 or 7 is inexact in decimal too, so a
 * value is kept to 9 decimals (`kept`) before it is shown or rounded up; that drops the
 * error in the 30th digit and never moves a real mark.
 */
export const Dec = Decimal.clone({
	precision: 34,
	rounding: Decimal.ROUND_HALF_UP,
})
export const dec = (value: Decimal.Value): Decimal => new Dec(value)
export const kept = (value: Decimal): Decimal => value.toDecimalPlaces(9)

/** The final as shown: to one decimal, halves up, never above its maximum. */
export const roundFinal = (
	obtained: Decimal.Value,
	maximum: Decimal.Value
): number =>
	Dec.min(kept(dec(maximum)), kept(dec(obtained)).toDecimalPlaces(1)).toNumber()

/** Two decimals, halves up (2.135 is 2.14). */
export const round2 = (value: number): number =>
	dec(value).toDecimalPlaces(2).toNumber()

export const formatMark = (value: number | null | undefined): string =>
	value == null ? '' : String(round2(value))

function percentOf(
	mark: Mark | undefined,
	assessment: GradebookAssessment
): Decimal | null {
	if (!mark || mark.state !== 'graded') return null
	if (assessment.pass_fail || !mark.maximum) return dec(mark.passed ? 100 : 0)
	return dec(mark.obtained ?? 0)
		.div(mark.maximum)
		.times(100)
}

export function cellOf(
	mark: Mark | undefined,
	assessment: Pick<GradebookAssessment, 'in_play'>
): Cell {
	if (mark?.state === 'graded') return 'graded'
	if (mark?.state === 'not_graded') return 'ng'
	return assessment.in_play ? 'not_submitted' : 'blank'
}

function countedDecimal(
	mark: Mark | undefined,
	assessment: GradebookAssessment
): Decimal | null {
	const cell = cellOf(mark, assessment)
	if (cell === 'graded') return percentOf(mark, assessment)
	return cell === 'not_submitted' ? dec(0) : null
}

/** The percentage that counts towards the final, or null when the item is left out (NG, not reached). */
export function countedPercent(
	mark: Mark | undefined,
	assessment: GradebookAssessment
): number | null {
	const percent = countedDecimal(mark, assessment)
	return percent && kept(percent).toNumber()
}

/** N: best_of, or every item when best_of is 0 or more than the items. */
export const countedPerStudent = (group: GradeGroup, items: number): number =>
	group.best_of > 0 && group.best_of < items ? group.best_of : items

/** A group's obtained and maximum in decimal: the best N percentages, each worth weight / N. */
export function bestOf(
	weight: number,
	n: number,
	percents: { row: string; percent: Decimal }[]
): { obtained: Decimal; maximum: Decimal; counted: Set<string> } {
	const slot = n ? dec(weight).div(n) : dec(0)
	const used = [...percents]
		.sort((a, b) => b.percent.comparedTo(a.percent))
		.slice(0, n)
	return {
		obtained: used.reduce(
			(sum, v) => sum.plus(slot.times(v.percent).div(100)),
			dec(0)
		),
		maximum: slot.times(used.length),
		counted: new Set(used.map((v) => v.row)),
	}
}

function groupParts(
	group: GradeGroup,
	items: GradebookAssessment[],
	marksOf: (row: string) => Mark | undefined
) {
	const values: { row: string; percent: Decimal }[] = []
	let incomplete = false
	for (const item of items) {
		const percent = countedDecimal(marksOf(item.row), item)
		if (percent == null) incomplete = true
		else values.push({ row: item.row, percent })
	}
	const n = countedPerStudent(group, items.length)
	return { ...bestOf(group.weight, n, values), incomplete }
}

const asResult = (
	group: GradeGroup,
	parts: ReturnType<typeof groupParts>
): GroupResult => ({
	obtained: kept(parts.obtained).toNumber(),
	maximum: kept(parts.maximum).toNumber(),
	weight: group.weight,
	counted: parts.counted,
	incomplete: parts.incomplete,
})

export interface WeightsCheck {
	total: number
	weighted: boolean
	ok: boolean
}

/** Weights are all 0 (unweighted) or total exactly 100. */
export function weightsCheck(groups: GradeGroup[]): WeightsCheck {
	const total = round2(
		groups.reduce((sum, g) => sum + (Number(g.weight) || 0), 0)
	)
	return { total, weighted: total > 0, ok: total === 0 || total === 100 }
}

/** The groups that count towards the final, each with its items. */
export function weightedGroups(
	groups: GradeGroup[],
	assessments: GradebookAssessment[]
) {
	return groups
		.filter((g) => g.weight > 0)
		.map((group) => ({
			group,
			items: assessments.filter((a) => a.group === group.name),
		}))
}

/** One student: the groups, the final, Incomplete, and the per-student check. */
export function finalMarks(
	groups: GradeGroup[],
	assessments: GradebookAssessment[],
	marksOf: (row: string) => Mark | undefined
): StudentResult {
	const results: Record<string, GroupResult> = {}
	let obtained = dec(0)
	let maximum = dec(0)
	let incomplete = false
	for (const { group, items } of weightedGroups(groups, assessments)) {
		const parts = groupParts(group, items, marksOf)
		results[group.name] = asResult(group, parts)
		obtained = obtained.plus(parts.obtained)
		maximum = maximum.plus(parts.maximum)
		incomplete ||= parts.incomplete
	}
	const error =
		obtained.gt(maximum.plus(EPSILON)) ||
		maximum.gt(100 + EPSILON) ||
		(!incomplete && maximum.minus(100).abs().gt(EPSILON))
	if (error)
		console.error('Gradebook: a final failed its check', {
			results,
			obtained: obtained.toString(),
			maximum: maximum.toString(),
		})
	return {
		groups: results,
		obtained: roundFinal(obtained, maximum),
		maximum: kept(maximum).toNumber(),
		incomplete,
		error,
	}
}

export interface GradebookData {
	groups: GradeGroup[]
	assessments: GradebookAssessment[]
	/** row -> student -> mark */
	marks: Record<string, Record<string, Mark>>
}

/** Every student's result, or null when the weights don't make a final (unweighted or failing the check). */
export function computeGradebook(
	data: GradebookData,
	students: string[]
): Record<string, StudentResult> | null {
	const check = weightsCheck(data.groups)
	if (!check.weighted || !check.ok) return null
	const out: Record<string, StudentResult> = {}
	for (const student of students) {
		out[student] = finalMarks(
			data.groups,
			data.assessments,
			(row) => data.marks[row]?.[student]
		)
	}
	return out
}

const NOUNS: Record<string, [string, string]> = {
	'LMS Quiz': ['quiz', 'quizzes'],
	'LMS Assignment': ['assignment', 'assignments'],
	'LMS Programming Exercise': ['exercise', 'exercises'],
	'LMS External Assessment': ['exam', 'exams'],
}

function itemNoun(items: GradebookAssessment[], count: number): string {
	const types = new Set(items.map((i) => i.type))
	const [one, many] =
		types.size === 1
			? NOUNS[[...types][0]] || ['item', 'items']
			: ['item', 'items']
	return count === 1 ? __(one) : __(many)
}

/** The rules in plain language. */
export function rulesText(
	groups: GradeGroup[],
	assessments: GradebookAssessment[]
): string[] {
	const check = weightsCheck(groups)
	if (!check.weighted) return [__('No weights set: original scores are shown.')]
	const lines: string[] = []
	for (const group of groups) {
		const items = assessments.filter((a) => a.group === group.name)
		if (!(group.weight > 0)) {
			lines.push(
				__('{0}: shown only, not part of the final grade.').format(group.name)
			)
			continue
		}
		const n = countedPerStudent(group, items.length)
		lines.push(
			n < items.length
				? __(
						'{0}: {1}% of the final grade, from the best {2} of {3} {4}.'
				  ).format(
						group.name,
						String(round2(group.weight)),
						String(n),
						String(items.length),
						itemNoun(items, items.length)
				  )
				: __('{0}: {1}% of the final grade, from all {2} {3}.').format(
						group.name,
						String(round2(group.weight)),
						String(items.length),
						itemNoun(items, items.length)
				  )
		)
	}
	const ungrouped = assessments.filter(
		(a) => !groups.some((g) => g.name === a.group)
	)
	if (ungrouped.length) {
		lines.push(
			__('Not graded towards the final: {0}.').format(
				ungrouped.map((a) => a.title).join(', ')
			)
		)
	}
	lines.push(
		__(
			'Each score is converted to a percentage first. Marks are shown out of the work graded so far. Work marked NG (not graded yet) is not counted against you. A missed item counts as 0% once its submission window has closed or anyone has been graded on it. The final is given to one decimal place.'
		)
	)
	lines.push(
		check.ok
			? __('Total: {0}% ✓').format(String(check.total))
			: __('Total: {0}% ✗ (must be 100%)').format(String(check.total))
	)
	return lines
}

/** Columns in export order: grouped items group by group, ungrouped ones last. */
export function orderedAssessments(
	groups: GradeGroup[],
	assessments: GradebookAssessment[]
): GradebookAssessment[] {
	const names = groups.map((g) => g.name)
	return [
		...names.flatMap((name) => assessments.filter((a) => a.group === name)),
		...assessments.filter((a) => !a.group || !names.includes(a.group)),
	]
}
