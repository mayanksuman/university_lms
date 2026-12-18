// The gradebook as a spreadsheet (spec-batch-gradebook.md §7.1, §8.8, §9.3): every
// calculated step is a formula carrying its computed value, every mark cell is a number
// or empty, and status labels stay on the web page. The sheets are plain SheetJS cell
// objects, so they are built (and tested) without the library, which loads only to
// write the file.

import {
	cellOf,
	countedPercent,
	countedPerStudent,
	inPlay,
	orderedAssessments,
	round2,
	bestOf,
	dec,
	kept,
	roundFinal,
	rulesText,
	weightsCheck,
	weightedGroups,
	type GradebookAssessment,
	type GradeGroup,
	type Mark,
	type StudentResult,
} from '@/utils/gradebook'
import { describe } from '@/utils/gradebookStats'
import {
	GRADE_SCALE_REFERENCES,
	METHODS,
	gradeOf,
	referencesOf,
	type Grade,
} from '@/utils/gradeScales'

export type Flavor = 'ods' | 'xlsx'
export type Format = Flavor | 'csv'

export interface ExportStudent {
	student: string
	full_name: string
	roll: string
}

export interface ExportGrading {
	grades: Grade[]
	scale_method: string
	scale_inputs?: string | null
	finalized_by?: string | null
	finalized_on?: string | null
}

export interface ExportInput {
	title: string
	groups: GradeGroup[]
	assessments: GradebookAssessment[]
	students: ExportStudent[]
	marks: Record<string, Record<string, Mark>>
	results: Record<string, StudentResult> | null
	/** Only for an instructor, and only once the scale is finalized. */
	grading?: ExportGrading | null
}

interface CellObject {
	/** 'z': an empty cell that only carries a comment. */
	t: 'n' | 's' | 'z'
	v?: number | string
	f?: string
	z?: string
	l?: { Target: string }
	/** A cell comment: SheetJS writes it as an XLSX note and an ODS annotation. */
	c?: { a: string; t: string }[] & { hidden?: boolean }
}
type Sheet = Record<string, CellObject | string>

// Marks and Gradebook: A S.No., B Student, C Roll. CSV has no S.No.: A Student, B Roll.
const FIRST_ITEM_COLUMN = 3
const CSV_FIRST_ITEM_COLUMN = 2
const FIRST_GROUP_COLUMN = 3 // Gradebook: each group's obtained, then its maximum
const COMMENT_AUTHOR = 'LMS_code'

export function col(index: number): string {
	let s = ''
	for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) {
		s = String.fromCharCode(65 + ((n - 1) % 26)) + s
	}
	return s
}

/**
 * A reference into another sheet, in the flavor's own syntax: SheetJS's ODS writer mangles
 * `Sheet!A1`, and rewrites any `F$2` it sees, so ODS gets `[$Sheet.F2]`. Every formula names
 * its exact cells, so dropping the absolute markers changes nothing.
 */
function refTo(flavor: Flavor, sheet: string, a1: string): string {
	return flavor === 'ods'
		? `[$${sheet}.${a1.replace(/\$/g, '').replace(':', ':.')}]`
		: `${sheet}!${a1}`
}

function newSheet() {
	const sheet: Sheet = {}
	let maxRow = 0
	let maxCol = 0
	const set = (c: number, r: number, cell: CellObject) => {
		sheet[`${col(c)}${r}`] = cell
		maxRow = Math.max(maxRow, r)
		maxCol = Math.max(maxCol, c)
	}
	const text = (c: number, r: number, v: string, link?: string) =>
		set(c, r, link ? { t: 's', v, l: { Target: link } } : { t: 's', v })
	const num = (c: number, r: number, v: number | null | undefined) => {
		if (v != null && Number.isFinite(v)) set(c, r, { t: 'n', v })
	}
	const formula = (
		c: number,
		r: number,
		f: string,
		v: number | string | null | undefined
	) =>
		set(
			c,
			r,
			typeof v === 'number'
				? { t: 'n', v, f, z: '0.00' }
				: { t: 's', v: v ?? '', f }
		)
	/** Explain a cell in a comment, shown when the cell is hovered. */
	const note = (c: number, r: number, text: string) => {
		const key = `${col(c)}${r}`
		if (!sheet[key]) set(c, r, { t: 'z' })
		const cell = sheet[key] as CellObject
		cell.c = Object.assign([{ a: COMMENT_AUTHOR, t: text }], {
			hidden: true,
		})
	}
	const merges: { s: { r: number; c: number }; e: { r: number; c: number } }[] =
		[]
	/** Merge a block of cells (0-based columns, 1-based rows, as the others). */
	const merge = (c1: number, r1: number, c2: number, r2: number) =>
		merges.push({ s: { r: r1 - 1, c: c1 }, e: { r: r2 - 1, c: c2 } })
	const done = () => {
		sheet['!ref'] = `A1:${col(Math.max(maxCol, 0))}${Math.max(maxRow, 1)}`
		if (merges.length) (sheet as Record<string, unknown>)['!merges'] = merges
		return sheet
	}
	return { text, num, formula, note, merge, done }
}

