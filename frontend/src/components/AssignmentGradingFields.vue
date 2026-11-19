<template>
	<fieldset
		:disabled="disabled"
		class="m-0 mt-4 min-w-0 space-y-4 border-0 p-0"
	>
		<MaxMarksInput
			:locked="rubricLocked"
			:model-value="assignment.max_marks ?? 0"
			@update:model-value="(value: number) => (assignment.max_marks = value)"
		/>
		<PassingPercentageInput
			v-if="Number(assignment.max_marks) > 0"
			:model-value="assignment.passing_percentage ?? 30"
			@update:model-value="(value: number) => (assignment.passing_percentage = value)"
		/>
		<RubricBuilder :assignment="assignment" :disabled="disabled" />
	</fieldset>
</template>

<script setup lang="ts">
// The grading fields of the assignment editor (AssignmentForm.vue), mounted after
// upstream's fields by one tag. They edit the form's own object, so its save
// sends them; a field the user never touches on a new assignment takes the
// server's default (utils/assignmentGrading.ts).
import MaxMarksInput from '@/components/MaxMarksInput.vue'
import PassingPercentageInput from '@/components/PassingPercentageInput.vue'
import RubricBuilder from '@/components/RubricBuilder.vue'

defineProps<{
	assignment: {
		max_marks?: number
		passing_percentage?: number
		use_rubric?: number
		rubric?: unknown
	}
	disabled?: boolean
	/** The saved assignment's rubric is on: max marks follows it. */
	rubricLocked?: boolean
}>()
</script>
