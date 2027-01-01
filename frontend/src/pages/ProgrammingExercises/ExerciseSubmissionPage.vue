<!-- fork: the exercise's own page, asking a learner in several of its batches which one. -->
<template>
	<AskBatch
		doctype="LMS Programming Exercise"
		:name="submissionID === 'new' ? exerciseID : ''"
	>
		<ProgrammingExerciseSubmission
			:exerciseID="exerciseID"
			:submissionID="submissionID"
		/>
	</AskBatch>
</template>

<script setup lang="ts">
import AskBatch from '@/components/Assessment/AskBatch.vue'
import ProgrammingExerciseSubmission from '@/pages/ProgrammingExercises/ProgrammingExerciseSubmission.vue'

defineProps<{ exerciseID: string; submissionID: string }>()
</script>
