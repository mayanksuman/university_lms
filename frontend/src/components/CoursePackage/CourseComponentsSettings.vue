<template>
	<SettingsGroup :title="__('Components')" icon="lucide-layers">
		<SettingRow
			:label="__('Course components')"
			:summary="
				__(
					'Parts of the course, such as Theory and Practical. Each can carry a package: a ZIP of its main PDF and the files it links to, with its folders kept.'
				)
			"
		>
			<template #control>
				<Button @click="openForm(null)">
					<template #prefix>
						<span class="lucide-plus size-4" aria-hidden="true" />
					</template>
					{{ __('Add component') }}
				</Button>
			</template>
		</SettingRow>

		<SettingRow
			v-for="(component, i) in components"
			:key="component.name"
			:label="component.title"
			:summary="summaryOf(component)"
		>
			<template #control>
				<Button
					variant="ghost"
					:disabled="i === 0"
					:aria-label="__('Move up')"
					@click="move(i, -1)"
				>
					<template #icon
						><span class="lucide-arrow-up size-4" aria-hidden="true"
					/></template>
				</Button>
				<Button
					variant="ghost"
					:disabled="i === components.length - 1"
					:aria-label="__('Move down')"
					@click="move(i, 1)"
				>
					<template #icon
						><span class="lucide-arrow-down size-4" aria-hidden="true"
					/></template>
				</Button>
				<Button
					variant="ghost"
					:aria-label="__('Edit')"
					@click="openForm(component)"
				>
					<template #icon
						><span class="lucide-pencil size-4" aria-hidden="true"
					/></template>
				</Button>
				<Button
					variant="ghost"
					:aria-label="__('Delete')"
					@click="remove(component)"
				>
					<template #icon>
						<span
							class="lucide-trash-2 size-4 text-ink-red-5"
							aria-hidden="true"
						/>
					</template>
				</Button>
			</template>
			<div class="space-y-2 text-p-sm text-ink-gray-7">
				<div class="flex flex-wrap items-center gap-2">
					<Button
						:loading="uploads[component.name] !== undefined"
						:disabled="component.status === 'Processing'"
						@click="pickFile(component)"
					>
						<template #prefix>
							<span class="lucide-upload size-4" aria-hidden="true" />
						</template>
						{{
							component.version
								? __('Upload a new version')
								: __('Upload package')
						}}
					</Button>
					<Button
						v-if="
							details[component.name]?.main_file &&
							component.status !== 'Processing'
						"
						@click="importing = component"
					>
						<template #prefix>
							<span class="lucide-list-tree size-4" aria-hidden="true" />
						</template>
						{{ __('Build chapters from bookmarks') }}
					</Button>
					<span v-if="uploads[component.name] !== undefined">
						{{ __('Uploading… {0}%').format(uploads[component.name]) }}
					</span>
				</div>
				<div
					v-if="component.status === 'Failed' && component.error"
					class="text-ink-red-6"
				>
					{{ __('The last upload failed: {0}').format(component.error) }}
				</div>
				<template v-if="details[component.name]?.version">
					<div>
						{{
							__('Version {0}: {1} files, {2}').format(
								details[component.name].version,
								details[component.name].file_count,
								formatBytes(details[component.name].expanded_bytes || 0)
							)
						}}
						<span v-if="details[component.name].package">
							·
							{{
								__('download {0}').format(
									formatBytes(details[component.name].package?.file_size || 0)
								)
							}}
						</span>
					</div>
					<label class="flex flex-wrap items-center gap-2">
						{{ __('Main PDF') }}
						<select
							class="h-7 max-w-xs rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8"
							:value="details[component.name].main_file || ''"
							@change="
								setMainFile(
									component,
									($event.target as HTMLSelectElement).value
								)
							"
						>
							<option value="" disabled>{{ __('Choose…') }}</option>
							<option
								v-for="pdf in details[component.name].pdfs"
								:key="pdf"
								:value="pdf"
							>
								{{ pdf }}
							</option>
						</select>
					</label>
					<div v-if="!details[component.name].missing_links.length">
						{{
							__('All {0} links to package files resolve.').format(
								details[component.name].links
							)
						}}
					</div>
					<div v-else class="text-ink-amber-7">
						{{
							__(
								'{0} links point to files that are not in the package:'
							).format(details[component.name].missing_links.length)
						}}
						<ul class="ms-4 list-disc">
							<li
								v-for="(link, k) in details[component.name].missing_links"
								:key="k"
							>
								{{
									__('{0}, page {1}: {2}').format(
										link.pdf,
										link.page,
										link.target
									)
								}}
							</li>
						</ul>
					</div>
					<div
						v-if="details[component.name].lost_bookmarks.length"
						class="text-ink-amber-7"
					>
						{{
							__(
								'These lessons open at a bookmark the new version no longer has; they keep their page:'
							)
						}}
						<ul class="ms-4 list-disc">
							<li
								v-for="(lost, k) in details[component.name].lost_bookmarks"
								:key="k"
							>
								{{ lost.lesson }}: {{ lost.bookmark.join(' › ') }}
							</li>
						</ul>
					</div>
				</template>
			</div>
		</SettingRow>

		<input
			ref="fileInput"
			type="file"
			accept=".zip,application/zip"
			class="hidden"
			@change="upload"
		/>

		<Dialog
			v-model:open="form.open"
			:title="form.name ? __('Edit component') : __('Add component')"
			size="md"
		>
			<form class="space-y-3" @submit.prevent="saveForm">
				<FormControl v-model="form.title" :label="__('Title')" required />
				<FormControl
					v-model="form.description"
					type="textarea"
					:label="__('Description')"
				/>
				<FormControl
					v-model="form.allow_download"
					type="checkbox"
					:label="__('Students may download the whole package')"
				/>
				<div class="flex justify-end">
					<Button variant="solid" type="submit" :loading="saving">{{
						__('Save')
					}}</Button>
				</div>
			</form>
		</Dialog>

		<BookmarkImportDialog
			v-if="importing"
			:component="importing.name"
			:title="importing.title"
			@close="importing = null"
		/>
	</SettingsGroup>
