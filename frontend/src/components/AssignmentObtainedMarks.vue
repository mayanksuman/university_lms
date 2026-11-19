<template>
	<div v-if="maxMarks > 0" class="space-y-2" data-testid="assignment-grading">
		<FormControl
			v-model="submission.obtained_marks"
			:label="__('Obtained marks (out of {0})').format(maxMarks)"
			:description="
				__('Pass at {0}% of max marks or more. Two decimal places at most.').format(
					passingPercentage
				)
			"
			type="number"
			min="0"
			step="0.01"
			:max="maxMarks"
			data-testid="assignment-obtained-marks"
		/>
		<div class="flex items-center gap-2">
			<Button
				variant="solid"
				:loading="busy"
				:disabled="busy || !resource"
				data-testid="assignment-grade"
				@click="grade"
			>
				{{ __('Grade') }}
			</Button>
			<Button
				v-if="graded"
				variant="subtle"
				:disabled="busy || !resource"
				data-testid="assignment-clear-evaluation"
				@click="clear"
			>
				{{ __('Clear evaluation') }}
			</Button>
		</div>
	</div>
</template>

<script setup lang="ts">
// Grading an assignment submission whose assignment tracks marks (max_marks > 0)
// in Assignment.vue's grading panel. The grader enters marks and presses Grade:
// the server sets Pass or Fail from the marks and the assignment's
// passing_percentage (spec-passing-percentage.md, lms/lms/grading.py). Grading
// at 0 marks is just Grade with 0. Clear evaluation withdraws the grade. The
// panel's own Save keeps saving comments; on such an assignment it can't change
// the status or the marks. Its own component so Assignment.vue, a busy upstream
// file, gains only one tag.
import { computed, ref } from 'vue'
import { Button, FormControl, call, toast } from 'frappe-ui'
import { displayMarks } from '@/utils/marks'

interface SubmissionResource {
	reload: () => unknown
}

const props = defineProps<{
	submission: {
		name?: string
		status?: string | null
		obtained_marks?: number | string | null
	}
	assignment?: {
		title?: string
		max_marks?: number | null
		passing_percentage?: number | null
	} | null
	resource?: SubmissionResource | null
}>()

const busy = ref(false)
const maxMarks = computed(() => Math.max(0, displayMarks(props.assignment?.max_marks)))
const passingPercentage = computed(() => props.assignment?.passing_percentage ?? 30)
const graded = computed(() => ['Pass', 'Fail'].includes(props.submission.status ?? ''))

const run = async (method: string, args: Record<string, unknown>, done: string) => {
	if (!props.submission.name || busy.value) return
	busy.value = true
	try {
		await call(method, { submission: props.submission.name, ...args })
		await props.resource?.reload()
		toast.success(done)
	} catch (err) {
		const e = err as { messages?: string[]; message?: string }
		toast.error(e.messages?.[0] || e.message || __('Error'))
	} finally {
		busy.value = false
	}
}

const grade = () =>
	run(
		'lms.lms.grading.grade_submission',
		{ obtained_marks: displayMarks(props.submission.obtained_marks) },
		__('Graded')
	)

const clear = () => {
	if (
		!window.confirm(
			__('This removes the grade and marks. Comments and PDF annotations are kept.')
		)
	)
		return
	run('lms.lms.grading.clear_evaluation', {}, __('Evaluation cleared'))
}
</script>
