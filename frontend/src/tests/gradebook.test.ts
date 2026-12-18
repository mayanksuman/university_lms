import { describe, expect, it } from 'vitest'
import {
	cellOf,
	computeGradebook,
	rulesText,
	round2,
	roundFinal,
	weightsCheck,
	type GradebookAssessment,
	type GradeGroup,
	type Mark,
} from '@/utils/gradebook'
import { describe as stats, percentileInc } from '@/utils/gradebookStats'
import {
	absoluteScale,
	cohenScale,
	distribution,
	GRADE_SCALE_REFERENCES,
	gradeOf,
	jenksBreaks,
	meanSdScale,
	METHODS,
	naturalBreaksScale,
	percentileScale,
	referencesOf,
	type Grade,
} from '@/utils/gradeScales'
import * as XLSX from 'xlsx'
import {
	buildCsv,
	buildSheets,
	archiveWorkbook,
	checkedFile,
	type ExportInput,
} from '@/utils/gradebookExport'

const item = (
	row: string,
	type: string,
	group: string | null,
	pass_fail = false
): GradebookAssessment => ({
	row,
	type,
	name: row,
	title: row,
	group,
	pass_fail,
})
const graded = (obtained: number, maximum = 10): Mark => ({
	state: 'graded',
	obtained,
	maximum,
	passed: null,
})
const NG: Mark = {
	state: 'not_graded',
	obtained: null,
	maximum: 10,
	passed: null,
}
const NONE: Mark = { state: 'none', obtained: null, maximum: 10, passed: null }

// The worked example of spec §5.2.
const groups: GradeGroup[] = [
	{ name: 'Quizzes', weight: 40, best_of: 3 },
	{ name: 'Assignments', weight: 60, best_of: 0 },
]
const assessments = [
	...['Q1', 'Q2', 'Q3', 'Q4'].map((r) => item(r, 'LMS Quiz', 'Quizzes')),
	...['A1', 'A2', 'A3'].map((r) => item(r, 'LMS Assignment', 'Assignments')),
]
const data = (marks: Record<string, Mark>) => ({
	groups,
	assessments,
	marks: Object.fromEntries(
		Object.entries(marks).map(([row, m]) => [row, { s: m }])
	),
})
const mid = {
	Q1: graded(8),
	Q2: graded(6),
	Q3: NONE,
	Q4: NONE,
	A1: graded(7),
	A2: NG,
	A3: NONE,
}
const end = {
	Q1: graded(8),
	Q2: graded(6),
	Q3: graded(9),
	Q4: graded(0),
	A1: graded(7),
	A2: graded(5),
	A3: graded(6),
}
const r2 = (x: number) => round2(x)

