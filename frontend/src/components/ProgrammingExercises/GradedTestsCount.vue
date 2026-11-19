<template>
	<span
		v-if="total"
		class="text-sm text-ink-gray-6"
		data-testid="graded-tests-count"
	>
		{{ __('Graded tests: {0} of {1} passed').format(passed, total) }}
	</span>
</template>

<script setup lang="ts">
// fork: what a learner learns of the grading of their submission: how many of the
// cases it was graded on passed (every case, exercise_grading.py).
import { computed } from 'vue'

const props = defineProps<{
	submission: { test_cases?: { status?: string }[] } | null
}>()

const total = computed(() => props.submission?.test_cases?.length ?? 0)
const passed = computed(
	() =>
		props.submission?.test_cases?.filter((row) => row.status === 'Passed')
			.length ?? 0,
)
</script>
