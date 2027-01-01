<template>
	<span
		v-if="setting"
		class="hidden shrink-0 text-p-sm text-ink-gray-5 sm:inline"
	>
		{{ summary }}
	</span>
	<Button
		v-if="setting?.can_edit"
		variant="ghost"
		size="sm"
		:label="__('Evaluators and dates of {0}').format(title)"
		@click.prevent="edit"
	>
		<template #icon>
			<span class="lucide-calendar-clock size-4" />
		</template>
	</Button>
	<Dialog v-if="setting" v-model:open="open" :title="title" size="md">
		<div class="space-y-4" @click.stop>
			<GroupsCsv
				v-if="setting.can_edit_all && setting.ungrouped"
				:batch="batchName"
				:assignment="row.assessment_name"
				:title="title"
				:ungrouped="setting.ungrouped"
				@saved="settings.mutate()"
			/>
			<template v-if="setting.can_edit_all">
				<MultiSelect
					v-if="setting.needs_evaluator"
					v-model="form.evaluators"
					:options="evaluatorOptions"
					:label="__('Evaluators')"
					variant="outline"
				/>
				<FormControl
					type="datetime-local"
					:model-value="toDatetimeLocal(form.schedule_start)"
					:label="__('Submissions open')"
					@update:model-value="
						(value: string) => (form.schedule_start = fromDatetimeLocal(value))
					"
				/>
			</template>
			<FormControl
				type="datetime-local"
				:model-value="toDatetimeLocal(form.schedule_end)"
				:label="__('Submissions close')"
				:description="
					setting.can_edit_all
						? __(
								'For this batch only. Leave both empty to follow the assessment’s own schedule.'
						  )
						: __('Learners can submit until then.')
				"
				@update:model-value="
					(value: string) => (form.schedule_end = fromDatetimeLocal(value))
				"
			/>
		</div>
		<template #actions>
			<Button
				variant="solid"
				:label="__('Save')"
				:loading="saving"
				:disabled="setting.can_edit_all && Boolean(setting.ungrouped?.length)"
				@click="save"
			/>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
// Fork: who marks an assessment in this batch and when its learners may submit
// (lms/lms/batch_assessment.py). Every row reads the same cached answer.
import { computed, reactive, ref } from 'vue'
import { Button, Dialog, FormControl, MultiSelect, toast } from 'frappe-ui'
import GroupsCsv from '@/components/GroupsCsv.vue'
import { useFrappeGetCall, useFrappePostCall } from '@/data'
import dayjs from '@/utils/dayjs'
import { fromDatetimeLocal, toDatetimeLocal } from '@/utils/schedule'

interface Setting {
	assessment_type: string
	assessment_name: string
	needs_evaluator: boolean
	evaluators: string[]
	evaluator_names: string[]
	/** The batch's own times. */
	schedule_start: string | null
	schedule_end: string | null
	/** The times in force: the batch's, or the assessment's own. */
	opens: string | null
	closes: string | null
	can_edit: boolean
	can_edit_all: boolean
	/** On group work: who has no group yet. */
	ungrouped?: string[]
}

const props = defineProps<{
	batchName: string
	row: { assessment_type: string; assessment_name: string; title?: string }
}>()

const settings = useFrappeGetCall<{
	message: {
		assessments: Setting[]
		graders: { value: string; label: string }[]
	}
}>('lms.lms.batch_assessment.get_batch_assessment_settings', () => ({
	batch: props.batchName,
}))
const setting = computed(() =>
	settings.data.value?.message?.assessments?.find(
		(each) =>
			each.assessment_type === props.row.assessment_type &&
			each.assessment_name === props.row.assessment_name
	)
)

const title = computed(() => props.row.title || props.row.assessment_name)
const day = (value: string) => dayjs(value).format('D MMM, HH:mm')
const summary = computed(() => {
	const { evaluator_names, opens, closes, ungrouped } = setting.value!
	return [
		ungrouped?.length && __('{0} without a group').format(ungrouped.length),
		evaluator_names.join(', '),
		opens &&
			dayjs(opens).isAfter(dayjs()) &&
			__('Opens {0}').format(day(opens)),
		closes && __('Closes {0}').format(day(closes)),
	]
		.filter(Boolean)
		.join(' · ')
})

// Someone already named stays listed, even after losing the role.
const evaluatorOptions = computed(() => {
	const graders = settings.data.value?.message?.graders ?? []
	const { evaluators, evaluator_names } = setting.value!
	return [
		...graders,
		...evaluators
			.map((value, index) => ({ value, label: evaluator_names[index] }))
			.filter(({ value }) => !graders.some((each) => each.value === value)),
	]
})

const open = ref<boolean>(false)
const form = reactive({
	evaluators: [] as string[],
	schedule_start: null as string | null,
	schedule_end: null as string | null,
})
function edit(): void {
	const { evaluators, schedule_start, schedule_end, closes, can_edit_all } =
		setting.value!
	form.evaluators = [...evaluators]
	form.schedule_start = schedule_start
	form.schedule_end = can_edit_all ? schedule_end : closes
	open.value = true
}

const { call: send, loading: saving } = useFrappePostCall(
	'lms.lms.batch_assessment.save_batch_assessment_setting'
)
function save(): void {
	send({
		batch: props.batchName,
		assessment_type: props.row.assessment_type,
		assessment_name: props.row.assessment_name,
		...form,
	})
		.then(() => {
			open.value = false
			return settings.mutate()
		})
		.catch((error: { messages?: string[] }) => {
			toast.error(error.messages?.[0] || __('Could not save the settings'))
		})
}
</script>
