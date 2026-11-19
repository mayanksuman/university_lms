<template>
	<p
		v-if="name"
		class="text-sm text-ink-gray-6"
		data-testid="assigned-evaluator-label"
	>
		{{ __('Grading assigned to {0}').format(name) }}
	</p>
</template>

<script setup lang="ts">
// "Grading assigned to {full name}": the assigned evaluator of the submission's
// batch, as get_grading_lock names it (lms/lms/batch_assessment.py). Nothing
// shows when none is assigned. Its own component so Assignment.vue, a busy
// upstream file, gains only one tag.
defineProps<{ name?: string | null }>()
</script>