describe('gradebook rules', () => {
	it('mid-semester: marks so far, never rescaled', () => {
		const s = computeGradebook(data(mid), ['s'])!.s
		expect([
			r2(s.groups.Quizzes.obtained),
			r2(s.groups.Quizzes.maximum),
		]).toEqual([18.67, 26.67])
		expect([
			r2(s.groups.Assignments.obtained),
			r2(s.groups.Assignments.maximum),
		]).toEqual([14, 20])
		expect([r2(s.obtained), r2(s.maximum), s.incomplete, s.error]).toEqual([
			32.7,
			46.67,
			true,
			false,
		])
	})

	it('end of semester: complete, out of 100, best 3 of 4', () => {
		const s = computeGradebook(data(end), ['s'])!.s
		expect(r2(s.groups.Quizzes.obtained)).toBe(30.67)
		expect([...s.groups.Quizzes.counted].sort()).toEqual(['Q1', 'Q2', 'Q3'])
		expect(r2(s.groups.Assignments.obtained)).toBe(36)
		expect([r2(s.obtained), r2(s.maximum), s.incomplete]).toEqual([
			66.7,
			100,
			false,
		])
	})

	it('grading the NG item raises the final; the rules stay', () => {
		const s = computeGradebook(data({ ...mid, A2: graded(5) }), ['s'])!.s
		expect([r2(s.obtained), r2(s.maximum)]).toEqual([42.7, 66.67])
	})

	it('an item in play counts 0 for whoever missed it', () => {
		const marks = { Q1: { a: graded(10), b: NONE } }
		const result = computeGradebook(
			{
				groups: [{ name: 'Quizzes', weight: 100, best_of: 0 }],
				assessments: [item('Q1', 'LMS Quiz', 'Quizzes')],
				marks,
			},
			['a', 'b']
		)!
		expect([result.b.obtained, result.b.maximum]).toEqual([0, 100])
		expect(cellOf(NONE, true)).toBe('not_submitted')
		expect(cellOf(NONE, false)).toBe('blank')
		expect(cellOf(NG, true)).toBe('ng')
	})

	it('an item nobody submitted counts 0 once its window has closed', () => {
		const run = (window_closed: boolean) =>
			computeGradebook(
				{
					groups: [{ name: 'Work', weight: 100, best_of: 0 }],
					assessments: [
						item('A1', 'LMS Assignment', 'Work'),
						{ ...item('A2', 'LMS Assignment', 'Work'), window_closed },
					],
					marks: { A1: { a: graded(8) }, A2: { a: NONE } },
				},
				['a']
			)!.a
		const open = run(false)
		expect([r2(open.obtained), r2(open.maximum), open.incomplete]).toEqual([
			40, 50, true,
		])
		const closed = run(true)
		expect([r2(closed.obtained), r2(closed.maximum), closed.incomplete]).toEqual(
			[40, 100, false]
		)
	})

	it('gives the final to one decimal, halves up, never above its maximum', () => {
		expect([0, 0.04, 32.67, 84.95, 68.66, 72.25].map((v) => roundFinal(v, 100))).toEqual(
			[0, 0, 32.7, 85, 68.7, 72.3]
		)
		expect(roundFinal(46.66, 46.67)).toBe(46.67)
		expect(roundFinal(99.96, 100)).toBe(100)
	})

	it('floating point noise never moves a mark', () => {
		// 10% of 0/40 plus 90% of 23/40 is 51.75, so 51.8; binary floating point
		// gives 51.74999999999999, which would round to 51.7.
		const s = computeGradebook(
			{
				groups: [
					{ name: 'A', weight: 10, best_of: 0 },
					{ name: 'B', weight: 90, best_of: 0 },
				],
				assessments: [
					item('A1', 'LMS Assignment', 'A'),
					item('B1', 'LMS Assignment', 'B'),
				],
				marks: {
					A1: { s: graded(0, 40) },
					B1: { s: graded(23, 40) },
				},
			},
			['s']
		)!.s
		expect([s.obtained, s.maximum, s.error]).toEqual([51.8, 100, false])
		// Stored as 2.13499…, 4.01499…: halves still round up.
		expect([2.135, 4.015, 2.675, 1.005].map(round2)).toEqual([
			2.14, 4.02, 2.68, 1.01,
		])
	})

	it('pass / fail items count 100 or 0', () => {
		const pf = item('L1', 'LMS Assignment', 'Labs', true)
		const result = computeGradebook(
			{
				groups: [{ name: 'Labs', weight: 100, best_of: 0 }],
				assessments: [pf],
				marks: {
					L1: {
						a: { state: 'graded', obtained: null, maximum: 0, passed: true },
						b: { state: 'graded', obtained: null, maximum: 0, passed: false },
					},
				},
			},
			['a', 'b']
		)!
		expect([result.a.obtained, result.b.obtained]).toEqual([100, 0])
	})

	it('no final unless the weights total 100', () => {
		expect(
			computeGradebook(
				{ ...data(end), groups: [{ name: 'Quizzes', weight: 90, best_of: 0 }] },
				['s']
			)
		).toBeNull()
		expect(
			computeGradebook(
				{ ...data(end), groups: groups.map((g) => ({ ...g, weight: 0 })) },
				['s']
			)
		).toBeNull()
		expect(weightsCheck([{ name: 'Q', weight: 90, best_of: 0 }])).toEqual({
			total: 90,
			weighted: true,
			ok: false,
		})
		expect(
			rulesText(
				[{ name: 'Q', weight: 90, best_of: 0 }],
				[item('Q1', 'LMS Quiz', 'Q')]
			).at(-1)
		).toBe('Total: 90% ✗ (must be 100%)')
	})

	it('says the rules in words', () => {
		const lines = rulesText(
			[...groups, { name: 'Extra', weight: 0, best_of: 0 }],
			[...assessments, item('X', 'LMS Quiz', null)]
		)
		expect(lines[0]).toBe(
			'Quizzes: 40% of the final grade, from the best 3 of 4 quizzes.'
		)
		expect(lines[1]).toBe(
			'Assignments: 60% of the final grade, from all 3 assignments.'
		)
		expect(lines[2]).toBe('Extra: shown only, not part of the final grade.')
		expect(lines[3]).toBe('Not graded towards the final: X.')
		expect(lines.at(-1)).toBe('Total: 100% ✓')
		expect(rulesText([], assessments)).toEqual([
			'No weights set: original scores are shown.',
		])
		const mixed = rulesText(
			[{ name: 'All', weight: 100, best_of: 0 }],
			[item('a', 'LMS Quiz', 'All'), item('b', 'LMS Assignment', 'All')]
		)
		expect(mixed[0]).toBe('All: 100% of the final grade, from all 2 items.')
	})
})