/** Why a 0 is a 0 when no grader typed it: the reason goes in the cell's comment. */
function zeroReason(
	a: GradebookAssessment,
	mark: Mark | undefined
): string | null {
	if (mark?.state === 'graded') {
		return (a.pass_fail || !mark.maximum) && !mark.passed
			? __('Failed: counts as 0')
			: null
	}
	return mark?.state === 'not_graded' ? null : __('Not submitted: counts as 0')
}

function itemHeader(a: GradebookAssessment, maximum: number): string {
	return a.pass_fail
		? `${a.title} (Pass=100, Fail=0)`
		: `${a.title} (/${round2(maximum)})`
}

function itemMaximum(
	a: GradebookAssessment,
	marks: Record<string, Mark>
): number {
	if (a.pass_fail) return 100
	return Math.max(0, ...Object.values(marks).map((m) => m.maximum || 0))
}

/** A mark as the spreadsheet holds it: a number, or null (empty) for anything not graded. */
function markValue(
	a: GradebookAssessment,
	mark: Mark | undefined
): number | null {
	if (mark?.state !== 'graded') return null
	if (a.pass_fail || !mark.maximum) return mark.passed ? 100 : 0
	return mark.obtained
}

/** Students in roll-number order (natural: 24CS2 before 24CS10); no roll last, then by name. */
export function sortByRoll<T extends ExportStudent>(students: T[]): T[] {
	const compare = (a: string, b: string) =>
		a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' })
	return [...students].sort(
		(a, b) =>
			Number(!a.roll) - Number(!b.roll) ||
			compare(a.roll, b.roll) ||
			compare(a.full_name, b.full_name)
	)
}

function byRoll(input: ExportInput): ExportInput {
	return { ...input, students: sortByRoll(input.students) }
}

function context(input: ExportInput) {
	const items = orderedAssessments(input.groups, input.assessments)
	const playing: Record<string, boolean> = {}
	for (const a of items)
		playing[a.row] = inPlay(Object.values(input.marks[a.row] || {}), a)
	const check = weightsCheck(input.groups)
	const weighted = check.weighted && check.ok && input.results != null
	const groups = weighted ? weightedGroups(input.groups, items) : []
	return { items, playing, weighted, groups }
}

/** A mark as the Marks sheet holds it: missed after the class reached it is 0. */
function sheetMark(
	a: GradebookAssessment,
	mark: Mark | undefined,
	itemInPlay: boolean
): number | null {
	const v = markValue(a, mark)
	return v == null && cellOf(mark, itemInPlay) === 'not_submitted' ? 0 : v
}

function complete(result: StudentResult | undefined): boolean {
	return !!result && !result.error && !result.incomplete
}