</template>

<script setup lang="ts">
import { Button, Dialog, FormControl, dialog, toast } from 'frappe-ui'
import {
	computed,
	defineAsyncComponent,
	onBeforeUnmount,
	reactive,
	ref,
	watch,
} from 'vue'
import { useFrappe, useFrappeGetCall, useRealtimeEvent } from '@/data'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import type { CourseComponent } from '@/utils/courseComponents'
import { uploadInChunks } from '@/utils/chunkedUpload'
import { COMPONENTS_METHOD, formatBytes } from '@/utils/packageLinks'
import { resourceErrorMessage } from '@/utils/resource'

const BookmarkImportDialog = defineAsyncComponent(
	() => import('@/components/CoursePackage/BookmarkImportDialog.vue')
)

/** Fork. Course settings: the course's components and their packages. */
const props = defineProps<{ course: string }>()

interface Details {
	version: number
	main_file: string | null
	file_count: number
	expanded_bytes: number
	package: { file_name: string; file_size: number } | null
	pdfs: string[]
	links: number
	missing_links: { pdf: string; page: number; target: string }[]
	lost_bookmarks: { lesson: string; bookmark: string[] }[]
}

const { call } = useFrappe()
const grouping = useFrappeGetCall<{ message: CourseComponent[] }>(
	COMPONENTS_METHOD,
	() => ({ course: props.course })
)
const reload = () => grouping.mutate()
const components = computed<CourseComponent[]>(
	() => grouping.data.value?.message || []
)
const details = ref<Record<string, Details>>({})
// The component whose bookmarks are being turned into chapters.
const importing = ref<CourseComponent | null>(null)

async function loadDetails(list: CourseComponent[]) {
	const entries = await Promise.all(
		list.map(async (c) => [
			c.name,
			await call
				.get<{ message: Details }>('lms.lms.course_packages.get_component', {
					component: c.name,
				})
				.then((r) => r.message)
				.catch(() => null),
		])
	)
	details.value = Object.fromEntries(entries.filter(([, d]) => d))
}
watch(components, loadDetails, { immediate: true })

