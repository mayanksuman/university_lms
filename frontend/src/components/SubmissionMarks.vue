<template>
	<p v-if="isGraded" class="text-sm text-ink-gray-7">
		<template v-if="submission?.max_marks">
			{{
				__('{0} of {1} marks').format(
					submission.obtained_marks ?? 0,
					submission.max_marks
				)
			}}
		</template>
		<span v-if="submission?.evaluator_name" class="block text-ink-gray-6">
			{{
				__('Graded by {0} on {1}').format(
					submission.evaluator_name,
					dayjs(submission.evaluated_on).format('D MMM YYYY')
				)
			}}
		</span>
	</p>
</template>

<script setup lang="ts">
// Fork: what a graded assignment or programming exercise submission earned, and who graded it.
import { computed } from 'vue'
import dayjs from '@/utils/dayjs'

const props = defineProps<{
	submission?: {
		status?: string
		obtained_marks?: number
		max_marks?: number
		evaluator_name?: string | null
		evaluated_on?: string | null
	} | null
}>()
const isGraded = computed(
	() => props.submission?.status && props.submission.status != 'Not Graded'
)
</script>