describe('statistics', () => {
	it('matches the spreadsheet definitions', () => {
		const d = stats([1, 2, 3, 4, 10])
		expect(d.n).toBe(5)
		expect(d.mean).toBe(4)
		expect(d.median).toBe(3)
		expect(d.sd).toBeCloseTo(3.5355339, 6)
		expect(d.se).toBeCloseTo(1.5811388, 6)
		expect(d.skew).toBeCloseTo(1.6970563, 6)
		expect(d.kurt).toBeCloseTo(3.152, 6)
		expect(stats([5]).sd).toBeNull()
		expect(stats([1, 2]).skew).toBeNull()
		expect(stats([1, 2, 3]).kurt).toBeNull()
		expect(
			percentileInc([10, 20, 30, 40, 50, 60, 70, 80, 90, 100], 0.95)
		).toBeCloseTo(95.5, 9)
	})
})

const DEFAULT: Grade[] = [
	['A', 10],
	['A-', 9],
	['B', 8],
	['B-', 7],
	['C', 6],
	['C-', 5],
	['D', 4],
	['E', 3],
	['F', 0],
].map(([grade, grade_point]) => ({
	grade: grade as string,
	grade_point: grade_point as number,
	is_fail: grade === 'F',
	min_marks: 0,
}))
const three: Grade[] = DEFAULT.slice(0, 2).concat(DEFAULT[8])

