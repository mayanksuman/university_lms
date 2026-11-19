<template>
	<div
		v-if="results.length"
		role="status"
		class="flex shrink-0 items-start gap-x-2 border-t border-outline-gray-1 bg-surface-blue-1 px-3.5 py-2.5"
		data-testid="run-tests-notice"
	>
		<span
			class="lucide-info mt-0.5 size-4 shrink-0 text-ink-blue-8"
			aria-hidden="true"
		/>
		<div class="space-y-0.5 text-sm text-ink-blue-8">
			<p class="text-sm-medium" data-testid="run-tests-count">
				{{
					__('Visible tests: {0} of {1} passed.').format(passed, results.length)
				}}
			</p>
			<p v-if="canSubmit">
				{{
					__(
						'This test run is not saved. Press Submit to hand in your code; it is then graded on every test, hidden ones included.',
					)
				}}
			</p>
			<p v-else>
				{{ __('Submitting is closed, so this test run is practice only.') }}
			</p>
		</div>
	</div>
</template>

<script setup lang="ts">
// fork: what a learner's Run and Test showed, and that it is not their submission:
// Submit hands the code in, graded on every test, hidden ones included (lms/lms/exercise_grading.py).
import { computed } from 'vue'
import type { TestCaseResult } from '@/components/ProgrammingExercises/ExerciseTestCases.vue'

const props = defineProps<{ results: TestCaseResult[]; canSubmit: boolean }>()

const passed = computed(
	() => props.results.filter((row) => row.status === 'Passed').length,
)
</script>
