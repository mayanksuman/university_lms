<template>
	<div v-if="review.data" class="space-y-3" data-testid="kit-review-notes">
		<Alert
			v-if="review.data.submitted_incomplete"
			theme="amber"
			:title="__('Submitted incomplete')"
			:description="review.data.submitted_incomplete"
		/>
		<div v-if="review.data.manifest_issues" class="space-y-1">
			<div class="text-sm text-ink-gray-7">
				{{
					__(
						'Changed after submit.py packed it (worth a look, proves nothing alone)',
					)
				}}
			</div>
			<pre class="whitespace-pre-wrap text-p-sm text-ink-gray-6">{{
				review.data.manifest_issues
			}}</pre>
		</div>
		<div v-if="review.data.automatic" class="space-y-2">
			<div class="flex items-center justify-between gap-2">
				<div class="text-sm text-ink-gray-7">
					{{ __('Automatic tests') }}:
					{{ __(review.data.auto_status || 'Not run yet') }}
					<template v-if="review.data.auto_status == 'Done'">
						— {{ review.data.auto_score }} / {{ review.data.tests_max }}
					</template>
					<Badge v-if="review.data.stale" theme="amber" size="sm" class="ms-1">
						{{ __('Tests changed since this run') }}
					</Badge>
				</div>
				<Button size="sm" :loading="rerun.loading" @click="rerun.submit()">
					{{ __('Re-run tests') }}
				</Button>
			</div>
			<p v-if="keptNote" class="text-p-sm text-ink-gray-6">{{ keptNote }}</p>
			<p
				v-if="review.data.waiting_for"
				class="text-p-sm text-ink-amber-7"
				data-testid="kit-waiting"
			>
				{{
					review.data.waiting_for == 'tests'
						? __(
								'Manual part graded. The grade is complete once the tests have run.',
							)
						: __('Tests done. Grade the manual part to complete the grade.')
				}}
			</p>
			<p v-if="report?.error" class="text-p-sm text-ink-red-4">
				{{ report.error }}
			</p>
			<p v-if="report?.stopped" class="text-p-sm text-ink-amber-7">
				{{ __(report.stopped) }}
			</p>
			<ul v-if="report?.tests?.length" class="space-y-1.5">
				<li v-for="test in report.tests" :key="test.name" class="text-sm">
					<div class="flex items-center gap-2 text-ink-gray-8">
						<span
							:class="
								test.outcome == 'passed'
									? 'lucide-circle-check text-ink-green-6'
									: 'lucide-circle-x text-ink-red-4'
							"
							class="size-4 shrink-0"
							:aria-label="
								test.outcome == 'passed' ? __('Passed') : __('Failed')
							"
						/>
						{{ test.name }}
						<span class="text-ink-gray-6">×{{ test.weight }}</span>
					</div>
					<pre
						v-if="test.message"
						class="ms-6 whitespace-pre-wrap text-p-xs text-ink-gray-6"
						>{{ test.message }}</pre>
				</li>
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
// Beside an Assignment Kit submission's files, for graders (ASSIGNMENT_KIT_SPEC.md
// §5, §6.2, §6.4): what was missing, the manifest check and the automatic run.
// Mounted by one tag in Assignment.vue's grading panel.
import { Alert, Badge, Button, createResource, toast } from 'frappe-ui'
import { computed, watch } from 'vue'

// modified: the submission's, so a Grade or Clear in the panel shows here at once.
const props = defineProps<{ submission: string; modified?: string }>()

const review = createResource({
	url: 'lms.lms.assignment_kit.review.get_kit_review',
	makeParams: () => ({ submission: props.submission }),
})

const rerun = createResource({
	url: 'lms.lms.assignment_kit.grading.rerun_tests',
	makeParams: () => ({ submission: props.submission }),
	onSuccess(queued: number) {
		if (queued) toast.success(__('The tests will run again shortly.'))
		else toast.warning(__('Tests run only from 2 hours after the deadline.'))
		review.reload()
	},
})

const report = computed(() => review.data?.auto_report)

const keptNote = computed(() => {
	const data = review.data
	// Manual + Automatic adds the tests' part to the manual one: nothing is kept over it.
	if (
		!data ||
		data.mixed ||
		data.graded_by != 'Person' ||
		data.auto_status != 'Done'
	)
		return ''
	return __('Tests ran: {0}/{1}, marks kept at {2} (set by {3})').format(
		data.auto_score,
		data.max_marks,
		data.obtained_marks,
		data.evaluator_name,
	)
})

watch(
	() => [props.submission, props.modified],
	([name]) => {
		if (name && name !== 'new') review.reload()
	},
	{ immediate: true },
)
</script>
