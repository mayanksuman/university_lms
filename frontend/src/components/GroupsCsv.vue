<template>
	<div
		class="space-y-2 rounded-6 border border-outline-gray-2 p-3"
		data-testid="groups-csv"
	>
		<div class="text-sm text-ink-gray-8">{{ __('Groups') }}</div>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Download the learners, write each one\'s group and "yes" for one captain per group, then upload the file. Only the captain submits.'
				)
			}}
		</p>
		<div class="flex flex-wrap items-center gap-3">
			<Button size="sm" :label="__('Download CSV')" @click="download" />
			<input
				type="file"
				accept=".csv,text/csv"
				class="text-p-sm"
				:aria-label="__('Upload CSV')"
				:disabled="saving"
				@change="upload"
			/>
		</div>
		<p
			v-if="ungrouped.length"
			class="text-p-sm text-ink-amber-6"
			data-testid="ungrouped"
		>
			{{
				__(
					"{0} learners have no group, so this can't be saved yet: {1}"
				).format(ungrouped.length, ungrouped.join(', '))
			}}
		</p>
		<ErrorMessage :message="error" />
	</div>
</template>

<script setup lang="ts">
// Fork: the groups of a group-work assignment in a batch (lms/lms/group_work/roster.py).
import { Button, ErrorMessage, toast } from 'frappe-ui'
import { ref } from 'vue'
import { useFrappe } from '@/data'
import type { FrappeError } from '@/data'
import { downloadCsv } from '@/utils/dashboard/export'
import { readCsv } from '@/utils/externalMarks'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps<{
	batch: string
	assignment: string
	title: string
	ungrouped: string[]
}>()
const emit = defineEmits<{ saved: [] }>()

const API = 'lms.lms.group_work.roster'
const { call } = useFrappe()
const saving = ref(false)
const error = ref('')
const fail = (err: unknown) => {
	error.value = resourceErrorMessage(err as FrappeError, __('Error'))
}

async function download(): Promise<void> {
	error.value = ''
	try {
		const { message } = await call.get<{ message: string[][] }>(
			`${API}.get_groups`,
			{ batch: props.batch, assignment: props.assignment }
		)
		downloadCsv(`${props.title} groups.csv`, message)
	} catch (err) {
		fail(err)
	}
}

async function upload(event: Event): Promise<void> {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	if (!file) return
	saving.value = true
	error.value = ''
	try {
		const { message } = await call.post<{ message: number }>(
			`${API}.save_groups`,
			{
				batch: props.batch,
				assignment: props.assignment,
				rows: readCsv(await file.text()),
			}
		)
		toast.success(__('{0} groups saved').format(message))
		emit('saved')
	} catch (err) {
		fail(err)
	} finally {
		saving.value = false
	}
}
</script>
