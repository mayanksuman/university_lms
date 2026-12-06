<template>
	<!-- At the foot of Assignment.vue's grading column: on to the next ungraded
	     submission of the same assignment and batch
	     (lms.lms.grading.next_ungraded_submission). -->
	<Button
		v-if="next.data"
		:disabled="dirty"
		:title="dirty ? __('Save this evaluation first.') : undefined"
		@click="
			router.push({
				name: 'AssignmentSubmission',
				params: { assignmentID, submissionName: next.data },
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
import { Button, createResource } from 'frappe-ui'
import { watch } from 'vue'
import router from '@/router'

const props = defineProps<{
	assignmentID: string
	submission: string
	// Unsaved changes here; leaving would lose them.
	dirty: boolean
}>()

const next = createResource({
	url: 'lms.lms.grading.next_ungraded_submission',
	makeParams: () => ({ submission: props.submission }),
})
watch(
	() => props.submission,
	(name) => {
		if (name && name !== 'new') next.reload()
	},
	{ immediate: true },
)
</script>
