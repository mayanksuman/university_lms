<template>
	<!-- An Assignment Kit submission's files: the tree (a quarter) beside the open file;
	     Assignment.vue keeps the grading column on the right. A learner gets the
	     same view, read-only, until their batch ends; their one download is the
	     archive itself, from the submission column. The tree and the grading
	     column each fold away from the toolbar. -->
	<div
		data-testid="archive-review"
		class="grid min-h-[75vh] min-w-0 grid-cols-1 border-b border-outline-gray-1 md:border-b-0 md:border-e"
		:class="{
			'@2xl:grid-cols-[minmax(0,var(--tree-w))_minmax(0,1fr)]': treeOpen,
		}"
		:style="{ '--tree-w': `${treeWidth * 100}vw` }"
	>
		<nav
			v-show="treeOpen"
			class="min-w-0 overflow-auto border-b border-outline-gray-1 p-2 @2xl:border-b-0 @2xl:border-e"
			:aria-label="__('Submitted files')"
		>
			<div v-if="isUnpacking" class="p-2 text-p-sm text-ink-gray-6">
				{{ __('Unpacking…') }}
			</div>
			<div
				v-else-if="archive?.closed"
				data-testid="submission-closed"
				class="p-2 text-p-sm text-ink-gray-6"
			>
				{{
					__(
						'Your batch has ended, so your submitted files are no longer available.'
					)
				}}
			</div>
			<div v-else-if="!files.length" class="p-2 text-p-sm text-ink-gray-6">
				{{ __('No files.') }}
			</div>
			<ArchiveTree
				v-else
				folder=""
				:files="files"
				:selected="selected"
				@select="(path: string) => (selected = path)"
			/>
		</nav>

		<div class="relative min-w-0 space-y-3 p-3.5">
			<PaneResizer
				v-if="treeOpen"
				v-model="treeWidth"
				grows="right"
				:label="__('Resize files')"
			/>
			<div class="flex items-center gap-2">
				<button
					type="button"
					data-testid="toggle-tree"
					class="rounded p-1 text-ink-gray-7 hover:bg-surface-gray-2"
					:aria-label="treeOpen ? __('Hide files') : __('Show files')"
					:title="treeOpen ? __('Hide files') : __('Show files')"
					:aria-expanded="treeOpen"
					@click="treeOpen = !treeOpen"
				>
					<span
						:class="
							treeOpen ? 'lucide-panel-left-close' : 'lucide-panel-left-open'
						"
						class="block size-4"
						aria-hidden="true"
					/>
				</button>
				<span class="min-w-0 flex-1 truncate text-sm text-ink-gray-8">
					{{ selected }}
				</span>
				<a
					v-if="selected && canDownload"
					:href="safeUrl(url(selected))"
					:download="baseName(selected)"
					class="text-sm text-ink-gray-7 underline"
				>
					{{ __('Download') }}
				</a>
				<button
					type="button"
					data-testid="toggle-grading"
					class="rounded p-1 text-ink-gray-7 hover:bg-surface-gray-2"
					:aria-label="gradingOpen ? __('Hide grading') : __('Show grading')"
					:title="gradingOpen ? __('Hide grading') : __('Show grading')"
					:aria-expanded="gradingOpen"
					@click="emit('update:gradingOpen', !gradingOpen)"
				>
					<span
						:class="
							gradingOpen
								? 'lucide-panel-right-close'
								: 'lucide-panel-right-open'
						"
						class="block size-4"
						aria-hidden="true"
					/>
				</button>
			</div>
			<details class="rounded border border-outline-gray-2 px-3 py-2">
				<summary class="cursor-pointer text-sm text-ink-gray-7">
					{{ __('Brief') }}
				</summary>
				<div
					v-safe-html:rich="assignment.question"
					class="ProseMirror prose prose-sm mt-2 max-w-none !whitespace-normal"
				></div>
				<RubricPreview :assignment="assignment" />
			</details>

			<Alert
				v-if="unpackError"
				theme="red"
				:title="__('This archive could not be unpacked.')"
				:description="unpackError"
			/>

			<template v-if="selected">
				<AssignmentPdfReview
					v-if="view === 'pdf'"
					:key="selected"
					:file="url(selected)"
					:path="selected"
					:submission="submission"
					:can-grade="canGrade"
					:downloadable="canDownload"
				/>
				<img
					v-else-if="view === 'image'"
					class="mx-auto max-h-[70vh] max-w-full object-contain"
					:src="safeUrl(url(selected))"
					:alt="baseName(selected)"
				/>
				<video
					v-else-if="view === 'video'"
					:key="selected"
					class="max-h-[70vh] w-full rounded bg-surface-gray-9"
					controls
					controlslist="nodownload"
					:src="safeUrl(url(selected))"
				/>
				<AudioBlock
					v-else-if="view === 'audio'"
					:key="selected"
					:file="url(selected)"
				/>
				<TextFileView
					v-else-if="view === 'text' || view === 'notebook'"
					:url="url(selected)"
					:notebook="view === 'notebook'"
				/>
				<div v-else class="p-6 text-center text-p-base text-ink-gray-7">
					{{
						canDownload
							? __('This file cannot be shown here; download it to open it.')
							: __('This file cannot be shown here.')
					}}
				</div>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
