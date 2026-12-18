<template>
	<span v-if="column === 'setting_title'" :title="title">
		{{ title }}
		<span class="text-ink-gray-6">· {{ typeLabel }}</span>
		<span v-if="setting?.ungrouped?.length" class="text-ink-amber-3">
			· {{ __('{0} without a group').format(setting.ungrouped.length) }}
		</span>
	</span>
	<template v-else-if="setting">
		<span
			v-if="column === 'setting_evaluator'"
			:class="muted(!setting.needs_evaluator)"
		>
			{{
				setting.needs_evaluator
					? setting.evaluator_name || '—'
					: __('Automatic')
			}}
		</span>
		<span
			v-else-if="column === 'setting_opens' || column === 'setting_closes'"
			:class="muted(!batchTime && !!ownTime)"
			:title="tooltip"
		>
			{{ short(batchTime || ownTime) }}
		</span>
		<template v-else-if="column === 'setting_edit' && setting.can_edit">
			<Button
				variant="ghost"
				icon="lucide-pencil"
				:aria-label="dialogTitle + ': ' + title"
				data-testid="batch-assessment-edit"
				@click.stop.prevent="edit"
			/>
			<Dialog v-model:open="open" :title="dialogTitle" size="md">
				<div class="space-y-4 text-base" @click.stop>
					<p class="text-sm-semibold text-ink-gray-8">{{ title }}</p>
					<GroupsCsv
						v-if="setting.group_work && setting.can_choose_evaluator"
						:batch="batch"
						:assignment="row.assessment_name"
						:ungrouped="setting.ungrouped ?? []"
					/>
					<!-- A TA only moves an open assessment's close (lms/lms/batch_assessment.py). -->
					<template v-if="setting.can_choose_evaluator">
						<!-- Evaluators are a label: who shares the marking, and how, is theirs. -->
						<MultiLink
							v-if="setting.needs_evaluator"
							v-model="form.evaluators"
							doctype="User"
							:search-params="{
								query: 'lms.lms.batch_assessment.search_graders',
							}"
							:filters="{ batch }"
							:transform="graderOptions"
							:extra-options="chosenOptions"
							:label="__('Evaluators')"
							placeholder=" "
							variant="outline"
						/>
						<div v-else class="space-y-1">
							<div class="text-xs text-ink-gray-6">
								{{ __('Evaluators') }}
							</div>
							<p class="text-sm text-ink-gray-8">
								{{
									setting.needs_evaluator
										? setting.evaluator_name || '—'
										: __('Automatic: no one needs to mark it.')
								}}
							</p>
						</div>
						<FormControl
							type="datetime"
							v-model="form.schedule_start"
							format="YYYY-MM-DD HH:mm"
							:label="__('Submissions Open')"
							variant="outline"
						/>
					</template>
					<FormControl
						type="datetime"
						:model-value="form.schedule_end"
						@update:model-value="
							(v: string) =>
								(form.schedule_end = endOfDayIfNew(form.schedule_end, v))
						"
						format="YYYY-MM-DD HH:mm"
						:label="__('Submissions Close')"
						variant="outline"
					/>
					<p class="text-p-sm text-ink-gray-6">
						{{
							!setting.can_choose_evaluator
								? __('Learners can submit until then.')
								: setting.has_own_window
									? __(
											"These times override the assessment's own schedule for this batch. Leave them empty to use the assessment's.",
										)
									: __('Leave them empty to keep it open.')
						}}
					</p>
				</div>
				<template #actions>
					<div class="flex justify-end gap-2">
						<Button :label="__('Cancel')" @click="open = false" />
						<Button
							variant="solid"
							:label="__('Save')"
							:loading="saving"
							:disabled="!!setting.ungrouped?.length"
							@click="save"
						/>
					</div>
				</template>
			</Dialog>
		</template>
	</template>
</template>

<script setup lang="ts">
// One cell of the Evaluator, Opens and Closes columns, or the edit button and
// its dialog, for a row of the batch settings' Assessments list
// (useBatchAssessmentSettings), and the title with its type. Opens and Closes show
// the batch's times, or muted, the assessment's own ones that apply when the batch
// sets none.
import { endOfDayIfNew } from '@/utils/scheduleEnd'
import { Button, call, Dialog, FormControl, toast } from 'frappe-ui'
import { computed, reactive, ref } from 'vue'
import MultiLink from '@/components/Controls/MultiLink.vue'
import GroupsCsv from '@/components/GroupsCsv.vue'
import dayjs from '@/utils/dayjs'
import {
	batchAssessmentSettings,
	settingFor,
} from '@/composables/useBatchAssessmentSettings'

const props = defineProps<{
	batch: string
	column: string
	row: { assessment_type: string; assessment_name: string; title?: string }
}>()

const setting = computed(() => settingFor(props.batch, props.row))
const dialogTitle = computed(() =>
	setting.value?.can_choose_evaluator
		? __('Evaluator and schedule')
		: __('Closing date'),
)
const title = computed(() => props.row.title || props.row.assessment_name)
const typeLabel = computed(
	() =>
		({
			'LMS Assignment': __('Assignment'),
			'LMS Quiz': __('Quiz'),
			'LMS Programming Exercise': __('Programming Exercise'),
		})[props.row.assessment_type] || props.row.assessment_type,
)
const batchTime = computed(() =>
	props.column === 'setting_opens'
		? setting.value?.schedule_start
		: setting.value?.schedule_end,
)
const ownTime = computed(() =>
	props.column === 'setting_opens'
		? setting.value?.own_start
		: setting.value?.own_end,
)
// The date fits the narrow column; the time is in the tooltip and the dialog.
const short = (value?: string | null) =>
	value ? dayjs(value).format('D MMM') : '—'
const tooltip = computed(() => {
	const value = batchTime.value || ownTime.value
	if (!value) return ''
	const full = dayjs(value).format('D MMM YYYY, h:mm A')
	return batchTime.value
		? full
		: __("{0} (the assessment's own schedule)").format(full)
})
const muted = (on: boolean) => (on ? 'text-ink-gray-6' : '')

// Search rows (value: the user, description: their full name) and the chosen
// evaluators as picker options, so a chip shows a name rather than an ID.
const graderOptions = (rows: Record<string, unknown>[]) =>
	rows.map((row) => ({
		value: String(row.value),
		label: String(row.description || row.value),
	}))
const chosenOptions = computed(() =>
	(setting.value?.evaluators ?? []).map((user, i) => ({
		value: user,
		label: setting.value?.evaluator_names?.[i] || user,
	})),
)

const open = ref(false)
const saving = ref(false)
const form = reactive({
	evaluators: [] as string[],
	schedule_start: null as string | null,
	schedule_end: null as string | null,
})

function edit() {
	form.evaluators = [...(setting.value?.evaluators ?? [])]
	form.schedule_start = setting.value?.schedule_start ?? null
	form.schedule_end = setting.value?.schedule_end ?? null
	open.value = true
}

async function save() {
	saving.value = true
	try {
		const rows = await call(
			'lms.lms.batch_assessment.save_batch_assessment_setting',
			{
				batch: props.batch,
				assessment_type: props.row.assessment_type,
				assessment_name: props.row.assessment_name,
				...form,
			},
		)
		batchAssessmentSettings(props.batch).data = rows
		toast.success(__('Saved'))
		open.value = false
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message || __('Could not save'))
	} finally {
		saving.value = false
	}
}
</script>
