<template>
	<p
		v-if="assigned.data"
		class="mt-3 text-sm text-ink-gray-6"
		data-testid="quiz-marking-assigned"
	>
		{{ __('Marking assigned to {0}').format(assigned.data) }}
	</p>
	<p
		v-if="submission?.evaluator"
		class="mt-3 text-sm text-ink-gray-6"
		data-testid="quiz-marked-by"
	>
		{{
			submission.evaluated_on
				? __('Marked by {0} on {1}').format(
						submission.evaluator_name || submission.evaluator,
						dayjs(submission.evaluated_on).format('D MMM YYYY, h:mm A'),
					)
				: __('Marked by {0}').format(
						submission.evaluator_name || submission.evaluator,
					)
		}}
	</p>
</template>

<script setup lang="ts">
// Who last marked a quiz submission's Open Ended answers, and when
// (spec-quiz-evaluation.md); and, for staff, who the learner's batch assigned to
// mark it (lms/lms/batch_assessment.py). Its own component so QuizSubmission.vue,
// an upstream page, gains one tag.
import { createResource } from 'frappe-ui'
import { inject, watch } from 'vue'
import dayjs from '@/utils/dayjs'

const props = defineProps<{
	submission?: {
		name?: string
		evaluator?: string | null
		evaluator_name?: string | null
		evaluated_on?: string | null
	} | null
}>()

const user = inject<any>('$user', null)
const assigned = createResource({
	url: 'lms.lms.batch_assessment.get_assigned_evaluator',
	method: 'POST',
	makeParams: () => ({ submission: props.submission?.name }),
	auto: false,
})
watch(
	() => props.submission?.name,
	(name) => {
		const staff =
			user?.data?.is_evaluator ||
			user?.data?.is_instructor ||
			user?.data?.is_moderator
		if (name && staff) assigned.reload?.()
	},
	{ immediate: true },
)
</script>
