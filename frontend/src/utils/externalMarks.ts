// External (offline) assessments (spec-batch-gradebook.md §8.11): the CSV template an
// instructor fills in, and reading it back into marks for upload_external_marks.

import type { Mark } from '@/utils/gradebook'
import {
	parseCsv,
	sortByRoll,
	type ExportStudent,
} from '@/utils/gradebookExport'

export interface ExternalComponent {
	name: string
	title: string
	max_marks: number
}

export const marksHeader = (c: ExternalComponent) =>
	`${c.title} (out of ${c.max_marks})`

const field = (s: string) =>
	/[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s

/**
 * Roll, Student and the marks column, one row per learner in roll-number order. A mark
 * already uploaded is filled in, so uploading the file again changes only what was
 * edited; a learner without one gets a blank cell.
 */
export function externalTemplate(
	students: ExportStudent[],
	component: ExternalComponent,
	existing: Record<string, Mark> = {}
): string {
	const lines = [[__('Roll'), __('Student'), marksHeader(component)]]
	for (const s of sortByRoll(students)) {
		const mark = existing[s.student]
		const value =
			mark?.state === 'graded' && mark.obtained != null
				? String(mark.obtained)
				: ''
		lines.push([s.roll, s.full_name, value])
	}
	return '﻿' + lines.map((l) => l.map(field).join(',')).join('\r\n') + '\r\n'
}

/**
 * The filled-in template as learner (enrollment) -> mark, or '' for a blank cell, which
 * clears a mark. Every problem is listed; with any, nothing should be uploaded.
 */
export function readExternalUpload(
	text: string,
	students: ExportStudent[],
	component: ExternalComponent
): { marks: Record<string, number | ''>; errors: string[] } {
	const [header, ...rows] = parseCsv(text.replace(/^﻿/, '')).filter((r) =>
		r.some((cell) => cell.trim())
	)
	const errors: string[] = []
	const marks: Record<string, number | ''> = {}
	if (!header || header[2]?.trim() !== marksHeader(component)) {
		return {
			marks,
			errors: [
				__(
					'This file is not the template for {0}: its third column must be "{1}".'
				).format(component.title, marksHeader(component)),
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
			marks[student.student] = ''
			return
		}
		const mark = Number(value)
		if (!Number.isFinite(mark)) {
			errors.push(__('Line {0}: {1} is not a number.').format(line, value))
		} else if (mark < 0 || mark > component.max_marks) {
			errors.push(
				__('Line {0}: {1} is not between 0 and {2}.').format(
					line,
					value,
					component.max_marks
				)
			)
		} else {
			marks[student.student] = mark
		}
	})
	return { marks, errors }
}
