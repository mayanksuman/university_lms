<template>
	<div v-if="maxMarks > 0 && !activeRubric(assignment)" class="space-y-2" data-testid="assignment-grading">
		<FormControl
			v-model="marks"
			:label="
				mixed
					? __('Manual part (out of {0})').format(maxMarks)
					: __('Obtained marks (out of {0})').format(maxMarks)
			"
			:description="
				__('Pass at {0}% of max marks or more. Two decimal places at most.').format(
					passingPercentage
				)
			"
			type="number"
			min="0"
			step="0.01"
			:max="maxMarks"
			:disabled="locked"
			data-testid="assignment-obtained-marks"
		/>
		<div class="flex items-center gap-2">
			<Button
				variant="solid"
				:loading="busy"
				:disabled="busy || !resource || locked"
				data-testid="assignment-grade"
				@click="grade"
			>
				{{ __('Grade') }}
			</Button>
			<Button
				v-if="graded"
				variant="subtle"
				:disabled="busy || !resource || locked"
				data-testid="assignment-clear-evaluation"
				@click="clear"
			>
				{{ clearAction(assignment).label }}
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
// panel's comments are saved with it, and by the panel's own Save; on such an assignment it can't change
// the status or the marks. Its own component so Assignment.vue, a busy upstream
// file, gains only one tag.
import { computed, ref } from 'vue'
import { Button, FormControl, call, toast } from 'frappe-ui'
import { displayMarks } from '@/utils/marks'
import { activeRubric, clearAction, gradedMessage } from '@/utils/rubric'

interface SubmissionResource {
	reload: () => unknown
}

const props = defineProps<{
	submission: {
		name?: string
		status?: string | null
		obtained_marks?: number | string | null
		manual_marks?: number | string | null
	}
	assignment?: {
		title?: string
		max_marks?: number | null
		grading_method?: string | null
		test_marks?: number | null
		passing_percentage?: number | null
		use_rubric?: number
		rubric?: unknown
		enable_scheduling?: number
		schedule_end?: string | null
	} | null
	resource?: SubmissionResource | null
	/** Graded by someone else, so the session user can't change it (spec-grading-lock.md). */
	locked?: boolean
	/** The panel's comments: Grade saves them with the marks. */
	comments?: string | null
}>()
const emit = defineEmits<{ graded: [] }>()

const busy = ref(false)
// Manual + Automatic: the grader gives the manual part, max_marks less the tests' part.
const mixed = computed(() => props.assignment?.grading_method === 'Manual + Automatic')
const maxMarks = computed(() =>
	Math.max(
		0,
		displayMarks(props.assignment?.max_marks) -
			(mixed.value ? displayMarks(props.assignment?.test_marks) : 0)
	)
)
const marks = computed({
	get: () =>
		mixed.value ? props.submission.manual_marks : props.submission.obtained_marks,
	set: (value) => {
		if (mixed.value) props.submission.manual_marks = value
		else props.submission.obtained_marks = value
	},
})
const passingPercentage = computed(() => props.assignment?.passing_percentage ?? 30)
const graded = computed(() => ['Pass', 'Fail'].includes(props.submission.status ?? ''))

const run = async (
	method: string,
	args: Record<string, unknown>,
	done: string | ((result: { status?: string }) => string),
	saved?: () => void
) => {
	if (!props.submission.name || busy.value) return
	busy.value = true
	try {
		const result = await call(method, {
			submission: props.submission.name,
			...args,
		})
		saved?.()
		await props.resource?.reload()
		toast.success(
			typeof done === 'function' ? done(result as { status?: string }) : done
		)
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
		{ obtained_marks: displayMarks(marks.value), comments: props.comments },
		gradedMessage,
		() => emit('graded')
	)

const clear = () => {
	if (
		!window.confirm(clearAction(props.assignment).confirm)
	)
		return
	run('lms.lms.grading.clear_evaluation', {}, __('Evaluation cleared'))
}
</script>
