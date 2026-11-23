<template>
	<div
		class="flex min-w-0 items-center gap-2 text-sm text-ink-gray-6"
		data-testid="csv-enroll"
	>
		<span class="min-w-0 truncate">
			{{ __('Many learners? Fill in the CSV template and upload it.') }}
		</span>
		<Button
			variant="ghost"
			:label="__('Template')"
			icon-left="lucide-download"
			data-testid="csv-template"
			@click="downloadTemplate"
		/>
		<Button
			variant="outline"
			:label="__('Upload CSV')"
			icon-left="lucide-upload"
			data-testid="csv-upload"
			@click="fileInput?.click()"
		/>
		<input
			ref="fileInput"
			type="file"
			accept=".csv,text/csv"
			class="hidden"
			:aria-label="__('Upload CSV')"
			@change="upload"
		/>
	</div>
</template>

<script setup lang="ts">
// The Enroll Students footer's CSV route for a batch: download the template, and
// upload the filled-in file to fill the list. Enroll then makes each new email a
// member before enrolling everyone (useNewMembers, lms/lms/batch_csv_enrollment.py).
import { Button, toast } from 'frappe-ui'
import { ref } from 'vue'
import {
	csvTemplate,
	readCsvLearners,
	type CsvLearner,
} from '@/utils/csvEnrollment'

const props = defineProps<{
	/** Adds the rows to the dialog's list; how many didn't fit. */
	add: (learners: CsvLearner[]) => number
}>()

const fileInput = ref<HTMLInputElement | null>(null)

function downloadTemplate() {
	const url = URL.createObjectURL(
		new Blob([csvTemplate()], { type: 'text/csv;charset=utf-8' }),
	)
	const a = document.createElement('a')
	a.href = url
	a.download = 'enroll-learners.csv'
	a.click()
	URL.revokeObjectURL(url)
}

async function upload(event: Event) {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	if (!file) return
	const { learners, error } = readCsvLearners(await file.text())
	if (error) return void toast.error(error)
	const left = props.add(learners)
	if (left)
		toast.warning(
			__(
				'{0} learners did not fit: enroll these first, then upload again.',
			).format(left),
		)
}
</script>
