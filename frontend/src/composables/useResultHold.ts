// Whether a learner's own marks on a quiz, assignment or programming exercise
// are held: until every submission to it from their batch is graded, their
// submission pages leave the marks out (lms/lms/result_release.py).
//
// Staff always see marks. A learner looking at someone else's work isn't
// possible, and nothing is held for a submission the viewer doesn't own. While
// the answer loads, or if it fails, the marks stay hidden.
import { computed, shallowRef, watch } from 'vue'
import { createResource } from 'frappe-ui'
import { submissionBatch } from '@/composables/useSubmissionBatch'

export type HeldAssessment =
	'LMS Quiz' | 'LMS Assignment' | 'LMS Programming Exercise'

interface Viewer {
	name?: string
	is_moderator?: boolean
	is_instructor?: boolean
	is_evaluator?: boolean
}

interface Options {
	type: HeldAssessment
	name: () => string | null | undefined
	// The submission's learner; the viewer's own attempt when there is no submission yet.
	member: () => string | null | undefined
	viewer: () => Viewer | null | undefined
	// Whether the page has any marks to hide yet (a graded submission, a score):
	// the server is asked only then.
	when?: () => boolean
}

export const isStaff = (viewer: Viewer | null | undefined): boolean =>
	Boolean(viewer?.is_moderator || viewer?.is_instructor || viewer?.is_evaluator)

export function useResultHold({
	type,
	name,
	member,
	viewer,
	when = () => true,
}: Options) {
	const applies = computed(() => {
		const who = viewer()
		return Boolean(
			when() && name() && who?.name && member() === who.name && !isStaff(who),
		)
	})
	// Made on first need, so a page with nothing to hide sends no request.
	const hold = shallowRef<ReturnType<typeof createResource> | null>(null)
	const ask = () => {
		if (!applies.value) return
		hold.value ??= createResource({
			url: 'lms.lms.result_release.get_result_hold',
			makeParams: () => ({
				assessment_type: type,
				assessment_name: name(),
				batch: submissionBatch(),
			}),
		})
		hold.value.reload()
	}
	watch(() => [applies.value, name()], ask, { immediate: true })
	const held = computed(() => {
		if (!applies.value) return false
		const data = hold.value?.data as { held?: boolean } | null | undefined
		return data ? Boolean(data.held) : true
	})
	return { held, reload: ask }
}
