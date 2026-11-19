<template>
	<div v-if="graded" class="space-y-2" data-testid="graded-rubric">
		<template v-if="rows.length">
			<div class="text-sm text-ink-gray-6">{{ __('Graded rubric') }}</div>
			<div
				v-for="row in rows"
				:key="row.criterion"
				class="space-y-0.5 rounded-6 border border-outline-gray-2 p-2.5"
			>
				<div class="text-sm font-medium text-ink-gray-9">
					{{ row.criterion_question }}
				</div>
				<div class="text-sm text-ink-gray-8">
					{{ row.level_label }} ({{ row.marks }}) — {{ row.level_description }}
				</div>
				<p v-if="row.comment" class="text-sm text-ink-gray-6">
					{{ row.comment }}
				</p>
			</div>
		</template>
		<p
			v-if="submission?.evaluator"
			class="text-sm text-ink-gray-6"
			data-testid="graded-by"
		>
			{{
				submission?.evaluated_on
					? __('Graded by {0} on {1}').format(
							grader,
							dayjs(submission?.evaluated_on).format('D MMM YYYY, h:mm A')
					  )
					: __('Graded by {0}').format(grader)
			}}
		</p>
	</div>
</template>

<script setup lang="ts">
// A learner's graded rubric, from the snapshot on their submission, and who
// graded it when (spec-assignment-rubric.md §6.3). Rubric text is plain text.
import { computed } from 'vue'
import dayjs from '@/utils/dayjs'
import { parseScores } from '@/utils/rubric'

const props = defineProps<{
	submission?: {
		status?: string | null
		rubric_scores?: unknown
		evaluator?: string | null
		evaluator_name?: string | null
		evaluated_on?: string | null
	} | null
}>()

const graded = computed(() =>
	['Pass', 'Fail'].includes(props.submission?.status ?? '')
)
const rows = computed(() => parseScores(props.submission?.rubric_scores))
const grader = computed(
	() => props.submission?.evaluator_name || props.submission?.evaluator
)
</script>