/** Every sheet of the ODS / XLSX export, in order. */
export function buildSheets(
	input: ExportInput,
	flavor: Flavor,
	/** student -> a comment for their Final obtained cell (a final that didn't check out) */
	finalNotes: Record<string, string> = {}
): [string, Sheet][] {
	input = byRoll(input)
	const { items, playing, weighted, groups } = context(input)
	const R = (sheet: string, a1: string) => refTo(flavor, sheet, a1)
	const firstRow = 3
	const lastRow = firstRow + input.students.length - 1
	const itemCol = (a: GradebookAssessment) =>
		FIRST_ITEM_COLUMN + items.indexOf(a)
	// The Marks sheet: Student, Roll, each item's marks, then each item's percentage.
	// One empty column between the marks and the percentages.
	const pctCol = (a: GradebookAssessment) => itemCol(a) + items.length + 1
	const value = (a: GradebookAssessment, student: string) =>
		sheetMark(a, input.marks[a.row]?.[student], playing[a.row])

	const marks = newSheet()
	marks.text(0, 1, __('S.No.'))
	marks.text(1, 1, __('Student'))
	marks.text(2, 1, __('Roll'))
	marks.text(1, 2, __('Maximum marks'))
	items.forEach((a) => {
		const c = itemCol(a)
		const maximum = itemMaximum(a, input.marks[a.row] || {})
		// Row 2 holds the maximum, so the header is just the title.
		marks.text(c, 1, a.pass_fail ? itemHeader(a, maximum) : a.title)
		marks.text(pctCol(a), 1, `${a.title} (%)`)
		marks.num(c, 2, maximum)
		marks.num(pctCol(a), 2, 100)
	})
	input.students.forEach((student, i) => {
		const r = firstRow + i
		marks.num(0, r, i + 1)
		marks.text(1, r, student.full_name)
		marks.text(2, r, student.roll)
		for (const a of items) {
			const c = itemCol(a)
			const mark = input.marks[a.row]?.[student.student]
			const share = countedPercent(mark, a, playing[a.row])
			const v = value(a, student.student)
			marks.num(c, r, v)
			// A missed item is already 0 here, so an empty mark is only NG or not
			// reached yet, and both are left out.
			const m = col(c)
			marks.formula(
				pctCol(a),
				r,
				`IF(${m}${r}="","",${m}${r}/${m}$2*100)`,
				share
			)
			const reason =
				mark?.state === 'not_graded'
					? __('Not graded')
					: v === 0
					? zeroReason(a, mark)
					: null
			if (reason) {
				marks.note(c, r, reason)
				marks.note(pctCol(a), r, reason)
			}
		}
	})

	const settings = newSheet()
	;[
		'Group',
		'Weight',
		'Items',
		'Best of (0 = all)',
		'Counted per student',
		'Each item worth',
	].forEach((h, c) => settings.text(c, 1, __(h)))
	input.groups.forEach((g, i) => {
		const r = 2 + i
		const n = input.assessments.filter((a) => a.group === g.name).length
		const per = countedPerStudent(g, n)
		settings.text(0, r, g.name)
		settings.num(1, r, g.weight)
		settings.num(2, r, n)
		settings.num(3, r, g.best_of)
		settings.formula(4, r, `IF(OR(D${r}=0,D${r}>C${r}),C${r},D${r})`, per)
		settings.formula(
			5,
			r,
			`IF(E${r}=0,0,B${r}/E${r})`,
			per ? g.weight / per : 0
		)
	})
	const totalRow = input.groups.length + 3
	const total = weightsCheck(input.groups).total
	settings.text(0, totalRow, __('Total'))
	settings.formula(
		1,
		totalRow,
		input.groups.length ? `SUM(B2:B${totalRow - 2})` : '0',
		total
	)
	settings.text(0, totalRow + 1, __('Check'))
	settings.formula(
		1,
		totalRow + 1,
		`IF(OR(B${totalRow}=0,B${totalRow}=100),"OK","Weights must total 100")`,
		total === 0 || total === 100 ? 'OK' : 'Weights must total 100'
	)
	let r = totalRow + 3
	for (const line of rulesText(input.groups, input.assessments))
		settings.text(0, r++, line)
	settings.text(
		0,
		r++,
		__(
			'An empty mark cell means not graded yet (NG) or not reached yet; a missed item is 0.'
		)
	)
	settings.text(
		0,
		r++,
		__(
			'The best-of N in the LARGE(…, {1, …, N}) formulas is fixed when the file is made: to try another "best of", change it in the gradebook and download again.'
		)
	)
	r++
	settings.text(0, r++, __('References'))
	for (const ref of GRADE_SCALE_REFERENCES)
		settings.text(0, r++, `[${ref.id}] ${ref.cite}`, ref.url)

	const sheets: [string, Sheet][] = []
	let gradeCol = -1
	if (weighted) {
		const book = newSheet()
		// A nested header: a group (or Final) over its two columns in row 1, Obtained
		// and Out of under it in row 2; single columns span both rows.
		const single = (c: number, label: string) => {
			book.text(c, 1, label)
			book.merge(c, 1, c, 2)
		}
		const pair = (c: number, label: string) => {
			book.text(c, 1, label)
			book.merge(c, 1, c + 1, 1)
			book.text(c, 2, __('Obtained'))
			book.text(c + 1, 2, __('Out of'))
		}
		single(0, __('S.No.'))
		single(1, __('Student'))
		single(2, __('Roll'))
		groups.forEach(({ group }, gi) =>
			pair(FIRST_GROUP_COLUMN + gi * 2, group.name)
		)
		const finalCol = FIRST_GROUP_COLUMN + groups.length * 2
		pair(finalCol, __('Final'))
		single(finalCol + 2, __('Not yet counted'))
		if (input.grading) {
			gradeCol = finalCol + 3
			single(gradeCol, __('Grade'))
			single(gradeCol + 1, __('Grade point'))
		}
		input.students.forEach((student, i) => {
			const row = firstRow + i
			const result = input.results?.[student.student]
			book.num(0, row, i + 1)
			book.text(1, row, student.full_name)
			book.text(2, row, student.roll)
			if (!result || result.error) return
			groups.forEach(({ group, items: groupItems }, gi) => {
				const s = input.groups.indexOf(group) + 2
				const cols = groupItems.map(pctCol)
				const range = R(
					'Marks',
					`${col(Math.min(...cols))}${row}:${col(Math.max(...cols))}${row}`
				)
				const n = countedPerStudent(group, groupItems.length)
				// Best N once N items count, everything counted until then. SUMPRODUCT
				// evaluates the {1,…,N} array with no array entry in Excel or LibreOffice.
				const ranks = Array.from({ length: n }, (_, k) => k + 1).join(',')
				const best =
					n < groupItems.length
						? `IF(COUNT(${range})>=${n},SUMPRODUCT(LARGE(${range},{${ranks}})),SUM(${range}))`
						: `SUM(${range})`
				const g = result.groups[group.name]
				book.formula(
					FIRST_GROUP_COLUMN + gi * 2,
					row,
					`${R('Settings', `$F$${s}`)}*${best}/100`,
					g.obtained
				)
				book.formula(
					FIRST_GROUP_COLUMN + 1 + gi * 2,
					row,
					`${R('Settings', `$F$${s}`)}*MIN(COUNT(${range}),${R(
						'Settings',
						`$E$${s}`
					)})`,
					g.maximum
				)
			})
			const sum = (offset: number) =>
				groups
					.map((_, gi) => `${col(FIRST_GROUP_COLUMN + gi * 2 + offset)}${row}`)
					.join('+') || '0'
			// One decimal, never above the maximum (roundFinal).
			book.formula(
				finalCol,
				row,
				`MIN(${col(finalCol + 1)}${row},ROUND(ROUND(${sum(0)},9),1))`,
				result.obtained
			)
			book.formula(finalCol + 1, row, sum(1), result.maximum)
			if (finalNotes[student.student]) {
				book.note(finalCol, row, finalNotes[student.student])
			}
			book.formula(
				finalCol + 2,
				row,
				`100-${col(finalCol + 1)}${row}`,
				100 - result.maximum
			)
			if (input.grading && complete(result)) {
				const grades = input.grading.grades
				const grade = gradeOf(result.obtained, grades)
				const nested = (column: string) =>
					grades.reduceRight(
						(inner, _g, k) =>
							`IF(ROUND(${col(finalCol)}${row},2)>=${R(
								'Grades',
								`$D$${k + 2}`
							)},${R('Grades', `$${column}$${k + 2}`)},${inner})`,
						'""'
					)
				book.formula(gradeCol, row, nested('A'), grade?.grade ?? '')
				book.formula(gradeCol + 1, row, nested('B'), grade?.grade_point ?? '')
			}
		})
		sheets.push(['Gradebook', book.done()])
	}
	sheets.push(['Marks', marks.done()], ['Settings', settings.done()])

	if (input.grading) {
		const grades = newSheet()
		;['Grade', 'Grade point', 'Fail', 'Minimum final mark'].forEach((h, c) =>
			grades.text(c, 1, __(h))
		)
		input.grading.grades.forEach((g, i) => {
			grades.text(0, i + 2, g.grade)
			grades.num(1, i + 2, g.grade_point)
			grades.num(2, i + 2, g.is_fail ? 1 : 0)
			grades.num(3, i + 2, g.min_marks)
		})
		let row = input.grading.grades.length + 3
		const info = METHODS.find((m) => m.method === input.grading?.scale_method)
		const lines: [string, string][] = [
			[__('Method'), input.grading.scale_method],
			[__('Rule'), info?.rule || __('Typed in by the instructor')],
			[__('Inputs'), input.grading.scale_inputs || ''],
			[__('Finalized by'), input.grading.finalized_by || ''],
			[__('Finalized on'), input.grading.finalized_on || ''],
		]
		if (info?.extension) lines.push([__('Note'), info.extension])
		for (const [label, value] of lines) {
			grades.text(0, row, label)
			grades.text(1, row++, value)
		}
		for (const ref of referencesOf(input.grading.scale_method)) {
			grades.text(0, row++, `[${ref.id}] ${ref.cite}`, ref.url)
		}
		sheets.push(['Grades', grades.done()])
	}

	if (input.students.length) {
		const stats = newSheet()
		const labels = [
			'n',
			'Mean',
			'Median',
			'Standard deviation',
			'Standard error',
			'Skewness',
			'Kurtosis',
		]
		stats.text(0, 1, __('Statistic'))
		labels.forEach((label, i) => stats.text(0, i + 2, __(label)))
		const columns: { header: string; range: string; values: number[] }[] =
			items.map((a) => ({
				header: a.title,
				range: R(
					'Marks',
					`${col(itemCol(a))}${firstRow}:${col(itemCol(a))}${lastRow}`
				),
				values: input.students
					.map((s) => value(a, s.student))
					.filter((v): v is number => v != null),
			}))
		const live = input.students
			.map((s) => input.results?.[s.student])
			.filter((x) => x && !x.error)
		groups.forEach(({ group }, gi) => {
			columns.push({
				header: `${group.name} ${__('obtained')}`,
				range: R(
					'Gradebook',
					`${col(FIRST_GROUP_COLUMN + gi * 2)}${firstRow}:${col(
						FIRST_GROUP_COLUMN + gi * 2
					)}${lastRow}`
				),
				values: live.map(
					(x) => (x as StudentResult).groups[group.name].obtained
				),
			})
		})
		if (weighted) {
			const finalCol = FIRST_GROUP_COLUMN + groups.length * 2
			columns.push({
				header: __('Final obtained'),
				range: R(
					'Gradebook',
					`${col(finalCol)}${firstRow}:${col(finalCol)}${lastRow}`
				),
				values: live.map((x) => (x as StudentResult).obtained),
			})
		}
		columns.forEach((column, i) => {
			const c = i + 1
			const d = describe(column.values)
			stats.text(c, 1, column.header)
			const rg = column.range
			const rows: [string, number | null][] = [
				[`COUNT(${rg})`, d.n],
				[`AVERAGE(${rg})`, d.mean],
				[`MEDIAN(${rg})`, d.median],
				[`STDEV(${rg})`, d.sd],
				[`STDEV(${rg})/SQRT(COUNT(${rg}))`, d.se],
				[`SKEW(${rg})`, d.skew],
				[`KURT(${rg})`, d.kurt],
			]
			rows.forEach(([f, v], k) =>
				stats.formula(c, k + 2, `IFERROR(${f},"")`, v)
			)
		})
		if (input.grading && gradeCol >= 0) {
			let row = labels.length + 3
			const gradeRange = R(
				'Gradebook',
				`${col(gradeCol)}${firstRow}:${col(gradeCol)}${lastRow}`
			)
			const pointRange = R(
				'Gradebook',
				`${col(gradeCol + 1)}${firstRow}:${col(gradeCol + 1)}${lastRow}`
			)
			const finals = input.students
				.map((s) => input.results?.[s.student])
				.filter((x): x is StudentResult => complete(x))
				.map((x) => x.obtained)
			stats.text(0, row, __('Grade'))
			stats.text(1, row++, __('Students'))
			for (const g of input.grading.grades) {
				const count = finals.filter(
					(f) => gradeOf(f, input.grading!.grades)?.grade === g.grade
				).length
				stats.text(0, row, g.grade)
				// The grade's name stays in the label cell, never in the formula: SheetJS's ODS
				// writer rewrites every , and ; in a formula, quoted text included. An exact
				// comparison, not COUNTIF, so names like "<5" or "A*" aren't read as criteria.
				stats.formula(1, row, `SUMPRODUCT((${gradeRange}=A${row})*1)`, count)
				row++
			}
			const points = finals.map(
				(f) => gradeOf(f, input.grading!.grades)?.grade_point ?? 0
			)
			stats.text(0, row, __('Average grade point'))
			stats.formula(
				1,
				row,
				`IFERROR(AVERAGE(${pointRange}),"")`,
				points.length ? points.reduce((a, b) => a + b, 0) / points.length : null
			)
		}
		sheets.push(['Class Statistics', stats.done()])
	}
	return sheets
}

