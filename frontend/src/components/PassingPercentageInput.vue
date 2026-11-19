<template>
	<FormControl
		:model-value="modelValue"
		type="number"
		min="0"
		max="100"
		step="1"
		:label="__('Passing Percentage')"
		:description="
			__(
				'A submission passes when its marks are at least this percentage of max marks, and fails otherwise.'
			)
		"
		data-testid="passing-percentage-input"
		@update:model-value="update"
	/>
</template>

<script setup lang="ts">
// Passing percentage of an assignment or a programming exercise, for their
// editors, next to MaxMarksInput. Only meaningful when max marks is above 0
// (spec-passing-percentage.md); the editors show it only then. The server keeps
// it within 0-100 (lms/lms/assessment_marks.py). Its own component so the busy
// upstream editors gain one tag each.
import { FormControl } from 'frappe-ui'

defineProps<{ modelValue: number | null | undefined }>()
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()

const update = (value: string | number | null) => {
	const n = Math.round(Number(value))
	emit('update:modelValue', Number.isFinite(n) ? Math.min(100, Math.max(0, n)) : 0)
}
</script>
