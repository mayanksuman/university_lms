// Fork: marks of an exam held outside the LMS: the CSV template its instructor fills in, and
// reading it back for lms.lms.gradebook.upload_external_marks.

import type { Mark } from '@/utils/gradebook'
import { sortByRoll, type ExportStudent } from '@/utils/gradebookExport'

export interface ExternalExam {
	name?: string
	title: string
	max_marks: number
}

export const marksHeader = (c: ExternalExam) =>
	`${c.title} (out of ${c.max_marks})`

/**
 * Roll, Student and the marks column, one row per learner in roll-number order. A mark
 * already uploaded is filled in, so uploading the file again changes only what was edited.
 */
export function externalTemplate(
	students: ExportStudent[],
	exam: ExternalExam,
	existing: Record<string, Mark> = {}
): (string | number)[][] {
	return [
		[__('Roll'), __('Student'), marksHeader(exam)],
		...sortByRoll(students).map((s) => [
			s.roll,
			s.full_name,
			existing[s.student]?.obtained ?? '',
		]),
	]
}

/** An uploaded CSV's filled rows, without the quote downloadCsv puts before formula-like text. */
export const readCsv = (text: string): string[][] =>
	parseCsv(text.replace(/^\ufeff/, ''))
		.map((row) => row.map((cell) => cell.trim().replace(/^'(?=[=+\-@])/, '')))
		.filter((row) => row.some(Boolean))

function parseCsv(text: string): string[][] {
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

/**
 * The filled-in template as learner (enrollment) -> mark, or null for a blank cell, which
 * clears a mark. Every problem is listed; with any, nothing should be uploaded.
 */
export function readExternalUpload(
	text: string,
	students: ExportStudent[],
	exam: ExternalExam
): { marks: Record<string, number | null>; errors: string[] } {
	const [header, ...rows] = readCsv(text)
	const errors: string[] = []
	const marks: Record<string, number | null> = {}
	if (!header || header[2]?.trim() !== marksHeader(exam)) {
		return {
			marks,
			errors: [
				__(
					'This file is not the template for {0}: its third column must be "{1}".'
				).format(exam.title, marksHeader(exam)),
			],
		}
	}
	const byRoll = new Map(students.map((s) => [s.roll.trim().toLowerCase(), s]))
	const seen = new Set<string>()
	rows.forEach((row, i) => {
		const line = i + 2
		const roll = (row[0] || '').trim()
		const student = byRoll.get(roll.toLowerCase())
		if (!student) {
			errors.push(
				__('Line {0}: no learner of this batch has roll {1}.').format(
					line,
					roll || '""'
				)
			)
			return
		}
		if (seen.has(student.student)) {
			errors.push(
				__('Line {0}: roll {1} appears more than once.').format(line, roll)
			)
			return
		}
		seen.add(student.student)
		const value = (row[2] || '').trim()
		if (!value) {
			marks[student.student] = null
			return
		}
		const mark = Number(value)
		if (!Number.isFinite(mark)) {
			errors.push(__('Line {0}: {1} is not a number.').format(line, value))
		} else if (mark < 0 || mark > exam.max_marks) {
			errors.push(
				__('Line {0}: {1} is not between 0 and {2}.').format(
					line,
					value,
					exam.max_marks
				)
			)
		} else {
			marks[student.student] = mark
		}
	})
	return { marks, errors }
}
