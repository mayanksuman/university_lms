// A batch's learners from a CSV (lms/lms/batch_csv_enrollment.py): the template an
// instructor fills in, and reading the filled-in file back into the enroll list.
import { parseCsv } from '@/utils/gradebookExport'

// In the Enroll Students table's order.
export const CSV_COLUMNS = ['Name', 'Roll Number', 'Email'] as const

export interface CsvLearner {
	/** The file's line number, for messages. */
	line: number
	roll_number: string
	full_name: string
	email: string
}

/** The header row, with a BOM so a spreadsheet opens it as UTF-8. */
export const csvTemplate = (): string => '﻿' + CSV_COLUMNS.join(',') + '\r\n'

/** Each learner row, found by header name in any order; blank rows are skipped. */
export function readCsvLearners(text: string): {
	learners: CsvLearner[]
	error: string | null
} {
	const [header, ...rows] = parseCsv(text.replace(/^﻿/, ''))
	const at = (name: string) =>
		(header || []).findIndex(
			(h) => h.trim().toLowerCase() === name.toLowerCase(),
		)
	const [name, roll, email] = CSV_COLUMNS.map(at)
	if (email < 0 || name < 0)
		return {
			learners: [],
			error: __('The file needs the columns {0}, as in the template.').format(
				CSV_COLUMNS.join(', '),
			),
		}
	const learners = rows
		.map((row, i) => ({
			line: i + 2,
			roll_number: (roll < 0 ? '' : row[roll] || '').trim(),
			full_name: (row[name] || '').trim(),
			email: (row[email] || '').trim(),
		}))
		.filter((l) => l.roll_number || l.full_name || l.email)
	return {
		learners,
		error: learners.length ? null : __('The file has no learners.'),
	}
}