function summaryOf(component: CourseComponent): string {
	const parts = [component.description || '']
	if (component.status === 'Processing')
		parts.push(__('Unpacking the package…'))
	else if (!component.version) parts.push(__('No package yet.'))
	if (!component.allow_download)
		parts.push(__('Students cannot download the package.'))
	return parts.filter(Boolean).join(' ')
}

// --- add, edit, order, delete ------------------------------------------------

const form = reactive({
	open: false,
	name: '',
	title: '',
	description: '',
	allow_download: true,
})
const saving = ref(false)

function openForm(component: CourseComponent | null) {
	Object.assign(form, {
		open: true,
		name: component?.name || '',
		title: component?.title || '',
		description: component?.description || '',
		allow_download: component ? Boolean(component.allow_download) : true,
	})
}

async function saveForm() {
	saving.value = true
	try {
		await call.post('lms.lms.course_packages.save_component', {
			course: props.course,
			component: form.name || null,
			title: form.title,
			description: form.description,
			allow_download: form.allow_download ? 1 : 0,
		})
		form.open = false
		reload()
	} catch (e) {
		toast.error(resourceErrorMessage(e))
	} finally {
		saving.value = false
	}
}

async function move(index: number, by: number) {
	const order = components.value.map((c) => c.name)
	const [name] = order.splice(index, 1)
	order.splice(index + by, 0, name)
	await call
		.post('lms.lms.course_packages.reorder_components', {
			course: props.course,
			components: JSON.stringify(order),
		})
		.catch((e) => toast.error(resourceErrorMessage(e)))
	reload()
}

function remove(component: CourseComponent) {
	dialog.confirm({
		title: __('Delete this component?'),
		message: __('{0} and its package will be deleted.').format(component.title),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				async onClick({ close }: { close: () => void }) {
					await call
						.post('lms.lms.course_packages.delete_component', {
							component: component.name,
						})
						.then(reload)
						.catch((e) => toast.error(resourceErrorMessage(e)))
					close()
				},
			},
		],
	})
}

async function setMainFile(component: CourseComponent, path: string) {
	await call
		.post('lms.lms.course_packages.set_main_file', {
			component: component.name,
			path,
		})
		.then(reload)
		.catch((e) => toast.error(resourceErrorMessage(e)))
}

// --- uploading a package, in pieces -------------------------------------------

const fileInput = ref<HTMLInputElement | null>(null)
const uploads = reactive<Record<string, number>>({})
let uploadingTo: CourseComponent | null = null

function pickFile(component: CourseComponent) {
	uploadingTo = component
	fileInput.value?.click()
}

function uploadId(): string {
	const bytes = crypto.getRandomValues(new Uint8Array(16))
	return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

async function upload(event: Event) {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	const component = uploadingTo
	if (!file || !component) return
	const id = uploadId()
	uploads[component.name] = 0
	try {
		await uploadInChunks(
			'/api/method/lms.lms.course_package_upload.upload_package_piece',
			file,
			{ component: component.name, upload_id: id },
			(sent, total) =>
				(uploads[component.name] = Math.round((sent / total) * 100))
		)
		toast.success(__('Uploaded. The package is being unpacked.'))
	} catch (e) {
		toast.error((e as Error).message)
	} finally {
		delete uploads[component.name]
		reload()
	}
}

// --- following the unpacking ----------------------------------------------------

useRealtimeEvent('lms_course_component', reload)
// Realtime can be down; a slow poll while anything is being unpacked covers it.
let poll: ReturnType<typeof setInterval> | null = null
watch(
	() => components.value.some((c) => c.status === 'Processing'),
	(processing) => {
		if (processing && !poll) poll = setInterval(reload, 5000)
		if (!processing && poll) {
			clearInterval(poll)
			poll = null
		}
	},
	{ immediate: true }
)
onBeforeUnmount(() => {
	if (poll) clearInterval(poll)
})
</script>
