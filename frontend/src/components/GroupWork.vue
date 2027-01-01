<template>
	<p
		v-if="answer.data.value && !group"
		class="text-p-sm text-ink-gray-7"
		data-testid="no-group"
	>
		{{ __("You haven't been put in a group yet. Ask your instructor.") }}
	</p>
	<div v-else-if="group" class="space-y-3" data-testid="group-work">
		<p class="text-p-sm text-ink-gray-7">
			{{ __('Group {0}').format(group.group) }} ·
			{{
				group.is_captain
					? __('You are its captain: you submit its work.')
					: __('Captain: {0}. Only they can submit the work.').format(
							group.captain_name
					  )
			}}
		</p>
		<div class="space-y-1.5">
			<div class="text-sm text-ink-gray-6">{{ __('Contributions') }}</div>
			<p v-if="isKit && group.is_captain" class="text-p-sm text-ink-gray-6">
				{{
					__(
						'Write them in contribution.csv in the kit folder; submit.py sends it with your work.'
					)
				}}
			</p>
			<div
				v-for="member in group.members"
				:key="member.key"
				class="space-y-1 text-p-sm"
			>
				<div class="text-ink-gray-8">
					{{ member.member_name }}
					<span class="text-ink-gray-6">
						{{
							[member.roll_number, member.captain && __('Captain')]
								.filter(Boolean)
								.join(' · ')
						}}
					</span>
				</div>
				<FormControl
					v-if="editable"
					v-model="contributions[member.key]"
					type="textarea"
					:rows="2"
					:placeholder="__('What did they do?')"
					:aria-label="__('Contribution of {0}').format(member.member_name)"
				/>
				<p v-else class="whitespace-pre-wrap text-ink-gray-7">
					{{ member.contribution || '—' }}
				</p>
			</div>
		</div>
		<p v-if="group.submitted_by" class="text-p-sm text-ink-gray-6">
			{{
				__('Last handed in by {0}, {1}').format(
					group.submitted_by,
					dayjs(group.submitted_on).format('D MMM, HH:mm')
				)
			}}
		</p>
		<div
			v-if="group.result"
			data-testid="group-result"
			class="space-y-2 rounded-6 border border-outline-gray-2 bg-surface-gray-1 p-3"
		>
			<p class="text-sm text-ink-gray-8">
				{{
					__('Group marks: {0} of {1}').format(
						group.result.group_marks,
						group.result.max_group_marks
					)
				}}
				<template v-if="group.result.max_individual_marks">
					·
					{{
						__('Your own: {0} of {1}').format(
							group.result.individual_marks,
							group.result.max_individual_marks
						)
					}}
				</template>
			</p>
			<template v-if="group.result.group_comments">
				<div class="text-sm text-ink-gray-6">
					{{ __('Feedback to the group') }}
				</div>
				<div
					v-safe-html:rich="group.result.group_comments"
					class="text-p-base text-ink-gray-9"
				/>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
// Fork: a learner's group on group work (lms/lms/group_work/work.py): who is in it, what each
// did, and the group's result. The work itself is in Assignment.vue, as anybody's.
import { FormControl } from 'frappe-ui'
import { computed, watch } from 'vue'
import { useFrappeGetCall } from '@/data'
import dayjs from '@/utils/dayjs'

interface Group {
	group: string
	is_captain: boolean
	captain_name: string | null
	members: {
		key: string
		member_name: string
		roll_number: string
		captain: boolean
		contribution: string
	}[]
	submitted_by: string | null
	submitted_on: string | null
	result: {
		group_marks: number
		max_group_marks: number
		individual_marks: number
		max_individual_marks: number
		group_comments: string | null
	} | null
}

const props = defineProps<{
	assignment: string
	isKit: boolean
	/** The captain may change the work now. */
	editable: boolean
}>()
/** By member key; sent with the work. */
const contributions = defineModel<Record<string, string>>('contributions', {
	required: true,
})
const captain = defineModel<boolean>('captain')

const answer = useFrappeGetCall<{ message: Group | null }>(
	'lms.lms.group_work.work.get_my_group',
	() => ({ assignment: props.assignment })
)
const group = computed(() => answer.data.value?.message)
watch(
	group,
	(now, before) => {
		captain.value = Boolean(now?.is_captain)
		for (const { key, contribution } of now?.members ?? []) {
			const last = before?.members.find((member) => member.key === key)
			// Read again meanwhile: what the captain is writing stays.
			if (last?.contribution !== contribution)
				contributions.value[key] = contribution
		}
	},
	{ immediate: true }
)
// After a save, before the page opens the submission and reads the group again.
defineExpose({ reload: () => answer.mutate() })
</script>
