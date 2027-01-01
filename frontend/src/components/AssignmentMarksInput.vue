<template>
	<FormControl
		:model-value="
			submission.status == 'Not Graded' ? '' : submission.obtained_marks
		"
		type="number"
		min="0"
		step="any"
		:max="assignment.max_marks"
		:label="
			assignment.is_manual_part
				? __('Manual part, marks out of {0}').format(assignment.max_marks)
				: __('Marks out of {0}').format(assignment.max_marks)
		"
		:description="
			assignment.is_manual_part
				? __('The tests give the rest. Leave empty for not graded.')
				: __('{0}% or more passes. Leave empty for not graded.').format(
						assignment.passing_percentage
				  )
		"
		@update:model-value="setMarks"
	/>
</template>

<script setup lang="ts">
// Fork: replaces the grade select of an assignment that has marks. The server
// sets Pass or Fail from the marks the same way (lms/lms/assessment_marks.py).
import { FormControl } from 'frappe-ui'

const props = defineProps<{
	submission: { status: string; obtained_marks?: number }
	assignment: {
		max_marks?: number
		passing_percentage?: number
		// An Assignment Kit its tests grade too (utils/assignmentKit.ts).
		is_manual_part?: boolean
	}
}>()

const setMarks = (value: string | number | null) => {
	const { submission, assignment } = props
	const empty = value === '' || value === null
	submission.obtained_marks = Number(value)
	const needed =
		(assignment.passing_percentage ?? 0) * (assignment.max_marks ?? 0)
	submission.status = empty
		? 'Not Graded'
		: Number(value) * 100 >= needed
		? 'Pass'
		: 'Fail'
}
</script>
