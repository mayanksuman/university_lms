<template>
	<Dialog v-model:open="open" :title="__('External marks')" size="xl">
		<div class="space-y-4 text-base">
			<p
				v-if="components.data && !components.data.length"
				class="text-p-sm text-ink-gray-6"
			>
				{{
					__(
						'Declare external assessments in the batch Settings, under Grades, first.'
					)
				}}
			</p>
			<template v-else-if="components.data">
				<FormControl
					v-model="selected"
					type="select"
					:label="__('External assessment')"
					:options="components.data.map((c: ExternalComponent) => ({ label: `${c.title} (${c.max_marks})`, value: c.name }))"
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
							:disabled="!component"
							@click="downloadTemplate"
						/>
					</li>
					<li>
						{{
							__(
								'Fill in the marks. Leave a cell blank if it is not graded yet; give 0 to an absent learner.'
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
								:disabled="!component || uploading"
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
			</template>
		</div>
	</Dialog>
</template>

<script setup lang="ts">
import {
	Button,
	call,
	createResource,
	Dialog,
	FormControl,
	toast,
} from 'frappe-ui'
import { computed, ref } from 'vue'
import {
	externalTemplate,
	readExternalUpload,
	type ExternalComponent,
} from '@/utils/externalMarks'
import type { Mark } from '@/utils/gradebook'
import type { ExportStudent } from '@/utils/gradebookExport'

const open = defineModel<boolean>({ required: true })
const props = defineProps<{
	batch: string
	batchTitle: string
	students: ExportStudent[]
	/** component name -> learner -> mark, as the gradebook loaded them */
	marks: Record<string, Record<string, Mark>>
}>()
const emit = defineEmits<{ uploaded: [] }>()

const selected = ref('')
const uploading = ref(false)
const errors = ref<string[]>([])
const components = createResource({
	url: 'lms.lms.gradebook.get_external_assessments',
	makeParams: () => ({ batch: props.batch }),
	auto: true,
	onSuccess: (data: ExternalComponent[]) =>
		(selected.value = data[0]?.name || ''),
})
const component = computed(() =>
	(components.data as ExternalComponent[] | null)?.find(
		(c) => c.name === selected.value
	)
)

function downloadTemplate() {
	if (!component.value) return
	const blob = new Blob(
		[
			externalTemplate(
				props.students,
				component.value,
				props.marks[component.value.name]
			),
		],
		{
			type: 'text/csv;charset=utf-8',
		}
	)
	const url = URL.createObjectURL(blob)
	const a = document.createElement('a')
	a.href = url
	a.download = `${props.batchTitle}-${component.value.title}.csv`.replace(
		/[^A-Za-z0-9_.-]+/g,
		'-'
	)
	document.body.appendChild(a)
	a.click()
	a.remove()
	URL.revokeObjectURL(url)
}

async function upload(event: Event) {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	if (!file || !component.value) return
	const { marks, errors: found } = readExternalUpload(
		await file.text(),
		props.students,
		component.value
	)
	errors.value = found
	if (found.length) return
	uploading.value = true
	try {
		const result = await call('lms.lms.gradebook.upload_external_marks', {
			batch: props.batch,
			component: component.value.name,
			marks: JSON.stringify(marks),
		})
		toast.success(
			__('Saved {0} marks, cleared {1}').format(result.saved, result.cleared)
		)
		emit('uploaded')
	} catch (e: any) {
		errors.value = [e?.messages?.[0] || e?.message || __('The upload failed')]
	} finally {
		uploading.value = false
	}
}
</script>
