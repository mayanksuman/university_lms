<template>
	<FormControl
		v-if="!doc.group_work"
		v-bind="$attrs"
		:model-value="doc.max_marks ?? 0"
		type="number"
		min="0"
		step="any"
		:label="__('Max Marks')"
		:description="__('0 means no marks: only pass or fail counts.')"
		@update:model-value="(value) => (doc.max_marks = Number(value))"
	/>
	<FormControl
		v-if="doc.max_marks"
		v-bind="$attrs"
		:model-value="doc.passing_percentage ?? 30"
		type="number"
		min="0"
		max="100"
		:label="__('Passing Percentage')"
		:description="__('The share of max marks a submission needs to pass.')"
		@update:model-value="(value) => (doc.passing_percentage = Number(value))"
	/>
</template>

<script setup lang="ts">
// Fork: the marks fields of the assignment and programming exercise forms.
import { FormControl } from 'frappe-ui'

defineProps<{
	doc: {
		max_marks?: number
		passing_percentage?: number
		// Max marks is then the sum of its own two fields (GroupWorkFields).
		group_work?: number
	}
}>()
</script>
