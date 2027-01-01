// fork: the batch a learner hands work in for (lms/lms/submission_batch.py). A batch's
// Assessments list adds ?batch= to its links, and every request made from such a page names
// that batch, so a learner in two batches sharing an assessment works in the one they came from.

/** The `batch` the current page was opened for, if any. */
export const submissionBatch = (): string | null =>
	new URLSearchParams(window.location.search).get('batch')

/** Encoded: a header carries Latin-1 only, and a batch's name may be in any script. */
export const batchHeader = (): Record<string, string> => {
	const batch = submissionBatch()
	return batch ? { 'X-LMS-Batch': encodeURIComponent(batch) } : {}
}
