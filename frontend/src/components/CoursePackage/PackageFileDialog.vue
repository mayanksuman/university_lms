<template>
	<Dialog v-model:open="isOpen" size="5xl" :title="heading">
		<div class="flex min-h-[60vh] flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<Button v-if="history.length" @click="back">
					<template #prefix>
						<span
							class="lucide-arrow-left size-4 rtl:rotate-180"
							aria-hidden="true"
						/>
					</template>
					{{ __('Back') }}
				</Button>
				<nav
					v-if="current.kind === 'folder'"
					class="flex min-w-0 flex-wrap items-center gap-1 text-p-sm text-ink-gray-7"
					:aria-label="__('Folder')"
				>
					<button
						v-for="crumb in crumbs"
						:key="crumb.path"
						type="button"
						class="rounded px-1 hover:bg-surface-gray-2"
						@click="go({ kind: 'folder', path: crumb.path, dest: null })"
					>
						{{ crumb.label }} /
					</button>
				</nav>
				<div class="ms-auto flex items-center gap-2">
					<Button
						v-if="current.kind === 'file' && view === 'html' && entry?.openable"
						@click="openInTab(current.path)"
					>
						{{ __('Open in a new tab') }}
					</Button>
					<Button v-if="canDownload" variant="subtle" @click="downloadPackage">
						<template #prefix>
							<span class="lucide-download size-4" aria-hidden="true" />
						</template>
						{{ __('Download package') }}
					</Button>
				</div>
			</div>

			<div
				v-if="tree.loading && !tree.data"
				class="p-6 text-p-base text-ink-gray-6"
			>
				{{ __('Loading…') }}
			</div>

			<!-- A folder of the package. -->
			<ul
				v-else-if="current.kind === 'folder'"
				class="divide-y divide-outline-gray-1 rounded border border-outline-gray-2"
			>
				<li v-for="folder in listing.folders" :key="folder">
					<button
						type="button"
						class="flex w-full items-center gap-2 px-3 py-2 text-start hover:bg-surface-gray-1"
						@click="go({ kind: 'folder', path: folder, dest: null })"
					>
						<span
							class="lucide-folder size-4 text-ink-gray-6"
							aria-hidden="true"
						/>
						<span class="truncate text-p-base text-ink-gray-9">{{
							baseName(folder)
						}}</span>
					</button>
				</li>
				<li v-for="file in listing.files" :key="file.path">
					<button
						type="button"
						class="flex w-full items-center gap-2 px-3 py-2 text-start hover:bg-surface-gray-1"
						@click="openFile(file.path)"
					>
						<span
							class="lucide-file size-4 text-ink-gray-6"
							aria-hidden="true"
						/>
						<span class="min-w-0 flex-1 truncate text-p-base text-ink-gray-9">
							{{ baseName(file.path) }}
						</span>
						<span class="shrink-0 text-p-sm text-ink-gray-6">{{
							formatBytes(file.size)
						}}</span>
					</button>
				</li>
				<li
					v-if="!listing.folders.length && !listing.files.length"
					class="px-3 py-6 text-center text-p-base text-ink-gray-6"
				>
					{{ __('This folder is empty.') }}
				</li>
			</ul>

			<!-- A file: shown by its type, or offered in the package download. -->
			<template v-else>
				<div v-if="!entry" class="p-6 text-p-base text-ink-gray-7">
					{{ __('This file is not in the package: {0}').format(current.path) }}
				</div>
				<div
					v-else-if="!entry.openable || view === 'other' || view === 'html'"
					class="flex flex-col items-center gap-2 p-10 text-center"
				>
					<span
						class="lucide-file-archive size-8 text-ink-gray-5"
						aria-hidden="true"
					/>
					<div class="text-base-medium text-ink-gray-9">
						{{ baseName(entry.path) }}
					</div>
					<div class="text-p-sm text-ink-gray-6">
						{{ formatBytes(entry.size) }}
					</div>
					<div
						v-if="view === 'html' && entry.openable"
						class="text-p-base text-ink-gray-7"
					>
						{{ __('This page opens in a new tab.') }}
					</div>
					<div v-else class="text-p-base text-ink-gray-7">
						{{ __('Included in the package download.') }}
					</div>
				</div>
				<PdfViewer
					v-else-if="view === 'pdf'"
					:key="current.path"
					:file="packageFileUrl(component, current.path)"
					:startPage="destPage"
					:startDest="destName"
					:editable="false"
				/>
				<video
					v-else-if="view === 'video'"
					:key="current.path"
					class="max-h-[70vh] w-full rounded bg-surface-gray-9"
					controls
					autoplay
					:src="safeUrl(packageFileUrl(component, current.path))"
				>
					{{
						__(
							'This video cannot play in this browser; it is in the package download.',
						)
					}}
				</video>
				<img
					v-else-if="view === 'image'"
					class="mx-auto max-h-[70vh] max-w-full object-contain"
					:src="safeUrl(packageFileUrl(component, current.path))"
					:alt="baseName(current.path)"
				/>
				<div v-else-if="text.loading" class="p-6 text-p-base text-ink-gray-6">
					{{ __('Loading…') }}
				</div>
				<div v-else-if="text.error" class="p-6 text-p-base text-ink-red-6">
					{{ text.error }}
				</div>
				<div v-else-if="view === 'notebook'" class="space-y-3">
					<div v-for="(cell, i) in cells" :key="i">
						<div
							v-if="cell.type === 'markdown'"
							class="prose prose-sm max-w-none"
							v-safe-html:rich="markdown.render(cell.source)"
						></div>
						<template v-else>
							<pre
								class="whitespace-pre-wrap break-words rounded bg-surface-gray-1 p-3 font-mono text-p-sm"
								>{{ cell.source }}</pre>
							<template v-for="(out, k) in cell.outputs" :key="k">
								<img
									v-if="out.image"
									:src="safeUrl(out.image, { inlineImage: true })"
									class="max-w-full"
									alt=""
								/>
								<pre
									v-else
									class="whitespace-pre-wrap break-words rounded border border-outline-gray-1 p-3 font-mono text-p-sm"
									>{{ out.text }}</pre>
							</template>
						</template>
					</div>
				</div>
				<pre
					v-else
					class="max-h-[70vh] overflow-auto whitespace-pre-wrap break-words rounded bg-surface-gray-1 p-3 font-mono text-p-sm"
					>{{ text.value }}</pre>
			</template>
		</div>
	</Dialog>
