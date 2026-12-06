// Whether the current user's submitted file is closed to them: a learner's is,
// once every batch they take the assignment in has ended
// (lms/lms/submission_access.py). Staff: never.
import { createResource } from 'frappe-ui'
import { computed, watch } from 'vue'
import type { ComputedRef } from 'vue'

export function useSubmissionFilesClosed(
	submission: () => string,
): ComputedRef<boolean> {
	const access = createResource({
		url: 'lms.lms.submission_access.get_file_access',
		makeParams: () => ({ submission: submission() }),
	})
	watch(
		submission,
		(name) => {
			if (name && name !== 'new') access.reload()
		},
		{ immediate: true },
	)
	return computed(() => Boolean(access.data?.closed))
}