// The review half of an Assignment Kit submission (Assignment.vue); its own component so
// the busy upstream file gains only one tag. The server unpacks the archive
// (lms/lms/archive_review.py); PDFs are annotated per file.
import { computed, ref, watch } from 'vue'
import { Alert } from 'frappe-ui'
import { useStorage } from '@vueuse/core'
import ArchiveTree from '@/components/ArchiveTree.vue'
import PaneResizer from '@/components/PaneResizer.vue'
import AssignmentPdfReview from '@/components/AssignmentPdfReview.vue'
import AudioBlock from '@/components/AudioBlock.vue'
import RubricPreview from '@/components/RubricPreview.vue'
import TextFileView from '@/components/CoursePackage/TextFileView.vue'
import { isAudioType } from '@/utils/audio'
import { extensionOf, fileView } from '@/utils/packageLinks'
import type { PackageFile } from '@/utils/packageLinks'
import { safeUrl } from '@/utils/safeUrl'
import { useFrappe } from '@/data'
import type { FrappeError } from '@/data'
import type { AnnotatedSubmission } from '@/utils/annotationSaver'

const props = defineProps<{
	submission: AnnotatedSubmission
	assignment: {
		question?: string
		use_rubric?: number | boolean
		max_marks?: number | null
		rubric?: unknown
	}
	canGrade: boolean
	// Assignment.vue's grading column, which the toolbar folds (v-model).
	gradingOpen: boolean
}>()
const emit = defineEmits<{ 'update:gradingOpen': [open: boolean] }>()
const treeOpen = ref(true)
// Kept across submissions, so a grader sets it once.
const treeWidth = useStorage('lms-archive-tree-width', 0.16)

interface Archive {
	files: PackageFile[]
	error: string
	can_download: boolean
	closed: boolean
}
// POST: the server may unpack the archive first.
const archive = ref<Archive | null>(null)
const unpackError = ref('')
const isUnpacking = ref(true)
useFrappe()
	.call.post<{ message: Archive }>('lms.lms.archive_review.get_archive_files', {
		submission: props.submission.name,
	})
	.then(({ message }) => {
		archive.value = message
		unpackError.value = message.error
	})
	.catch((error: FrappeError) => {
		unpackError.value = error.messages?.[0] || error.message
	})
	.finally(() => (isUnpacking.value = false))

const files = computed<PackageFile[]>(() => archive.value?.files || [])
const selected = ref('')
// Once the list arrives, open a PDF at the archive's root, outside any folder
// (a report, usually), else the first file.
watch(
	files,
	(list) => {
		if (selected.value || !list.length) return
		const pdf = list.find(
			(f) => !f.path.includes('/') && f.path.toLowerCase().endsWith('.pdf')
		)
		selected.value = (pdf ?? list[0]).path
	},
	{ immediate: true }
)

// Staff download each file; a learner only views (the server holds to the same).
const canDownload = computed<boolean>(() =>
	Boolean(archive.value?.can_download)
)

const view = computed(() => {
	const path = selected.value
	if (files.value.find((f) => f.path === path)?.openable === false)
		return 'other'
	if (isAudioType(extensionOf(path))) return 'audio'
	const size = files.value.find((f) => f.path === path)?.size || 0
	return fileView(path, size)
})

const url = (path: string) =>
	`/assignment-archive/${encodeURIComponent(props.submission.name)}/${path
		.split('/')
		.map(encodeURIComponent)
		.join('/')}`
const baseName = (path: string) => path.split('/').pop() || path
</script>
