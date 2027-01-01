<template>
	<BooleanSwitch
		:model-value="doc.group_work ? 1 : 0"
		size="sm"
		:label="__('Group Work')"
		:description="
			__(
				'Learners hand it in as groups, made in each batch. Only a group\'s captain submits.'
			)
		"
		@update:model-value="(on: unknown) => set('group_work', on ? 1 : 0)"
	/>
	<template v-if="doc.group_work">
		<FormControl
			v-for="field in MARKS"
			:key="field.name"
			:model-value="doc[field.name] ?? 0"
			type="number"
			min="0"
			step="any"
			:label="__(field.label)"
			:description="__(field.description)"
			@update:model-value="(value) => set(field.name, Number(value))"
		/>
	</template>
</template>

<script setup lang="ts">
// Fork: the group work fields of the assignment form. Max marks is then the sum of both
// (lms/lms/group_work).
import { FormControl } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'

interface GroupFields {
	group_work?: number
	max_group_marks?: number
	max_individual_marks?: number
	max_marks?: number
}
const props = defineProps<{ doc: GroupFields }>()

const MARKS = [
	{
		name: 'max_group_marks',
		label: 'Max Group Marks',
		description: 'Given once per group, the same to every member.',
	},
	{
		name: 'max_individual_marks',
		label: 'Max Individual Marks',
		description: 'Given to each member for their own part. 0 for none.',
	},
] as const

const set = (field: keyof GroupFields, value: number) => {
	const { doc } = props
	doc[field] = value
	if (doc.group_work)
		doc.max_marks = (doc.max_group_marks ?? 0) + (doc.max_individual_marks ?? 0)
}
</script>
