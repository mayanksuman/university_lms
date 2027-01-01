<template>
	<Dialog v-model:open="open" :title="__('External marks')" size="xl">
		<div class="space-y-4 text-base">
			<FormControl
				v-model="selected"
				type="select"
				:label="__('External assessment')"
				:options="
					data.grading.external.map((each) => ({
						label: `${each.title} (${each.max_marks})`,
						value: each.name,
					}))
				"
				variant="outline"
			/>
			<ol class="list-decimal space-y-2 ps-5 text-p-sm text-ink-gray-7">
				<li>
					{{
						__(
							'Download the template: one row per learner, by roll number, with any marks already uploaded filled in.'
						)
					}}
					<Button
						class="ms-2"
						size="sm"
						:label="__('Download template')"
						@click="downloadTemplate"
					/>
				</li>
				<li>
					{{
						__(
							'Fill in the marks. A blank cell clears the mark: once anyone has one, a learner without it counts as 0.'
						)
					}}
				</li>
				<li>
					{{ __('Upload the file.') }}
					<label class="ms-2 inline-flex">
						<span class="sr-only">{{ __('Upload CSV') }}</span>
						<input
							type="file"
							accept=".csv,text/csv"
							:disabled="uploading"
							class="text-p-sm"
							@change="upload"
						/>
					</label>
				</li>
			</ol>
			<div
				v-if="errors.length"
				class="rounded-6 bg-surface-red-2 p-3 text-p-sm text-ink-red-7"
				role="alert"
			>
				<div class="font-medium">
					{{ __('Nothing was saved. Fix these and upload again:') }}
				</div>
				<ul class="mt-1 list-disc ps-5">
					<li v-for="(e, i) in errors" :key="i">{{ e }}</li>
				</ul>
			</div>
		</div>
	</Dialog>
</template>

<script setup lang="ts">
import { Button, Dialog, FormControl, toast } from 'frappe-ui'
import { computed, ref } from 'vue'
import { useFrappePostCall } from '@/data'
import type { Gradebook } from '@/pages/Batches/components/gradebook/types'
import { downloadCsv } from '@/utils/dashboard/export'
import { externalTemplate, readExternalUpload } from '@/utils/externalMarks'

const open = defineModel<boolean>({ required: true })
const props = defineProps<{ batch: string; data: Gradebook }>()
const emit = defineEmits<{ saved: [] }>()

const selected = ref(props.data.grading.external[0].name)
const exam = computed(
	() =>
		props.data.grading.external.find((each) => each.name === selected.value)!
)
const errors = ref<string[]>([])

function downloadTemplate(): void {
	const name = `${props.data.title}-${exam.value.title}`
	downloadCsv(
		`${name.replace(/[^A-Za-z0-9_.-]+/g, '-')}.csv`,
		externalTemplate(
			props.data.students,
			exam.value,
			props.data.marks[exam.value.name]
		)
	)
}

const { call: send, loading: uploading } = useFrappePostCall(
	'lms.lms.gradebook.upload_external_marks'
)
async function upload(event: Event): Promise<void> {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	if (!file) return
	const { marks, errors: found } = readExternalUpload(
		await file.text(),
		props.data.students,
		exam.value
	)
	errors.value = found
	if (found.length) return
	try {
		await send({ batch: props.batch, exam: exam.value.name, marks })
		toast.success(__('Marks saved'))
		emit('saved')
	} catch (e) {
		const { messages } = e as { messages?: string[] }
		errors.value = [messages?.[0] || __('The upload failed')]
	}
}
</script>
