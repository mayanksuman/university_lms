// Fork: whether the current user's submitted file is closed to them: a learner's is, once the
// batch it was made in has ended (lms/lms/submission_access.py). Staff: never.
import { computed } from 'vue'
import type { ComputedRef } from 'vue'
import { useFrappeGetCall } from '@/data'

/** `submission` gives null while there is no submitted file to ask about. */
export function useSubmissionFilesClosed(
	submission: () => string | null
): ComputedRef<boolean> {
	const answer = useFrappeGetCall<{ message: { closed: boolean } }>(
		() => (submission() ? 'lms.lms.submission_access.get_file_access' : null),
		() => ({ submission: submission() })
	)
	return computed(() => Boolean(answer.data.value?.message?.closed))
}
