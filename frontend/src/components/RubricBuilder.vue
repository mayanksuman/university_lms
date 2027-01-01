<template>
	<fieldset
		class="m-0 mt-4 min-w-0 space-y-3 border-0 p-0"
		data-testid="rubric-builder"
	>
		<FormControl
			type="checkbox"
			:label="__('Use a rubric')"
			:model-value="Boolean(assignment.use_rubric)"
			@update:model-value="toggle"
		/>
		<template v-if="assignment.use_rubric && rubric">
			<p
				v-if="!(Number(assignment.max_marks) > 0)"
				class="text-sm text-ink-gray-6"
			>
				{{ __('Set Max marks to use the rubric.') }}
			</p>
			<FormControl
				v-model="rubric.description"
				type="textarea"
				:label="__('Rubric description')"
			/>
			<div
				v-for="(criterion, ci) in rubric.criteria"
				:key="criterion.key"
				class="space-y-2 rounded-6 border border-outline-gray-2 p-3"
				data-testid="rubric-criterion"
			>
				<div class="flex items-end gap-1">
					<FormControl
						v-model="criterion.question"
						class="flex-1"
						:label="__('Criterion {0}').format(ci + 1)"
					/>
					<Button
						variant="ghost"
						:aria-label="__('Move up')"
						:disabled="ci === 0"
						@click="move(ci, -1)"
					>
						<template #icon><span class="lucide-arrow-up size-4" /></template>
					</Button>
					<Button
						variant="ghost"
						:aria-label="__('Move down')"
						:disabled="ci === rubric.criteria.length - 1"
						@click="move(ci, 1)"
					>
						<template #icon><span class="lucide-arrow-down size-4" /></template>
					</Button>
					<Button
						variant="ghost"
						:aria-label="__('Remove criterion')"
						@click="rubric.criteria.splice(ci, 1)"
					>
						<template #icon><span class="lucide-trash-2 size-4" /></template>
					</Button>
				</div>
				<FormControl
					v-model="criterion.description"
					type="textarea"
					:label="__('Description')"
				/>
				<div
					v-for="(level, li) in criterion.levels"
					:key="level.key"
					class="grid grid-cols-[1fr_2fr_5rem_auto] items-end gap-1"
					data-testid="rubric-level"
				>
					<FormControl v-model="level.label" :label="__('Level')" />
					<FormControl v-model="level.description" :label="__('Description')" />
					<FormControl
						:model-value="level.marks"
						type="number"
						min="0"
						step="0.01"
						:label="__('Marks')"
						@update:model-value="(v: string | number) => (level.marks = Number(v) || 0)"
					/>
					<Button
						variant="ghost"
						:aria-label="__('Remove level')"
						@click="criterion.levels.splice(li, 1)"
					>
						<template #icon><span class="lucide-x size-4" /></template>
					</Button>
				</div>
				<Button size="sm" @click="criterion.levels.push(newLevel())">
					{{ __('Add level') }}
				</Button>
			</div>
			<div class="flex items-center justify-between gap-2">
				<Button size="sm" @click="rubric.criteria.push(newCriterion())">
					{{ __('Add criterion') }}
				</Button>
				<span
					class="text-sm"
					:class="problem ? 'text-ink-red-5' : 'text-ink-green-8'"
					data-testid="rubric-total"
				>
					{{
						__('Total {0} / {1}').format(
							rubricTotal(rubric),
							rubricMarks.max_marks
						)
					}}
				</span>
			</div>
			<p
				v-if="problem"
				class="text-sm text-ink-red-5"
				data-testid="rubric-problem"
			>
				{{ problem }}
			</p>
		</template>
	</fieldset>
</template>

<script setup lang="ts">
// Fork: the rubric section of the assignment form. It edits the form's own `use_rubric`
// and `rubric`, so the form's save sends them.
import { computed, watch } from 'vue'
import { Button, FormControl } from 'frappe-ui'
import {
	parseRubric,
	rubricProblem,
	rubricTotal,
	type Rubric,
	type RubricCriterion,
	type RubricLevel,
} from '@/utils/rubric'

const props = defineProps<{
	assignment: {
		max_marks?: number | null
		use_rubric?: number
		rubric?: unknown
	}
	// What an Assignment Kit's tests give of max marks: the rubric adds up to the rest.
	testMarks?: number
}>()

const newLevel = (): RubricLevel => ({
	key: crypto.randomUUID(),
	label: '',
	description: '',
	marks: 0,
})
const newCriterion = (): RubricCriterion => ({
	key: crypto.randomUUID(),
	question: '',
	description: '',
	levels: [newLevel(), newLevel()],
})

// The stored rubric arrives as JSON text; the builder edits it as an object.
watch(
	() => props.assignment.rubric,
	(value) => {
		if (typeof value === 'string') props.assignment.rubric = parseRubric(value)
	},
	{ immediate: true }
)

const rubric = computed(() => props.assignment.rubric as Rubric | null)
const rubricMarks = computed(() => ({
	...props.assignment,
	max_marks: (Number(props.assignment.max_marks) || 0) - (props.testMarks || 0),
}))
const problem = computed(() => rubricProblem(rubricMarks.value))

const toggle = (on: boolean) => {
	props.assignment.use_rubric = on ? 1 : 0
	if (on && !rubric.value)
		props.assignment.rubric = { description: '', criteria: [newCriterion()] }
}

const move = (index: number, step: number) => {
	const criteria = rubric.value!.criteria
	criteria.splice(index + step, 0, ...criteria.splice(index, 1))
}
</script>