</template>

<script setup lang="ts">
import { Button, Dialog, createResource } from 'frappe-ui'
import { computed, defineAsyncComponent, reactive, ref, watch } from 'vue'
// @ts-expect-error markdown-it ships no type declarations
import MarkdownIt from 'markdown-it'
import { readNotebook } from '@/utils/notebook'
import { openExternal } from '@/utils/openExternal'
import { safeUrl } from '@/utils/safeUrl'
import type { NotebookCell } from '@/utils/notebook'
import {
	fileView,
	folderEntries,
	formatBytes,
	packageDownloadUrl,
	packageFileUrl,
} from '@/utils/packageLinks'
import type { PackageDest, PackageFile } from '@/utils/packageLinks'

// Lazy: PdfViewer mounts this dialog, and a PDF in the package opens in one too.
const PdfViewer = defineAsyncComponent(
	() => import('@/components/PdfViewer.vue'),
)

interface Target {
	kind: 'file' | 'folder'
	path: string
	dest: PackageDest
}

const props = defineProps<{
	component: string
	title?: string
	target: Target
}>()

const isOpen = defineModel<boolean>('open', { default: false })

const markdown = new MarkdownIt({ html: false, linkify: true })

const current = ref<Target>(props.target)
const history = ref<Target[]>([])
watch(
	() => props.target,
	(target) => {
		current.value = target
		history.value = []
	},
)

const tree = createResource({
	url: 'lms.lms.course_packages.get_package_tree',
	cache: ['course_package_tree', props.component],
	params: { component: props.component },
	auto: true,
})

const files = computed<PackageFile[]>(() => tree.data?.files || [])
const canDownload = computed<boolean>(() => Boolean(tree.data?.can_download))
const entry = computed(() =>
	files.value.find((f) => f.path === current.value.path),
)
const view = computed(() =>
	fileView(current.value.path, entry.value?.size || 0),
)
const listing = computed(() => folderEntries(current.value.path, files.value))
const destPage = computed(() =>
	current.value.dest && 'page' in current.value.dest
		? current.value.dest.page
		: 1,
)
const destName = computed(() =>
	current.value.dest && 'named' in current.value.dest
		? current.value.dest.named
		: '',
)

const heading = computed(() => {
	const base = props.title || __('Package')
	return current.value.path ? `${base}: ${current.value.path}` : base
})

const crumbs = computed(() => {
	const parts = current.value.path ? current.value.path.split('/') : []
	return [
		{ label: props.title || __('Package'), path: '' },
		...parts.map((part, i) => ({
			label: part,
			path: parts.slice(0, i + 1).join('/'),
		})),
	]
})

const baseName = (path: string) => path.split('/').pop() || path

function go(target: Target) {
	history.value.push(current.value)
	current.value = target
}

function back() {
	const previous = history.value.pop()
	if (previous) current.value = previous
}

function downloadPackage() {
	window.location.assign(packageDownloadUrl(props.component))
}

function openInTab(path: string) {
	openExternal(packageFileUrl(props.component, path))
}

function openFile(path: string) {
	const file = files.value.find((f) => f.path === path)
	if (file?.openable && fileView(path, file.size) === 'html') {
		openInTab(path)
		return
	}
	go({ kind: 'file', path, dest: null })
}

// Text and notebooks are read into the page.
const text = reactive<{ loading: boolean; error: string; value: string }>({
	loading: false,
	error: '',
	value: '',
})
const cells = ref<NotebookCell[]>([])

watch(
	[() => current.value, entry, view],
	async () => {
		if (
			current.value.kind !== 'file' ||
			!entry.value?.openable ||
			(view.value !== 'text' && view.value !== 'notebook')
		)
			return
		const path = current.value.path
		text.loading = true
		text.error = ''
		try {
			const response = await fetch(packageFileUrl(props.component, path), {
				credentials: 'same-origin',
			})
			if (!response.ok) throw new Error(String(response.status))
			const body = await response.text()
			if (path !== current.value.path) return
			if (view.value === 'notebook') cells.value = readNotebook(body)
			else text.value = body
		} catch {
			text.error = __('This file could not be read.')
		} finally {
			text.loading = false
		}
	},
	{ immediate: true },
)
</script>
