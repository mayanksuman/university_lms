<template>
	<div class="space-y-4" data-testid="rubric-grading">
		<div
			v-for="criterion in rubric.criteria"
			:key="criterion.key"
			class="space-y-1.5"
		>
			<!-- Typing a level's key, its first character, picks it. -->
			<FormControl
				type="select"
				:label="criterion.question"
				:description="picked(criterion)?.description || criterion.description"
				:model-value="pickOf(criterion.key)?.level ?? ''"
				:options="options(criterion)"
				:disabled="disabled"
				@update:model-value="
					(level: string) => change(criterion.key, { level })
				"
			/>
			<FormControl
				v-if="picked(criterion)"
				type="textarea"
				:placeholder="__('Comment on this criterion')"
				:aria-label="__('Comment on {0}').format(criterion.question)"
				:model-value="pickOf(criterion.key)?.comment"
				:disabled="disabled"
				@update:model-value="
					(comment: string) => change(criterion.key, { comment })
				"
			/>
		</div>
		<p class="text-sm text-ink-gray-7">
			{{ __('Marks: {0} / {1}').format(sum, assignment.max_marks) }}
			<span v-if="isPartial" class="text-ink-gray-6">
				{{ __('Pick a level on every criterion.') }}
			</span>
		</p>
	</div>
</template>

<script setup lang="ts">
// Fork: grades a submission with the assignment's rubric. The picks go on the submission's
// `rubric_scores`, which the panel's own save sends; no pick is not graded. The server sets
// the marks and Pass or Fail from them (lms/lms/rubric.py).
import { computed } from 'vue'
import { FormControl } from 'frappe-ui'
import {
	keyedLevels,
	parseScores,
	type Rubric,
	type RubricCriterion,
	type RubricScore,
} from '@/utils/rubric'

const props = defineProps<{
	rubric: Rubric
	assignment: { max_marks?: number; passing_percentage?: number }
	submission: {
		status: string
		obtained_marks?: number
		rubric_scores?: string | null
	}
	disabled?: boolean
}>()

const picks = computed(() => parseScores(props.submission.rubric_scores))
const pickOf = (criterion: string) =>
	picks.value.find((pick) => pick.criterion === criterion)
// A level the rubric no longer has is not a pick.
const picked = (criterion: RubricCriterion) =>
	criterion.levels.find((level) => level.key === pickOf(criterion.key)?.level)
const count = computed(() => props.rubric.criteria.filter(picked).length)
const isPartial = computed(
	() => count.value > 0 && count.value < props.rubric.criteria.length
)
const sum = computed(
	() =>
		Math.round(
			props.rubric.criteria.reduce(
				(total, criterion) => total + (picked(criterion)?.marks ?? 0),
				0
			) * 100
		) / 100
)

const options = (criterion: RubricCriterion) => [
	{ label: __('Pick a level'), value: '' },
	...keyedLevels(criterion).map(({ level, key }) => ({
		label: `${key} ${level.label} (${level.marks})`.trim(),
		value: level.key,
	})),
]

const change = (
	criterion: string,
	values: Partial<Pick<RubricScore, 'level' | 'comment'>>
) => {
	const { submission, assignment } = props
	submission.rubric_scores = JSON.stringify(
		props.rubric.criteria
			.map(({ key }) => ({
				criterion: key,
				level: pickOf(key)?.level ?? '',
				comment: pickOf(key)?.comment ?? '',
				...(key === criterion ? values : {}),
			}))
			.filter((pick) => pick.level)
	)
	submission.obtained_marks = sum.value
	const needed =
		(assignment.passing_percentage ?? 0) * (assignment.max_marks ?? 0)
	submission.status = !count.value
		? 'Not Graded'
		: sum.value * 100 >= needed
		? 'Pass'
		: 'Fail'
}
</script>
