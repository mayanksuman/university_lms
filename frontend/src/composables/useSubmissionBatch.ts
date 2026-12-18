// fork: the batch a learner hands work in for (lms/lms/submission_batch.py). A learner in two
// batches that share a quiz or programming exercise opens it from one batch's Assessments
// list, which adds ?batch= to the link; the page sends it with the submission, so the
// server files it in that batch instead of guessing from the windows.
import router from '@/router'

/** The `batch` the current page was opened for, if any. */
export function submissionBatch(): string | undefined {
	// Guarded: a page can run without a current route (embedded, or under test).
	const batch = router?.currentRoute?.value?.query?.batch
	return typeof batch === 'string' && batch ? batch : undefined
}

/** `route` with `?batch=` added, for links from a batch's pages. */
export function withBatch<T extends { query?: Record<string, unknown> }>(
	route: T,
	batch?: string | null,
): T {
	return batch ? { ...route, query: { ...route.query, batch } } : route
}
