// Whether the grading panel's evaluation is locked for the session user, and who
// graded it if someone else did (spec-grading-lock.md). The server decides
// (lms.lms.grading_lock.get_grading_lock) and its save rule is the real gate;
// this only makes the panel read-only and says why. Reloaded whenever the
// submission's status or grader changes, e.g. after a Grade or a Clear.
import { createResource } from 'frappe-ui'
import { computed, reactive, watch } from 'vue'

export interface GradingLockSubmission {
	name?: string
	status?: string | null
	evaluator?: string | null
}

interface GradingLockAnswer {
	locked: boolean
	grader_name: string | null
	/** When submissions close, while still open: no grade or marks until then. */
	opens_on: string | null
	/** The full name of the submission's batch's assigned evaluator. */
	assigned_evaluator_name: string | null
}

export function useGradingLock(
	submission: () => GradingLockSubmission | null | undefined,
	enabled: () => boolean
) {
	let name = ''
	const resource = createResource({
		url: 'lms.lms.grading_lock.get_grading_lock',
		method: 'POST',
		auto: false,
		makeParams: () => ({ submission: name }),
	})

	watch(
		() => {
			const doc = submission()
			return [enabled(), doc?.name, doc?.status, doc?.evaluator] as const
		},
		([on, current]) => {
			if (!on || !current || current === 'new') {
				resource.data = null
				return
			}
			name = current
			resource.reload()
		},
		{ immediate: true }
	)

	const answer = computed(() => resource.data as GradingLockAnswer | null)
	return reactive({
		locked: computed(() => Boolean(answer.value?.locked)),
		graderName: computed(() => answer.value?.grader_name ?? null),
		opensOn: computed(() => answer.value?.opens_on ?? null),
		assignedEvaluatorName: computed(
			() => answer.value?.assigned_evaluator_name ?? null
		),
	})
}
