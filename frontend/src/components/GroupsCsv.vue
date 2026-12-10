<template>
	<div
		class="space-y-2 rounded-6 border border-outline-gray-2 p-3"
		data-testid="groups-csv"
	>
		<div class="text-sm text-ink-gray-8">{{ __('Groups') }}</div>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Download the list of learners, fill in each one\'s group name and mark one captain per group with "yes", then upload it. Only the captain submits the group\'s work.',
				)
			}}
		</p>
		<div class="flex flex-wrap items-center gap-2">
			<Button
				size="sm"
				variant="outline"
				icon-left="lucide-download"
				@click="download"
			>
				{{ __('Download CSV') }}
			</Button>
			<Button
				size="sm"
				variant="outline"
				icon-left="lucide-upload"
				:loading="uploading"
				@click="input?.click()"
			>
				{{ __('Upload CSV') }}
			</Button>
			<input
				ref="input"
				type="file"
				accept=".csv,text/csv"
				class="hidden"
				@change="upload"
			/>
		</div>
		<p
			v-if="ungrouped.length"
			class="text-p-sm text-ink-amber-3"
			data-testid="ungrouped"
		>
			{{
				__(
					"{0} learners have no group, so this can't be saved yet: {1}",
				).format(ungrouped.length, ungrouped.join(', '))
			}}
		</p>
		<ErrorMessage v-if="error" :message="error" class="whitespace-pre-line" />
	</div>
</template>

<script setup lang="ts">
// A group-work assignment's groups in a batch (lms/lms/group_work.py), made with a CSV
// of roll_number, name, group and captain. Every learner needs a group before the
// assignment's settings save.
import { Button, call, ErrorMessage, toast } from 'frappe-ui'
import { ref } from 'vue'
import { batchAssessmentSettings } from '@/composables/useBatchAssessmentSettings'

const props = defineProps<{
	batch: string
	assignment: string
	ungrouped: string[]
}>()

const input = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const error = ref('')

async function download() {
	const { filename, content } = await call<{
		filename: string
		content: string
	}>('lms.lms.group_work.download_groups_csv', {
		batch: props.batch,
		assignment: props.assignment,
	})
	const link = document.createElement('a')
	link.href = URL.createObjectURL(new Blob([content], { type: 'text/csv' }))
	link.download = filename
	link.click()
	URL.revokeObjectURL(link.href)
}

async function upload(event: Event) {
	const file = (event.target as HTMLInputElement).files?.[0]
	if (!file) return
	uploading.value = true
	error.value = ''
	try {
		const result = await call<{ groups: number }>(
			'lms.lms.group_work.upload_groups_csv',
			{
				batch: props.batch,
				assignment: props.assignment,
				content: await file.text(),
			},
		)
		toast.success(__('{0} groups saved').format(result.groups))
		await batchAssessmentSettings(props.batch).reload()
	} catch (e: any) {
		error.value = (e?.messages || [e?.message]).join('\n')
	} finally {
		uploading.value = false
		if (input.value) input.value.value = ''
	}
}
</script>
