<template>
	<div v-if="rubric" class="space-y-2" data-testid="rubric-preview">
		<div class="text-sm text-ink-gray-6">{{ __('Rubric') }}</div>
		<p v-if="rubric.description" class="text-sm text-ink-gray-8">
			{{ rubric.description }}
		</p>
		<div
			v-for="criterion in rubric.criteria"
			:key="criterion.key"
			class="space-y-1 rounded-6 border border-outline-gray-2 p-2.5"
		>
			<div class="text-sm font-medium text-ink-gray-9">
				{{ criterion.question }}
			</div>
			<p v-if="criterion.description" class="text-sm text-ink-gray-6">
				{{ criterion.description }}
			</p>
			<ul class="space-y-0.5">
				<li
					v-for="{ level } in keyedLevels(criterion)"
					:key="level.key"
					class="text-sm text-ink-gray-7"
				>
					<span class="font-medium">{{ level.label }} ({{ level.marks }})</span>
					— {{ level.description }}
				</li>
			</ul>
		</div>
	</div>
</template>

<script setup lang="ts">
// The assignment's current rubric, read-only, under its question
// (spec-assignment-rubric.md §6.3). Rubric text is plain text, never HTML.
import { computed } from 'vue'
import { activeRubric, keyedLevels } from '@/utils/rubric'

const props = defineProps<{ assignment?: Parameters<typeof activeRubric>[0] }>()
const rubric = computed(() => activeRubric(props.assignment))
</script>
