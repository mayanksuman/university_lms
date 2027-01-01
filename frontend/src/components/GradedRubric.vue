<template>
	<div v-if="rows.length" class="space-y-2" data-testid="graded-rubric">
		<div
			v-for="row in rows"
			:key="row.criterion"
			class="space-y-0.5 rounded-6 border border-outline-gray-2 p-2.5"
		>
			<div class="text-sm font-medium text-ink-gray-9">
				{{ row.criterion_question }}
			</div>
			<div class="text-sm text-ink-gray-8">
				{{ row.level_label }} ({{ row.marks }}): {{ row.level_description }}
			</div>
			<p v-if="row.comment" class="text-sm text-ink-gray-6">
				{{ row.comment }}
			</p>
		</div>
	</div>
</template>

<script setup lang="ts">
// Fork: what a learner's work was given on each criterion, from the copy on the submission.
import { computed } from 'vue'
import { parseScores } from '@/utils/rubric'

const props = defineProps<{
	submission?: { rubric_scores?: string | null } | null
}>()
const rows = computed(() => parseScores(props.submission?.rubric_scores))
</script>
