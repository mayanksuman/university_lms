<template>
	<Button
		v-if="next"
		:disabled="isUnsaved"
		:title="isUnsaved ? __('Save this evaluation first.') : undefined"
		@click="
			router.push({
				name: 'AssignmentSubmission',
				params: { assignmentID, submissionName: next },
			})
		"
	>
		{{ __('Next ungraded') }}
		<template #suffix>
			<span class="lucide-arrow-right size-4" aria-hidden="true" />
		</template>
	</Button>
</template>

<script setup lang="ts">
// Fork: on to the next ungraded submission of the same assignment and batch
// (lms.lms.grading_lock.next_ungraded_submission).
import { Button } from 'frappe-ui'
import { computed, ref, watch } from 'vue'
import { useFrappeGetCall } from '@/data'
import router from '@/router'

interface Evaluation {
	name: string
	status: string
	obtained_marks?: number
	rubric_scores?: string | null
}
const props = defineProps<{
	assignmentID: string
	// The page's copy: the panel edits it in place, a load or a save replaces it.
	submission: Evaluation
	// The comments have unsaved changes; leaving would lose them.
	dirty: boolean
}>()

const answer = useFrappeGetCall<{ message: string | null }>(
	'lms.lms.grading_lock.next_ungraded_submission',
	() => ({ submission: props.submission.name })
)
const next = computed(() => answer.data.value?.message)

const gradeOf = (doc: Evaluation) =>
	JSON.stringify([doc.status, doc.obtained_marks, doc.rubric_scores])
const saved = ref(gradeOf(props.submission))
watch(
	() => props.submission,
	(doc) => {
		saved.value = gradeOf(doc)
		answer.mutate()
	}
)
const isUnsaved = computed(
	() => props.dirty || gradeOf(props.submission) !== saved.value
)
</script>
