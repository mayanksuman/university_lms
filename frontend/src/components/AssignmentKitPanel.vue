<template>
	<div class="space-y-3" data-testid="assignment-kit-panel">
		<p v-if="closed" class="text-p-sm text-ink-gray-7" data-testid="kit-closed">
			{{ closedMessage }}
		</p>
		<!-- Part of the brief, like reference files: downloadable after the close too. -->
		<p v-if="access.data && !access.data.can_download" class="text-p-sm text-ink-gray-7" data-testid="kit-captain-only">
			{{
				access.data.group
					? __('Only your group\'s captain, {0}, can download the kit and submit it.').format(access.data.captain_name)
					: __("You haven't been put in a group yet. Ask your instructor.")
			}}
		</p>
		<div v-else class="flex flex-wrap items-center gap-2">
			<Button variant="solid" size="sm" @click="downloadKit">
				<template #prefix><span class="lucide-download size-4" /></template>
				{{ __('Download kit') }}
			</Button>
		</div>
		<p v-if="!closed && access.data?.can_download !== false" class="text-p-sm text-ink-gray-6">
			{{ __('Submit by running') }}
			<code class="rounded-4 bg-surface-gray-2 px-1">python submit.py</code>
			{{ __('inside the kit folder.') }}
		</p>
		<div
			v-if="results.data && !resultsHeld"
			data-testid="kit-test-results"
			class="space-y-1.5 rounded-6 border border-outline-gray-2 p-3"
		>
			<div class="text-sm text-ink-gray-7">
				{{
					__('Automatic tests: {0} of {1}').format(
						results.data.score,
						results.data.max_marks,
					)
				}}
				<span v-if="results.data.stopped"
					>({{ __(results.data.stopped) }})</span
				>
			</div>
			<ul class="space-y-1">
				<li
					v-for="test in results.data.tests"
					:key="test.name"
					class="flex items-center gap-2 text-sm text-ink-gray-8"
				>
					<span
						:class="
							test.outcome == 'passed'
								? 'lucide-circle-check text-ink-green-6'
								: 'lucide-circle-x text-ink-red-4'
						"
						class="size-4 shrink-0"
						:aria-label="test.outcome == 'passed' ? __('Passed') : __('Failed')"
					/>
					{{ test.name }}
				</li>
			</ul>
		</div>
	</div>
</template>

<script setup lang="ts">
// An Assignment Kit for the learner (ASSIGNMENT_KIT_SPEC.md §4): the kit to
// download, how to submit it, and their test outcomes once the grade is final.
// Mounted by one tag in Assignment.vue, in place of the upload prompt.
import { Button, createResource } from 'frappe-ui'
import { watch } from 'vue'
import {
	useAssessmentSchedule,
	type ScheduledAssessment,
} from '@/composables/useAssessmentSchedule'
import { submissionBatch } from '@/composables/useSubmissionBatch'

const props = defineProps<{
	assignment: string
	submission: string
	// The learner's deadline has passed: no more submitting (the kit still downloads).
	closed?: boolean
	schedule?: ScheduledAssessment
	// The learner's marks wait for their batch to be graded (composables/useResultHold).
	resultsHeld?: boolean
}>()

const { scheduleMessage: closedMessage } = useAssessmentSchedule(
	() => props.schedule,
	{
		opens: { today: '', tomorrow: '', later: '' },
		ended: __('Submission closed on {0} at {1}.'),
	},
)

const downloadKit = () => {
	// The kit is for this batch: submit.py hands in to it alone.
	const batch = submissionBatch()
	const kit =
		`assignment=${encodeURIComponent(props.assignment)}` +
		(batch ? `&batch=${encodeURIComponent(batch)}` : '')
	window.location.href = `/api/method/lms.lms.assignment_kit.kit.download_kit?${kit}`
}

// Group work: only the captain downloads the kit (lms/lms/group_work.py).
const access = createResource({
	url: 'lms.lms.group_work.get_kit_access',
	makeParams: () => ({
		assignment: props.assignment,
		batch: submissionBatch(),
	}),
	auto: true,
})

const results = createResource({
	url: 'lms.lms.assignment_kit.grading.get_test_results',
	makeParams: () => ({ submission: props.submission }),
})

watch(
	() => props.submission,
	(name) => {
		if (name && name !== 'new') results.reload()
	},
	{ immediate: true },
)
</script>