describe('grade scales', () => {
	it('absolute: equal bands from L, F below L', () => {
		const c = absoluteScale(DEFAULT, 33)
		expect(c.slice(0, 2)).toEqual([91.63, 83.25])
		expect(c[7]).toBe(33)
		expect(c[8]).toBe(0)
	})

	it('mean ± SD: half-SD steps, F starts at the lowest pass cutoff', () => {
		const finals = [40, 50, 60, 70, 80]
		const sigma = Math.sqrt(250)
		expect(meanSdScale(three, finals)).toEqual([
			60,
			round2(60 - 0.5 * sigma),
			0,
		])
		const full = meanSdScale(DEFAULT, finals)
		expect(full[0]).toBe(round2(60 + 1.5 * sigma))
		expect(full[7]).toBe(round2(60 - 2 * sigma))
	})

	it('natural breaks split between the clusters', () => {
		const finals = [30, 33, 35, 55, 58, 80, 82, 85]
		expect(jenksBreaks(finals, 3)).toEqual([30, 55, 80])
		expect(naturalBreaksScale(three, finals)).toEqual([80, 55, 0])
	})

	it('cohen: fail at 0.6 × P95', () => {
		const finals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
		const c = cohenScale(three, finals)
		expect(c[1]).toBe(round2(0.6 * 95.5))
		expect(c[0]).toBe(round2(95.5 - (95.5 - 57.3) / 2))
	})

	it('percentile quotas', () => {
		const finals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
		expect(percentileScale(three, finals, [20, 30, 50])).toEqual([90, 60, 0])
		expect(() => percentileScale(three, finals, [20, 30, 40])).toThrow()
	})

	it('cutoffs are clamped and never increase', () => {
		for (const c of [
			meanSdScale(DEFAULT, [99, 100, 100]),
			absoluteScale(DEFAULT, 33),
		]) {
			expect(
				c.every((v, i) => v >= 0 && v <= 100 && (i === 0 || v <= c[i - 1]))
			).toBe(true)
			expect(c.at(-1)).toBe(0)
		}
	})

	it('grades: top down, on the 2-decimal value', () => {
		const grades = [
			{ ...three[0], min_marks: 80 },
			{ ...three[1], min_marks: 50 },
			{ ...three[2], min_marks: 0 },
		]
		expect(gradeOf(79.996, grades)?.grade).toBe('A')
		expect(gradeOf(50, grades)?.grade).toBe('A-')
		expect(gradeOf(49.99, grades)?.grade).toBe('F')
		const d = distribution([90, 60, 10], grades)
		expect(d.counts).toEqual({ A: 1, 'A-': 1, F: 1 })
		expect([d.passed, d.failed, d.averagePoint]).toEqual([2, 1, round2(19 / 3)])
	})

	it('every method cites its research, as links', () => {
		for (const m of METHODS) {
			const refs = referencesOf(m.method)
			expect(refs.length).toBeGreaterThan(0)
			for (const ref of refs) expect(ref.url).toMatch(/^https:\/\//)
		}
		expect(
			GRADE_SCALE_REFERENCES.filter((r) => !r.url.includes('doi.org')).map(
				(r) => r.id
			)
		).toEqual([3, 11])
	})
})

describe('spreadsheet export', () => {
	const students = [{ student: 's', full_name: 'Asha, Rao', roll: '21CS042' }]
	const input = (
		marks: Record<string, Mark>,
		extra: Partial<ExportInput> = {}
	): ExportInput => {
		const d = data(marks)
		return {
			title: 'Batch',
			...d,
			students,
			results: computeGradebook(d, ['s']),
			...extra,
		}
	}
	const sheet = (sheets: ReturnType<typeof buildSheets>, name: string) =>
		sheets.find(([n]) => n === name)?.[1] as Record<
			string,
			{ t: string; v: unknown; f?: string }
		>

	it('writes the §7.1 formulas with their values', () => {
		const sheets = buildSheets(input(mid), 'xlsx')
		expect(sheets.map(([n]) => n)).toEqual([
			'Gradebook',
			'Marks',
			'Settings',
			'Class Statistics',
		])
		const book = sheet(sheets, 'Gradebook')
		expect(book.A3.v).toBe(1) // S.No.
		// Nested header: a group over Obtained / Out of; single columns span both rows.
		expect([book.D1.v, book.D2.v, book.E2.v]).toEqual([
			'Quizzes',
			'Obtained',
			'Out of',
		])
		expect([book.H1.v, book.H2.v, book.I2.v]).toEqual([
			'Final',
			'Obtained',
			'Out of',
		])
		const merges = (book as unknown as { '!merges': unknown[] })['!merges']
		expect(merges).toContainEqual({ s: { r: 0, c: 3 }, e: { r: 0, c: 4 } }) // Quizzes
		expect(merges).toContainEqual({ s: { r: 0, c: 0 }, e: { r: 1, c: 0 } }) // S.No.
		expect(book.D3.f).toBe(
			'Settings!$F$2*IF(COUNT(Marks!L3:O3)>=3,SUMPRODUCT(LARGE(Marks!L3:O3,{1,2,3})),SUM(Marks!L3:O3))/100'
		)
		expect(book.E3.f).toBe(
			'Settings!$F$2*MIN(COUNT(Marks!L3:O3),Settings!$E$2)'
		)
		expect(book.F3.f).toBe('Settings!$F$3*SUM(Marks!P3:R3)/100') // all items count
		expect(round2(book.D3.v as number)).toBe(18.67)
		expect([book.H3.f, book.I3.f, book.J3.f]).toEqual([
			'MIN(I3,ROUND(ROUND(D3+F3,9),1))',
			'E3+G3',
			'100-I3',
		])
		expect(round2(book.I3.v as number)).toBe(46.67)
		// Marks: the 7 items' marks in C–I, an empty column J, their percentages in K–Q.
		const marks = sheet(sheets, 'Marks')
		expect([marks.A1.v, marks.A3.v, marks.B3.v]).toEqual([
			'S.No.',
			1,
			'Asha, Rao',
		])
		expect(marks.L1.v).toBe('Q1 (%)')
		expect(marks.L2.v).toBe(100) // a percentage's maximum
		expect(marks.K1).toBeUndefined() // the gap column
		expect(marks.D1.v).toBe('Q1') // the maximum is in row 2, not the header
		expect(marks.D2.v).toBe(10)
		expect(buildCsv(input(mid)).split('\r\n')[0]).toContain('Q1 (/10)') // CSV has no row 2
		expect(marks.L3.f).toBe('IF(D3="","",D3/D$2*100)')
		expect(marks.L3.v).toBe(80)
		expect(marks.N3.v).toBe('') // Q3: nobody graded yet, so not reached
		// A2 is NG: no mark, and a comment on both cells.
		const ng = { a: 'LMS_code', t: 'Not graded' }
		const I3 = marks.I3 as unknown as { t: string; v?: unknown; c?: unknown[] }
		expect([I3.t, I3.v, I3.c?.[0]]).toEqual(['z', undefined, ng])
		expect((marks.Q3 as unknown as { c?: unknown[] }).c?.[0]).toEqual(ng)
		expect(marks.Q3.v).toBe('') // …and its percentage is left out
		expect(sheet(sheets, 'Settings').E2.f).toBe('IF(OR(D2=0,D2>C2),C2,D2)')
	})

	it('writes ODS references in ODS syntax', () => {
		const book = sheet(buildSheets(input(mid), 'ods'), 'Gradebook')
		expect(book.D3.f?.startsWith('[$Settings.F2]*')).toBe(true)
		expect(book.D3.f).toContain('LARGE([$Marks.L3:.O3],{1,2,3})')
	})

	it('explains a rule-made 0 in a comment on its own cell', () => {
		const pf = item('L1', 'LMS Assignment', 'Assignments', true)
		const failed: Mark = {
			state: 'graded',
			obtained: null,
			maximum: 0,
			passed: false,
		}
		const d = {
			groups,
			assessments: [...assessments, pf],
			marks: {
				...data(end).marks,
				A1: { s: graded(0) }, // a real 0, typed by a grader
				A2: { s: NONE, t: graded(5) }, // s missed it after the class reached it
				L1: { s: failed },
			},
		}
		const sheets = buildSheets(
			{
				title: 'B',
				...d,
				students: [...students, { student: 't', full_name: 'T', roll: 'T' }],
				results: computeGradebook(d, ['s', 't']),
			},
			'xlsx'
		)
		type C = { v: unknown; c?: { t: string }[] }
		const marks = sheet(sheets, 'Marks') as Record<string, C>
		// Marks of Q1–Q4 D–G, A1 H, A2 I, A3 J, L1 K; gap L; percentages M–T. s is row 3.
		type N = C & { c?: { a: string; t: string }[] }
		const cells = marks as Record<string, N>
		const missed = { a: 'LMS_code', t: 'Not submitted: counts as 0' }
		expect([cells.I3.v, cells.I3.c?.[0]]).toEqual([0, missed]) // A2 mark
		expect([cells.R3.v, cells.R3.c?.[0]]).toEqual([0, missed]) // A2 %
		const failNote = { a: 'LMS_code', t: 'Failed: counts as 0' }
		expect([cells.K3.v, cells.K3.c?.[0]]).toEqual([0, failNote]) // L1 mark
		expect([cells.T3.v, cells.T3.c?.[0]]).toEqual([0, failNote]) // L1 %
		expect([cells.H3.v, cells.H3.c]).toEqual([0, undefined]) // a graded 0: no reason
		expect(cells.Q3.c).toBeUndefined()
		expect(cells.I4.c).toBeUndefined() // t's A2 is a real mark
	})

	it('keeps status text out of the mark cells', () => {
		const sheets = buildSheets(input(mid), 'xlsx')
		const marks = sheet(sheets, 'Marks')
		expect((marks.I3 as { v?: unknown }).v).toBeUndefined() // A2 is NG: empty, not 0
		expect(marks.D3).toEqual({ t: 'n', v: 8 })
		// The mark columns (C–I) hold numbers only; J–P are percentage formulas.
		for (const [key, cell] of Object.entries(marks)) {
			if (!/^[D-J]([2-9]|\d\d+)$/.test(key)) continue
			// A number, or an empty cell that only carries a comment.
			const { t, v } = cell as { t: string; v?: unknown }
			expect(t === 'n' || (t === 'z' && v === undefined)).toBe(true)
			expect((cell as { f?: string }).f).toBeUndefined()
		}
		expect(sheets.map(([n]) => n)).not.toContain('Counted')
		expect(sheets.map(([n]) => n)).not.toContain('Percent')
	})

	it('without a valid final there is no Gradebook sheet', () => {
		const bad = input(end, {
			groups: [{ name: 'Quizzes', weight: 90, best_of: 0 }],
			results: null,
		})
		expect(buildSheets(bad, 'xlsx').map(([n]) => n)).toEqual([
			'Marks',
			'Settings',
			'Class Statistics',
		])
	})

	it('keeps grade names out of formulas, whatever they contain', () => {
		const names = ['B,1', 'A;x"*', '<5']
		const grades = names.map((grade, i) => ({
			grade,
			grade_point: 10 - i,
			is_fail: i === names.length - 1,
			min_marks: [60, 40, 0][i],
		}))
		const sheets = buildSheets(
			input(end, { grading: { grades, scale_method: 'Custom' } }),
			'ods'
		)
		const formulas = sheets.flatMap(([, s]) =>
			Object.values(s).map((c) => (c as { f?: string }).f || '')
		)
		for (const name of names) {
			expect(formulas.some((f) => f.includes(name))).toBe(false)
		}
		const stats = sheet(sheets, 'Class Statistics')
		const label = Object.entries(stats).find(
			([, c]) => (c as { v?: unknown }).v === 'B,1'
		)![0]
		const row = label.slice(1)
		expect(stats[`B${row}`].f).toBe(
			`SUMPRODUCT(([$Gradebook.K3:.K3]=A${row})*1)`
		)
		expect(stats[`B${row}`].v).toBe(1)
	})

	it('grades go only into a finalized instructor export', () => {
		const grades = [
			{ ...three[0], min_marks: 60 },
			{ ...three[1], min_marks: 40 },
			{ ...three[2], min_marks: 0 },
		]
		const finalized = input(end, {
			grading: { grades, scale_method: 'Absolute', scale_inputs: '{"L":40}' },
		})
		const sheets = buildSheets(finalized, 'xlsx')
		expect(sheets.map(([n]) => n)).toContain('Grades')
		const book = sheet(sheets, 'Gradebook')
		expect(book.K3.v).toBe('A')
		expect(book.K3.f).toMatch(
			/^IF\(ROUND\(H3,2\)>=Grades!\$D\$2,Grades!\$A\$2,IF\(/
		)
		const links = Object.values(sheet(sheets, 'Grades')).map(
			(c) => (c as { l?: { Target: string } }).l?.Target
		)
		expect(links).toContain('https://doi.org/10.4324/9781315283852-40')
		expect(buildCsv(finalized).split('\r\n')[0]).toContain('Grade point')
		expect(buildSheets(input(end), 'xlsx').map(([n]) => n)).not.toContain(
			'Grades'
		)
		expect(buildCsv(input(end))).not.toContain('Grade point')
	})

	it('CSV: BOM, quoted names, empty for NG', () => {
		const csv = buildCsv(input(mid))
		expect(csv.startsWith('﻿')).toBe(true)
		const row = csv.split('\r\n')[1].split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/)
		expect(row[0]).toBe('"Asha, Rao"')
		expect(row[2]).toBe('8')
		expect(row[7]).toBe('') // A2: NG
	})

	it('lists students by roll number', () => {
		const d = data(end)
		const people = [
			{ student: 'x', full_name: 'Xen', roll: '24CS10' },
			{ student: 'y', full_name: 'Yas', roll: '' },
			{ student: 'z', full_name: 'Zoe', roll: '24CS2' },
		]
		const sorted = {
			title: 'B',
			...d,
			marks: Object.fromEntries(
				Object.entries(d.marks).map(([row, m]) => [
					row,
					{ x: m.s, y: m.s, z: m.s },
				])
			),
			students: people,
			results: null,
		}
		const marks = sheet(buildSheets(sorted, 'xlsx'), 'Marks')
		expect([marks.C3.v, marks.C4.v, marks.C5.v]).toEqual([
			'24CS2',
			'24CS10',
			'',
		])
		expect([marks.A3.v, marks.A4.v, marks.A5.v]).toEqual([1, 2, 3])
		const csv = buildCsv(sorted)
			.split('\r\n')
			.slice(1, 4)
			.map((l) => l.split(',')[0])
		expect(csv).toEqual(['Zoe', 'Xen', 'Yas'])
	})

	describe('final marks checked against the file', () => {
		// Two students, so a difference is pinned to the right one.
		const two = (results?: ExportInput['results']): ExportInput => {
			const d = {
				groups,
				assessments,
				marks: Object.fromEntries(
					Object.entries(mid).map(([row, m]) => [
						row,
						{
							s: m,
							u: m.state === 'graded' ? graded((m.obtained ?? 0) / 2) : m,
						},
					])
				),
			}
			return {
				title: 'B',
				...d,
				students: [
					{ student: 's', full_name: 'Asha', roll: '1' },
					{ student: 'u', full_name: 'Uma', roll: '2' },
				],
				results: results ?? computeGradebook(d, ['s', 'u']),
			}
		}

		it('finds nothing when the file and the page agree', async () => {
			for (const format of ['ods', 'xlsx', 'csv'] as const) {
				const { mismatches } = await checkedFile(two(), format)
				expect(mismatches, format).toEqual([])
			}
		})

		it('notes a differing final in a comment and still gives the file', async () => {
			const good = two()
			const page = structuredClone(good.results!)
			page.u = {
				...page.u,
				groups: good.results!.u.groups,
				obtained: page.u.obtained + 1,
			}
			const wrong = { ...good, results: page }
			for (const format of ['ods', 'xlsx'] as const) {
				const { file, mismatches } = await checkedFile(wrong, format)
				expect(
					mismatches.map((m) => [m.full_name, m.roll]),
					format
				).toEqual([['Uma', '2']])
				expect(mismatches[0].file).toEqual({
					obtained: round2(good.results!.u.obtained),
					maximum: round2(good.results!.u.maximum),
				})
				const book = XLSX.read(new Uint8Array(file as ArrayBuffer), {
					type: 'array',
				}).Sheets.Gradebook
				const note = (book.H4 as { c?: { a: string; t: string }[] }).c?.[0]
				expect(note?.a, format).toBe('LMS_code')
				expect(note?.t, format).toMatch(/^Web page: /)
				expect((book.H3 as { c?: unknown }).c, format).toBeUndefined()
			}
			// CSV can't hold a comment, but the difference is still reported.
			const csv = await checkedFile(wrong, 'csv')
			expect(csv.mismatches.map((m) => m.full_name)).toEqual(['Uma'])
		})

		it("builds a frozen batch's workbook: the gradebook, then the batch's record", async () => {
			const { file, mismatches } = await archiveWorkbook(two(), [
				{ name: 'People', rows: [['Role', 'Email'], ['Learner', 's@example.com']] },
				{ name: 'Attendance', rows: [['Roll', 'Attended'], ['1', 3]] },
			])
			expect(mismatches).toEqual([])
			const book = XLSX.read(new Uint8Array(file), { type: 'array' })
			expect(book.SheetNames.slice(-2)).toEqual(['People', 'Attendance'])
			expect(book.SheetNames).toContain('Gradebook')
			expect(book.Sheets.People.B2.v).toBe('s@example.com')
			expect(book.Sheets.Attendance.B2.v).toBe(3)
			const formulas = Object.values(book.Sheets.Gradebook).filter(
				(cell) => typeof cell === 'object' && (cell as { f?: string }).f
			)
			expect(formulas.length).toBeGreaterThan(0) // the grades are still worked out in the file
		})
	})
})
