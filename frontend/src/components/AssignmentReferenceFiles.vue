<template>
	<section
		v-if="editable || files.length"
		class="space-y-1.5"
		data-testid="assignment-reference-files"
		:aria-labelledby="headingId"
	>
		<div :id="headingId" class="text-sm text-ink-gray-7">
			{{ __('Reference files') }}
		</div>
		<p v-if="editable" class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Files students download to do the assignment, such as a worksheet or data.'
				)
			}}
		</p>
		<ul v-if="files.length" class="space-y-1">
			<li
				v-for="file in files"
				:key="file.file_url"
				class="flex h-8 items-center gap-x-2 rounded border border-outline-gray-2 px-2.5"
			>
				<span
					class="lucide-file size-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				<a
					:href="safeUrl(file.file_url)"
					:download="file.file_name || true"
					target="_blank"
					class="min-w-0 flex-1 truncate text-sm text-ink-gray-8 hover:underline"
				>
					{{ file.file_name || file.file_url.split('/').pop() }}
				</a>
				<Button
					v-if="editable"
					variant="ghost"
					size="sm"
					:aria-label="__('Remove {0}').format(file.file_name)"
					@click="remove(file.file_url)"
				>
					<template #icon><span class="lucide-x size-4" /></template>
				</Button>
			</li>
		</ul>
		<ChunkedFileUploader v-if="editable" @success="add">
			<template #default="{ uploading, progress, openFileSelector }">
				<Button size="sm" :loading="uploading" @click="openFileSelector">
					{{
						uploading ? __('Uploading {0}%').format(progress) : __('Add a file')
					}}
				</Button>
			</template>
		</ChunkedFileUploader>
	</section>
</template>
<script lang="ts">
export interface ReferenceFile {
	file_url: string
	file_name: string
}
</script>
<script setup lang="ts">
// Fork: an assignment's reference files: the form edits the list, learners download it.
// Saving the assignment attaches them to it, so its readers can open them
// (lms/lms/assignment_files.py).
import { computed, useId } from 'vue'
import { Button } from 'frappe-ui'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import { safeUrl } from '@/utils/safeUrl'

const props = defineProps<{
	// The form's stored JSON, or the learner's list.
	modelValue?: string | ReferenceFile[] | null
	editable?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const headingId = useId()

const files = computed<ReferenceFile[]>(() => {
	let rows: unknown = props.modelValue
	if (typeof rows === 'string') {
		try {
			rows = JSON.parse(rows || '[]')
		} catch {
			rows = []
		}
	}
	return Array.isArray(rows)
		? rows.filter(
				(row): row is ReferenceFile => typeof row?.file_url === 'string'
		  )
		: []
})

const update = (rows: ReferenceFile[]) =>
	emit('update:modelValue', JSON.stringify(rows))

const add = (file: ReferenceFile) => {
	if (files.value.some((row) => row.file_url === file.file_url)) return
	update([
		...files.value,
		{ file_url: file.file_url, file_name: file.file_name },
	])
}

const remove = (url: string) =>
	update(files.value.filter((row) => row.file_url !== url))
</script>
