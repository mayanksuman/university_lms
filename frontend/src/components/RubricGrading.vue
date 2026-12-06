<template>
	<div v-if="rubric" class="space-y-4" data-testid="rubric-grading">
		<div
			v-for="criterion in rubric.criteria"
			:key="criterion.key"
			class="space-y-1.5"
			data-testid="rubric-grading-criterion"
		>
			<div class="text-sm font-medium text-ink-gray-9">
				{{ criterion.question }}
			</div>
			<p v-if="criterion.description" class="text-sm text-ink-gray-6">
				{{ criterion.description }}
			</p>
			<!-- A native select: typing a level's key (its first character) picks it. -->
			<FormControl
				type="select"
				:aria-label="criterion.question"
				:model-value="picks[criterion.key].level"
				:options="options(criterion)"
				:disabled="locked || !!opensOn"
				@update:model-value="(level: string) => (picks[criterion.key].level = level)"
			/>
			<p v-if="picked(criterion)" class="text-sm text-ink-gray-6">
				{{ picked(criterion)!.description }}
			</p>
			<FormControl
				type="textarea"
				:placeholder="__('Comment on this criterion')"
				:aria-label="__('Comment on {0}').format(criterion.question)"
				:model-value="picks[criterion.key].comment"
				:disabled="locked"
				@update:model-value="(text: string) => setComment(criterion.key, text)"
			/>
		</div>
		<div class="text-sm font-medium text-ink-gray-9" data-testid="rubric-marks">
			{{ __('Marks: {0} / {1}').format(sum, total) }}
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<Button
				variant="solid"
				:loading="busy"
				:disabled="busy || !allPicked || locked || !!opensOn"
				data-testid="rubric-grade"
				@click="grade"
			>
				{{ __('Grade') }}
			</Button>
			<Button
				v-if="graded"
				variant="subtle"
				:disabled="busy || locked || !!opensOn"
				data-testid="rubric-clear"
				@click="clear"
			>
				{{ clearAction(assignment).label }}
			</Button>
			<span v-if="!allPicked" class="text-sm text-ink-gray-6">
				{{
					__('Pick a level on all {0} criteria').format(rubric.criteria.length)
				}}
			</span>
		</div>
	</div>
</template>

<script setup lang="ts">
// Grading a submission with the assignment's rubric (spec-assignment-rubric.md
// §6.2): a level per criterion and an optional comment, then Grade. Comments on
// already graded criteria are written into the submission's rubric_scores, so
// the panel's Save keeps them; the server keeps nothing else from that save.
// Its own component so Assignment.vue gains one tag.
import { computed, reactive, ref, watch } from 'vue'
import { Button, FormControl, call, toast } from 'frappe-ui'
import {
	activeRubric,
	clearAction,
	gradedMessage,
	keyedLevels,
	parseScores,
	type RubricCriterion,
} from '@/utils/rubric'

const props = defineProps<{
	assignment?: {
		use_rubric?: number
		max_marks?: number | null
		rubric?: unknown
		enable_scheduling?: number
		schedule_end?: string | null
	} | null
	submission: { name?: string; status?: string | null; rubric_scores?: unknown }
	resource?: { reload: () => unknown } | null
	/** Graded by someone else: nothing can change (spec-grading-lock.md). */
	locked?: boolean
	/** Submissions are still open until then: picks wait, comments don't. */
	opensOn?: string | null
	/** The panel's comments: Grade saves them with the marks. */
	comments?: string | null
}>()
const emit = defineEmits<{ graded: [] }>()

const rubric = computed(() => activeRubric(props.assignment))
const graded = computed(() =>
	['Pass', 'Fail'].includes(props.submission.status ?? '')
)
const busy = ref(false)
// The scores as setComment last wrote them: not news, the picks stay.
let ownScores = ''
const picks = reactive<Record<string, { level: string; comment: string }>>({})

// Start from the stored picks, where their criterion and level still exist.
watch(
	[rubric, () => props.submission.rubric_scores],
	([, scores]) => {
		if (scores && scores === ownScores) return // a comment typed here
		const stored = Object.fromEntries(
			parseScores(props.submission.rubric_scores).map((row) => [
				row.criterion,
				row,
			])
		)
		for (const criterion of rubric.value?.criteria || []) {
			const row = stored[criterion.key]
			const level = criterion.levels.some((l) => l.key === row?.level)
				? row!.level
				: ''
			picks[criterion.key] = { level, comment: row?.comment || '' }
		}
	},
	{ immediate: true }
)

const options = (criterion: RubricCriterion) => [
	{ label: __('Pick a level'), value: '' },
	...keyedLevels(criterion).map(({ level, key }) => ({
		label: `${key ? key + ' — ' : ''}${level.label} (${level.marks})`,
		value: level.key,
	})),
]

const picked = (criterion: RubricCriterion) =>
	criterion.levels.find((level) => level.key === picks[criterion.key]?.level)

const sum = computed(
	() =>
		Math.round(
			(rubric.value?.criteria || []).reduce(
				(total, c) => total + (picked(c)?.marks || 0),
				0
			) * 100
		) / 100
)
// The rubric's own total: max_marks, or less on an Automatic kit whose tests give the rest.
const total = computed(
	() =>
		Math.round(
			(rubric.value?.criteria || []).reduce(
				(all, c) => all + Math.max(0, ...c.levels.map((level) => level.marks)),
				0
			) * 100
		) / 100
)
const allPicked = computed(() =>
	(rubric.value?.criteria || []).every((c) => picked(c))
)

const setComment = (criterion: string, text: string) => {
	picks[criterion].comment = text
	const rows = parseScores(props.submission.rubric_scores)
	const row = rows.find((r) => r.criterion === criterion)
	if (!row) return // saved with the next Grade
	row.comment = text
	ownScores = JSON.stringify(rows)
	props.submission.rubric_scores = ownScores
}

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
		{
			rubric_scores: (rubric.value?.criteria || []).map((c) => ({
				criterion: c.key,
				level: picks[c.key].level,
				comment: picks[c.key].comment,
			})),
			comments: props.comments,
		},
		gradedMessage,
		() => emit('graded')
	)

const clear = () => {
	if (!window.confirm(clearAction(props.assignment).confirm)) return
	run('lms.lms.grading.clear_evaluation', {}, __('Evaluation cleared'))
}
</script>
