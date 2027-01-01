<template>
	<div
		class="mt-3 flex items-start gap-2 border-b border-outline-gray-1 px-2 pb-2 first:mt-0"
	>
		<div class="min-w-0 flex-1">
			<div class="text-sm-semibold uppercase tracking-wide text-ink-gray-6">
				{{ component ? component.title : __('Other') }}
			</div>
			<div
				v-if="component?.description"
				class="mt-0.5 text-p-sm text-ink-gray-6"
			>
				{{ component.description }}
			</div>
			<div
				v-if="withProgress && total"
				class="mt-0.5 text-p-sm text-ink-gray-6"
			>
				{{ __('{0} of {1} lessons completed').format(done, total) }}
			</div>
		</div>
		<template v-if="component">
			<Tooltip v-if="component.can_open" :text="__('Package files')">
				<Button
					variant="ghost"
					:aria-label="__('Package files')"
					@click="open = true"
				>
					<template #icon>
						<span
							class="lucide-folder-open size-4 text-ink-gray-7"
							aria-hidden="true"
						/>
					</template>
				</Button>
			</Tooltip>
			<Tooltip v-if="component.can_download" :text="__('Download package')">
				<Button
					variant="ghost"
					:aria-label="__('Download package')"
					@click="download"
				>
					<template #icon>
						<span
							class="lucide-download size-4 text-ink-gray-7"
							aria-hidden="true"
						/>
					</template>
				</Button>
			</Tooltip>
		</template>
		<PackageFileDialog
			v-if="component && opened"
			v-model:open="open"
			:component="component.name"
			:title="component.title"
			:target="{ kind: 'folder', path: '', dest: null }"
		/>
	</div>
</template>

<script setup lang="ts">
import { Button, Tooltip } from 'frappe-ui'
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import type { CourseComponent } from '@/utils/courseComponents'
import { packageDownloadUrl } from '@/utils/packageLinks'

const PackageFileDialog = defineAsyncComponent(
	() => import('@/components/CoursePackage/PackageFileDialog.vue')
)

/** Fork. A component's heading in the course outline, above its chapters. */
const props = defineProps<{
	component: CourseComponent | null
	chapters: { lessons?: { is_complete?: boolean | 0 | 1 }[] }[]
	withProgress?: boolean
}>()

const open = ref(false)
// Mounted on first open only, so the outline does not load every package's files.
const opened = ref(false)
watch(open, (value) => value && (opened.value = true))

const lessons = computed(() => props.chapters.flatMap((c) => c.lessons || []))
const total = computed(() => lessons.value.length)
const done = computed(() => lessons.value.filter((l) => l.is_complete).length)

function download() {
	if (props.component)
		window.location.assign(packageDownloadUrl(props.component.name))
}
</script>
