<template>
	<div
		v-if="file"
		data-testid="attachment-block"
		class="flex w-full max-w-lg items-center gap-x-3 rounded-7 border border-outline-gray-1 bg-surface-gray-1 py-2 pe-2 ps-3"
	>
		<span
			class="lucide-paperclip size-4 shrink-0 text-ink-gray-6"
			aria-hidden="true"
		/>
		<div class="min-w-0 flex-1">
			<div class="truncate text-base text-ink-gray-9" :title="name">
				{{ name }}
			</div>
			<div v-if="size" class="text-p-sm text-ink-gray-6">{{ size }}</div>
		</div>
		<!-- The download attribute saves the file instead of opening it on the site. -->
		<a
			:href="safeUrl(file)"
			:download="name"
			class="inline-flex shrink-0 items-center gap-1.5 rounded px-2 py-1 text-base text-ink-gray-8 hover:bg-surface-gray-3"
		>
			<span class="lucide-download size-4" aria-hidden="true" />
			{{ __('Download') }}
		</a>
	</div>
	<ChunkedFileUploader
		v-else-if="!readOnly"
		v-bind="attachArgs"
		@success="onSuccess"
		v-slot="{ openFileSelector, uploading, progress, error }"
	>
		<div>
			<Button :loading="uploading" @click="openFileSelector">
				{{
					uploading ? __('Uploading {0}%').format(progress) : __('Upload File')
				}}
			</Button>
			<ErrorMessage :message="error ?? undefined" class="mt-1" />
		</div>
	</ChunkedFileUploader>
</template>
<script setup lang="ts">
import { Button, ErrorMessage } from 'frappe-ui'
import { computed } from 'vue'
import { safeUrl } from '@/utils/safeUrl'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import { attachmentName } from '@/utils/attachmentFile'
import { formatBytes } from '@/utils/packageLinks'

const props = defineProps<{
	file?: string
	fileName?: string
	fileSize?: number
	readOnly: boolean
	uploadContext?: Record<string, unknown>
	onUploaded?: (file: {
		file_url: string
		file_name?: string
		file_size?: number
	}) => void
}>()

const name = computed(() => attachmentName(props.file, props.fileName))
const size = computed(() => (props.fileSize ? formatBytes(props.fileSize) : ''))

// As UploadPlugin: attach to the lesson only once it exists, and always private,
// so students reach the file only through the lesson's access check.
const attachArgs = computed(() => {
	const docname = props.uploadContext?.docname as string | undefined
	if (!docname) return {}
	return {
		doctype: 'Course Lesson',
		docname,
		fieldname: (props.uploadContext?.fieldname as string) || 'content',
	}
})

const onSuccess = (file: {
	file_url: string
	file_name?: string
	file_size?: number
}) => props.onUploaded?.(file)
</script>
