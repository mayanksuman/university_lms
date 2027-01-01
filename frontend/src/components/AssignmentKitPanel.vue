<template>
	<div class="space-y-3" data-testid="assignment-kit-panel">
		<!-- Part of the brief, so it downloads after the close too. -->
		<Button
			v-if="!captainOnly"
			variant="solid"
			size="sm"
			:href="kitUrl(assignment)"
			iconLeft="lucide-download"
			:label="__('Download kit')"
		/>
		<p v-if="!closed && !captainOnly" class="text-p-sm text-ink-gray-6">
			{{ __('Submit by running') }}
			<code class="rounded-4 bg-surface-gray-2 px-1">python submit.py</code>
			{{ __('inside the kit folder.') }}
		</p>
		<div
			v-if="results"
			data-testid="kit-test-results"
			class="space-y-1.5 rounded-6 border border-outline-gray-2 p-3"
		>
			<div class="text-sm text-ink-gray-7">
				{{
					__('Automatic tests: {0} of {1}').format(
						results.score,
						results.max_marks
					)
				}}
				<span v-if="results.stopped">({{ __(results.stopped) }})</span>
			</div>
			<ul class="space-y-1">
				<KitTestOutcome
					v-for="test in results.tests"
					:key="test.name"
					:test="test"
				/>
			</ul>
		</div>
	</div>
</template>

<script setup lang="ts">
// Fork: an Assignment Kit for the learner: the kit to download, how to submit it, and their
// test outcomes once the grade is final. In place of the upload prompt in Assignment.vue.
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import KitTestOutcome from '@/components/KitTestOutcome.vue'
import { useFrappeGetCall } from '@/data'
import { kitUrl } from '@/utils/assignmentKit'
import type { KitTest } from '@/utils/assignmentKit'

const props = defineProps<{
	assignment: string
	submission: string
	// Submitting isn't open now.
	closed?: boolean
	// Group work, and they are not the captain.
	captainOnly?: boolean
}>()

const answer = useFrappeGetCall<{
	message: {
		score: number
		max_marks: number
		stopped: string
		tests: KitTest[]
	} | null
}>(
	() =>
		props.submission === 'new'
			? null
			: 'lms.lms.assignment_kit.grading.get_test_results',
	() => ({ submission: props.submission })
)
const results = computed(() => answer.data.value?.message)
</script>
