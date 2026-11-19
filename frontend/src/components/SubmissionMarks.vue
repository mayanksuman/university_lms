<template>
	<div
		v-if="visible"
		data-testid="submission-marks"
		class="inline-flex items-center gap-1.5 text-sm"
	>
		<span class="text-ink-gray-6">{{ __('Marks') }}</span>
		<span class="font-medium tabular-nums text-ink-gray-9">
			{{ displayMarks(submission?.obtained_marks) }} /
			{{ displayMarks(submission?.max_marks) }}
		</span>
	</div>
</template>

<script setup lang="ts">
// A learner's marks on a graded assignment or programming-exercise submission,
// against the ceiling stored on the submission when it was evaluated. Shown only
// once there is a result and the assessment tracks marks (max_marks > 0). Its
// own component so the busy upstream pages gain one tag each.
import { computed } from 'vue'
import { displayMarks } from '@/utils/marks'

// Assignment results, then programming-exercise results.
const GRADED = ['Pass', 'Fail', 'Passed', 'Failed']

const props = defineProps<{
	submission?: {
		name?: string
		status?: string | null
		obtained_marks?: number | null
		max_marks?: number | null
	} | null
}>()

const visible = computed(
	() =>
		GRADED.includes(props.submission?.status ?? '') &&
		displayMarks(props.submission?.max_marks) > 0
)
</script>
