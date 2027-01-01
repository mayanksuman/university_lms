// Fork: Assignment Kits (lms/lms/assignment_kit/).
import { submissionBatch } from '@/utils/submissionBatch'

export interface KitTest {
	name: string
	outcome: string
	weight?: number
	message?: string
}

/** A link, not a request, so the batch goes in the address; the kit then names it. */
export const kitUrl = (assignment: string): string => {
	const batch = submissionBatch()
	const query = new URLSearchParams({ assignment, ...(batch ? { batch } : {}) })
	return `/api/method/lms.lms.assignment_kit.kit.download_kit?${query}`
}

/** A Manual + Automatic kit: what a grader gives, the tests giving the rest. */
export interface ManualPart {
	max: number
	marks: number | null
}

/**
 * The page's own copy of a submission. Of a Manual + Automatic one a grader edits the manual
 * part, not the total: saving the total, or Not Graded while the tests are awaited, would
 * overwrite what they gave.
 */
export const forManualPart = <
	T extends {
		status: string
		obtained_marks?: number
		manual_part?: ManualPart | null
	}
>(
	submission: T
): T => {
	const part = submission.manual_part
	if (!part) return { ...submission }
	return {
		...submission,
		obtained_marks: part.marks ?? 0,
		// Pass stands for "given": the server sets the status from both parts.
		status: part.marks === null ? 'Not Graded' : 'Pass',
	}
}

/** The assignment as the grading fields take it: out of the manual part's marks. */
export const gradedPart = <T extends { max_marks?: number }>(
	assignment: T,
	part?: ManualPart | null
): T & { is_manual_part?: boolean } =>
	part
		? { ...assignment, max_marks: part.max, is_manual_part: true }
		: assignment
