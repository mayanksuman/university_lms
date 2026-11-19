<template>
	<FormControl
		:model-value="modelValue"
		type="number"
		min="0"
		step="0.01"
		:label="__('Max Marks')"
		:disabled="locked"
		:description="
			locked
				? __('If Use a rubric is on, max marks is decided by the rubric.')
				: __(
						'Two decimal places at most. 0 means marks are not tracked and the pass/fail result alone counts.'
					)
		"
		data-testid="max-marks-input"
		@update:model-value="update"
	/>
</template>

<script setup lang="ts">
// Max marks of an assignment or a programming exercise, for their editors
// (AssignmentForm.vue, ProgrammingExerciseForm.vue). The server rounds to two
// decimal places (lms/lms/assessment_marks.py). Its own component so the busy
// upstream editors gain one tag each.
import { FormControl } from 'frappe-ui'
import { displayMarks } from '@/utils/marks'

defineProps<{ modelValue: number | null | undefined; locked?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()

const update = (value: string | number | null) =>
	emit('update:modelValue', Math.max(0, displayMarks(value)))
</script>
