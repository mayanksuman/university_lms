<template>
	<fieldset
		:disabled="disabled"
		class="m-0 min-w-0 space-y-4 border-0 p-0"
	>
		<template v-if="part !== 'rubric'">
			<BooleanSwitch
				:model-value="Boolean(assignment.group_work)"
				@update:model-value="(on: number | boolean) => setGroupWork(Boolean(on))"
				size="sm"
				:label="__('Group Work')"
				:description="__('Learners hand it in as groups; only each group\'s captain submits. Groups are made per batch.')"
			/>
			<template v-if="assignment.group_work">
				<FormControl
					type="number"
					min="0"
					step="0.01"
					:model-value="assignment.max_group_marks ?? 0"
					@update:model-value="(v: string) => setGroupMarks('max_group_marks', v)"
					:label="__('Max Group Marks')"
					:description="__('Given once per group, the same to every member. Above 0.')"
				/>
				<FormControl
					type="number"
					min="0"
					step="0.01"
					:model-value="assignment.max_individual_marks ?? 0"
					@update:model-value="(v: string) => setGroupMarks('max_individual_marks', v)"
					:label="__('Max Individual Marks')"
					:description="__('Given per member, e.g. by their declared contribution. 0 for none. Max marks is the sum.')"
				/>
			</template>
		</template>
		<MaxMarksInput
			v-if="part !== 'rubric' && !assignment.group_work"
			:locked="rubricLocked"
			:model-value="assignment.max_marks ?? 0"
			@update:model-value="(value: number) => (assignment.max_marks = value)"
		/>
		<PassingPercentageInput
			v-if="part !== 'rubric' && Number(assignment.max_marks) > 0"
			:model-value="assignment.passing_percentage ?? 30"
			@update:model-value="(value: number) => (assignment.passing_percentage = value)"
		/>
		<RubricBuilder
			v-if="part !== 'settings'"
			:assignment="assignment"
			:disabled="disabled"
		/>
	</fieldset>
</template>

<script setup lang="ts">
// The grading fields of the assignment editor (AssignmentForm.vue), mounted twice
// by the page: marks and passing percentage in its settings pane, the rubric in
// its main pane. They edit the form's own object, so its save
// sends them; a field the user never touches on a new assignment takes the
// server's default (utils/assignmentGrading.ts).
import { FormControl } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import MaxMarksInput from '@/components/MaxMarksInput.vue'
import PassingPercentageInput from '@/components/PassingPercentageInput.vue'
import RubricBuilder from '@/components/RubricBuilder.vue'

const props = defineProps<{
	assignment: {
		group_work?: number
		max_group_marks?: number
		max_individual_marks?: number
		max_marks?: number
		passing_percentage?: number
		use_rubric?: number
		rubric?: unknown
	}
	disabled?: boolean
	/** The saved assignment's rubric is on: max marks follows it. */
	rubricLocked?: boolean
	/** Only marks and passing percentage (the page's settings pane), or only the
	 * rubric (its main pane); both when unset. */
	part?: 'settings' | 'rubric'
}>()

// Group work: max marks is group marks plus individual marks (lms/lms/group_work.py).
function setGroupMarks(field: 'max_group_marks' | 'max_individual_marks', value: string) {
	props.assignment[field] = Number(value) || 0
	props.assignment.max_marks =
		Number(props.assignment.max_group_marks || 0) + Number(props.assignment.max_individual_marks || 0)
}
function setGroupWork(on: boolean) {
	props.assignment.group_work = on ? 1 : 0
	if (on) setGroupMarks('max_group_marks', String(props.assignment.max_group_marks ?? 0))
}
</script>