const csvField = (value: string | number | null | undefined) => {
	const s = value == null ? '' : String(value)
	return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/** CSV: values only, one sheet, numbers or empty fields, UTF-8 with a BOM. */
export function buildCsv(input: ExportInput): string {
	input = byRoll(input)
	const { items, playing, weighted, groups } = context(input)
	const header = [__('Student'), __('Roll')]
	for (const a of items)
		header.push(itemHeader(a, itemMaximum(a, input.marks[a.row] || {})))
	if (weighted) {
		for (const { group } of groups)
			header.push(
				`${group.name} ${__('obtained')}`,
				`${group.name} ${__('maximum so far')}`
			)
		header.push(__('Final obtained'), __('Final maximum'))
		if (input.grading) header.push(__('Grade'), __('Grade point'))
	}
	const lines = [header.map(csvField).join(',')]
	for (const student of input.students) {
		const row: (string | number | null)[] = [student.full_name, student.roll]
		for (const a of items) {
			const v = sheetMark(
				a,
				input.marks[a.row]?.[student.student],
				playing[a.row]
			)
			row.push(v == null ? null : round2(v))
		}
		if (weighted) {
			const result = input.results?.[student.student]
			const ok = result && !result.error
			for (const { group } of groups) {
				row.push(
					ok ? round2(result.groups[group.name].obtained) : null,
					ok ? round2(result.groups[group.name].maximum) : null
				)
			}
			row.push(
				ok ? round2(result.obtained) : null,
				ok ? round2(result.maximum) : null
			)
			if (input.grading) {
				const grade = complete(result)
					? gradeOf(result!.obtained, input.grading.grades)
					: null
				row.push(grade?.grade ?? null, grade?.grade_point ?? null)
			}
		}
		lines.push(row.map(csvField).join(','))
	}
	return '﻿' + lines.join('\r\n') + '\r\n'
}

export function exportFilename(
	title: string,
	format: Format,
	date = new Date()
): string {
	const day = date.toISOString().slice(0, 10)
	return `${(title || 'batch').replace(
		/[^A-Za-z0-9_-]+/g,
		'-'
	)}-gradebook-${day}.${format}`
}

/** The ODS or XLSX file's bytes. */
/** A sheet of plain values, after the gradebook's own (the frozen batch's record). */
export interface ExtraSheet {
	name: string
	rows: (string | number | null)[][]
}

export async function workbookBytes(
	input: ExportInput,
	flavor: Flavor,
	finalNotes: Record<string, string> = {},
	extra: ExtraSheet[] = []
): Promise<ArrayBuffer> {
	const XLSX = await import('xlsx')
	const wb = XLSX.utils.book_new()
	for (const [name, sheet] of buildSheets(input, flavor, finalNotes)) {
		// SheetJS's ODS writer drops an empty cell's comment ("TODO: empty cell with
		// comments"): give it a placeholder value, removed again in fixOdsContent.
		if (flavor === 'ods') {
			for (const cell of Object.values(sheet)) {
				if (typeof cell === 'object' && cell.t === 'z' && cell.c) {
					Object.assign(cell, { t: 's', v: EMPTY_PLACEHOLDER })
				}
			}
		}
		XLSX.utils.book_append_sheet(
			wb,
			sheet as unknown as import('xlsx').WorkSheet,
			name
		)
	}
	for (const sheet of extra)
		XLSX.utils.book_append_sheet(
			wb,
			XLSX.utils.aoa_to_sheet(sheet.rows),
			sheet.name
		)
	const bytes = XLSX.write(wb, {
		bookType: flavor,
		type: 'array',
	}) as ArrayBuffer
	return flavor === 'ods' ? fixOdsContent(XLSX.CFB, bytes) : bytes
}

const EMPTY_PLACEHOLDER = 'LMS_CODE_EMPTY_CELL'

/**
 * Two things SheetJS's ODS writer leaves out, put into content.xml here: a comment's
 * author (<dc:creator>, the first child of an <office:annotation>), and comments on
 * empty cells (the placeholder cells become empty cells holding only the comment).
 */
function fixOdsContent(
	CFB: typeof import('xlsx').CFB,
	bytes: ArrayBuffer
): ArrayBuffer {
	const zip = CFB.read(new Uint8Array(bytes), { type: 'array' })
	const entry = CFB.find(zip, 'content.xml')
	if (!entry?.content) return bytes
	const xml = new TextDecoder().decode(entry.content as Uint8Array)
	const emptyCell = new RegExp(
		`<table:table-cell[^>]*>(<office:annotation>.*?</office:annotation>)<text:p>${EMPTY_PLACEHOLDER}</text:p></table:table-cell>`,
		'g'
	)
	entry.content = new TextEncoder().encode(
		xml
			.replace(emptyCell, '<table:table-cell>$1</table:table-cell>')
			.replace(
				/<office:annotation(\s[^>]*)?>/g,
				`$&<dc:creator>${COMMENT_AUTHOR}</dc:creator>`
			)
	)
	const out = CFB.write(zip, { fileType: 'zip', type: 'array' }) as
		| ArrayBuffer
		| number[]
	return out instanceof ArrayBuffer ? out : new Uint8Array(out).buffer
}

export interface FinalMismatch {
	student: string
	full_name: string
	roll: string
	page: { obtained: number; maximum: number }
	file: { obtained: number; maximum: number } | null
}

type Finals = ({ obtained: number; maximum: number } | null)[]

/**
 * Each student's final worked out only from what a file holds: its marks and maximums,
 * and its group weights and best-of. Groups follow the page's assessment mapping. A
 * student whose row can't be read gets null.
 */
function finalsFromFile(
	input: ExportInput,
	items: GradebookAssessment[],
	rows: ((number | null)[] | null)[],
	maxima: number[],
	settings: GradeGroup[]
): Finals {
	return rows.map((values) => {
		if (!values) return null
		let obtained = dec(0)
		let maximum = dec(0)
		for (const group of settings.filter((g) => g.weight > 0)) {
			const percents = items
				.map((a, k) =>
					a.group === group.name && values[k] != null
						? {
								row: a.row,
								percent: dec(values[k] as number)
									.div(maxima[k])
									.times(100),
						  }
						: null
				)
				.filter((p) => p != null)
			const total = items.filter((a) => a.group === group.name).length
			const n =
				group.best_of > 0 && group.best_of < total ? group.best_of : total
			const part = bestOf(group.weight, n, percents)
			obtained = obtained.plus(part.obtained)
			maximum = maximum.plus(part.maximum)
		}
		return {
			obtained: roundFinal(obtained, maximum),
			maximum: kept(maximum).toNumber(),
		}
	})
}

function readWorkbookFinals(
	XLSX: typeof import('xlsx'),
	input: ExportInput,
	items: GradebookAssessment[],
	bytes: ArrayBuffer
): Finals {
	const wb = XLSX.read(new Uint8Array(bytes), { type: 'array' })
	const marks = wb.Sheets['Marks']
	const settings = wb.Sheets['Settings']
	if (!marks || !settings) return input.students.map(() => null)
	const num = (ws: import('xlsx').WorkSheet, a1: string) => {
		const cell = ws[a1]
		return cell && cell.t === 'n' ? (cell.v as number) : null
	}
	const groups: GradeGroup[] = []
	for (
		let r = 2;
		settings[`A${r}`]?.v && settings[`A${r}`].v !== __('Total');
		r++
	) {
		groups.push({
			name: String(settings[`A${r}`].v),
			weight: num(settings, `B${r}`) ?? 0,
			best_of: num(settings, `D${r}`) ?? 0,
		})
	}
	const cols = items.map((_, k) => col(FIRST_ITEM_COLUMN + k))
	const maxima = cols.map((c) => num(marks, `${c}2`) ?? 0)
	const rows = input.students.map((s, i) => {
		const r = 3 + i
		if (marks[`B${r}`]?.v !== s.full_name) return null // the row isn't this student
		return cols.map((c) => num(marks, `${c}${r}`))
	})
	return finalsFromFile(input, items, rows, maxima, groups)
}

export function parseCsv(text: string): string[][] {
	const rows: string[][] = []
	let row: string[] = []
	let field = ''
	let quoted = false
	for (let i = 0; i < text.length; i++) {
		const ch = text[i]
		if (quoted) {
			if (ch === '"' && text[i + 1] === '"') (field += '"'), i++
			else if (ch === '"') quoted = false
			else field += ch
		} else if (ch === '"') quoted = true
		else if (ch === ',') row.push(field), (field = '')
		else if (ch === '\n')
			row.push(field), rows.push(row), (row = []), (field = '')
		else if (ch !== '\r') field += ch
	}
	if (field || row.length) row.push(field), rows.push(row)
	return rows
}

function readCsvFinals(
	input: ExportInput,
	items: GradebookAssessment[],
	text: string
): { recomputed: Finals; written: Finals } {
	const [header, ...body] = parseCsv(text.replace(/^﻿/, ''))
	const maxima = items.map((a) => itemMaximum(a, input.marks[a.row] || {}))
	const value = (s: string | undefined) =>
		s === undefined || s === '' ? null : Number(s)
	const finalCol = header.indexOf(__('Final obtained'))
	const rows = input.students.map((s, i) =>
		body[i]?.[0] === s.full_name
			? items.map((_, k) => value(body[i][CSV_FIRST_ITEM_COLUMN + k]))
			: null
	)
	const written = input.students.map((s, i) => {
		const o = value(body[i]?.[finalCol])
		const m = value(body[i]?.[finalCol + 1])
		return finalCol < 0 || o == null || m == null
			? null
			: { obtained: o, maximum: m }
	})
	return {
		recomputed: finalsFromFile(input, items, rows, maxima, input.groups),
		written,
	}
}

/**
 * Every student whose final in the generated file differs from the page's (to the two
 * decimals shown). The file's finals are worked out from the file's own marks and
 * settings, not copied from the page; a CSV's written finals are checked too.
 */
export async function checkFinals(
	input: ExportInput,
	format: Format,
	file: ArrayBuffer | string
): Promise<FinalMismatch[]> {
	input = byRoll(input) // the files list students in this order
	const { items, weighted } = context(input)
	if (!weighted || !input.results) return []
	const lists: Finals[] = []
	if (format === 'csv') {
		const { recomputed, written } = readCsvFinals(input, items, file as string)
		lists.push(recomputed, written)
	} else {
		const XLSX = await import('xlsx')
		lists.push(readWorkbookFinals(XLSX, input, items, file as ArrayBuffer))
	}
	const out: FinalMismatch[] = []
	input.students.forEach((s, i) => {
		const page = input.results?.[s.student]
		if (!page || page.error) return
		const bad = lists
			.map((list) => list[i])
			.find(
				(f) =>
					!f ||
					round2(f.obtained) !== round2(page.obtained) ||
					round2(f.maximum) !== round2(page.maximum)
			)
		if (bad !== undefined) {
			out.push({
				...s,
				page: {
					obtained: round2(page.obtained),
					maximum: round2(page.maximum),
				},
				file: bad && {
					obtained: round2(bad.obtained),
					maximum: round2(bad.maximum),
				},
			})
		}
	})
	return out
}

/**
 * The file, and every student whose final in it differs from the page's. A difference
 * doesn't stop the file: in ODS / XLSX it's noted in a comment on that student's
 * Final obtained cell (CSV can't hold comments), and the caller tells the instructor.
 */
export async function checkedFile(
	input: ExportInput,
	format: Format,
	extra: ExtraSheet[] = []
): Promise<{ file: ArrayBuffer | string; mismatches: FinalMismatch[] }> {
	let file: ArrayBuffer | string =
		format === 'csv'
			? buildCsv(input)
			: await workbookBytes(input, format, {}, extra)
	const mismatches = await checkFinals(input, format, file)
	if (mismatches.length && format !== 'csv') {
		const notes = Object.fromEntries(
			mismatches.map((m) => [
				m.student,
				__('Web page: {0} / {1}, this file: {2}').format(
					m.page.obtained,
					m.page.maximum,
					m.file ? `${m.file.obtained} / ${m.file.maximum}` : __('none')
				),
			])
		)
		file = await workbookBytes(input, format, notes, extra)
	}
	return { file, mismatches }
}

/**
 * The frozen batch's workbook (Excel): the gradebook's sheets, with their formulas, then
 * the batch's record the server reads (lms.lms.batch_record.get_archive_sheets): People,
 * Enrollment, Classes, Attendance and the batch analytics.
 */
export async function archiveWorkbook(
	input: ExportInput,
	record: ExtraSheet[]
): Promise<{ file: ArrayBuffer; mismatches: FinalMismatch[] }> {
	const { file, mismatches } = await checkedFile(input, 'xlsx', record)
	return { file: file as ArrayBuffer, mismatches }
}

/** Download the file; returns the students whose final differs, for the instructor. */
export async function downloadGradebook(
	input: ExportInput,
	format: Format
): Promise<FinalMismatch[]> {
	const { file, mismatches } = await checkedFile(input, format)
	const blob =
		format === 'csv'
			? new Blob([file as string], { type: 'text/csv;charset=utf-8' })
			: new Blob([file as ArrayBuffer])
	const url = URL.createObjectURL(blob)
	const a = document.createElement('a')
	a.href = url
	a.download = exportFilename(input.title, format)
	document.body.appendChild(a)
	a.click()
	a.remove()
	URL.revokeObjectURL(url)
	return mismatches
}
