<template>
	<span
		v-if="
			submission?.max_marks &&
			submission.status &&
			submission.status != 'Not Graded'
		"
		class="text-sm text-ink-gray-7"
	>
		{{
			__('{0} of {1} marks').format(
				submission.obtained_marks ?? 0,
				submission.max_marks
			)
		}}
	</span>
</template>

<script setup lang="ts">
// Fork: what a graded assignment or programming exercise submission earned.
defineProps<{
	submission?: {
		status?: string
		obtained_marks?: number
		max_marks?: number
	} | null
}>()
</script>
