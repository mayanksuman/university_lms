<template>
	<div v-if="review" class="space-y-3" data-testid="kit-review-notes">
		<Alert
			v-if="review.submitted_incomplete"
			theme="amber"
			:title="__('Submitted incomplete')"
			:description="review.submitted_incomplete"
		/>
		<div v-if="review.manifest_issues" class="space-y-1">
			<div class="text-sm text-ink-gray-7">
				{{
					__(
						'Changed after submit.py packed it (worth a look, proves nothing alone)'
					)
				}}
			</div>
			<pre class="whitespace-pre-wrap text-p-sm text-ink-gray-6">{{
				review.manifest_issues
			}}</pre>
		</div>
		<div v-if="review.automatic" class="space-y-2">
			<div class="flex items-center justify-between gap-2">
				<div class="text-sm text-ink-gray-7">
					{{ __('Automatic tests') }}:
					{{ __(review.auto_status || 'Not run yet') }}
					<template v-if="review.auto_status == 'Done'">
						— {{ review.auto_score }} / {{ review.tests_max }}
					</template>
					<Badge v-if="review.stale" theme="amber" size="sm" class="ms-1">
						{{ __('Tests changed since this run') }}
					</Badge>
				</div>
				<Button size="sm" :loading="isQueueing" @click="rerun">
					{{ __('Re-run tests') }}
				</Button>
			</div>
			<p v-if="keptNote" class="text-p-sm text-ink-gray-6">{{ keptNote }}</p>
			<p
				v-if="review.waiting_for"
				class="text-p-sm text-ink-amber-7"
				data-testid="kit-waiting"
			>
				{{
					review.waiting_for == 'tests'
						? __(
								'Manual part graded. The grade is complete once the tests have run.'
						  )
						: __('Tests done. Grade the manual part to complete the grade.')
				}}
			</p>
			<p v-if="review.mixed && review.status != 'Not Graded'" class="text-p-sm">
				{{
					__('Both parts: {0} of {1}, {2}').format(
						review.obtained_marks,
						review.max_marks,
						__(review.status)
					)
				}}
			</p>
			<p v-if="report?.error" class="text-p-sm text-ink-red-4">
				{{ report.error }}
			</p>
			<p v-if="report?.stopped" class="text-p-sm text-ink-amber-7">
				{{ __(report.stopped) }}
			</p>
			<ul v-if="report?.tests?.length" class="space-y-1.5">
				<KitTestOutcome
					v-for="test in report.tests"
					:key="test.name"
					:test="test"
				/>
			</ul>
			<div v-if="report?.cell_errors?.length" class="text-p-sm text-ink-gray-6">
				{{ __('Cell errors') }}:
				<span
					v-for="error in report.cell_errors"
					:key="error.cell"
					class="block"
				>
					{{ __('cell {0}: {1}').format(error.cell, error.error) }}
				</span>
			</div>
			<div
				v-if="report?.skipped_shell?.length"
				class="text-p-sm text-ink-gray-6"
			>
				{{ __('Skipped shell lines') }}: {{ report.skipped_shell.join(', ') }}
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
// Fork: beside an Assignment Kit submission's files, for graders: what was missing, the
// manifest check and the automatic run. Mounted by one tag in Assignment.vue's grading panel.
import { Alert, Badge, Button, toast } from 'frappe-ui'
import { computed, watch } from 'vue'
import KitTestOutcome from '@/components/KitTestOutcome.vue'
import { useFrappeGetCall, useFrappePostCall } from '@/data'
import type { FrappeError } from '@/data'

// The page's copy of the submission, replaced by each load and save.
const props = defineProps<{ submission: { name: string } }>()

const answer = useFrappeGetCall(
	'lms.lms.assignment_kit.review.get_kit_review',
	() => ({ submission: props.submission.name })
)
const review = computed(() => answer.data.value?.message)
const report = computed(() => review.value?.auto_report)
watch(
	() => props.submission,
	() => answer.mutate()
)

const { call, loading: isQueueing } = useFrappePostCall(
	'lms.lms.assignment_kit.grading.rerun_tests'
)
const rerun = () =>
	call({ submission: props.submission.name })
		.then(({ message }) => {
			if (message) toast.success(__('The tests will run again shortly.'))
			else toast.warning(__('Tests run only from 2 hours after the deadline.'))
			answer.mutate()
		})
		.catch((err: FrappeError) => toast.error(err.messages?.[0] || err.message))

const keptNote = computed(() => {
	const data = review.value ?? {}
	// Manual + Automatic adds the tests' part to the manual one: nothing is kept over it.
	if (data.mixed || data.graded_by != 'Person' || data.auto_status != 'Done')
		return ''
	return __('Tests ran: {0}/{1}, marks kept at {2} (set by {3})').format(
		data.auto_score,
		data.max_marks,
		data.obtained_marks,
		data.evaluator_name
	)
})
</script>
