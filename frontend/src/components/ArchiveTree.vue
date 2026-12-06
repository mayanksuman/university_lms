<template>
	<ul :class="folder ? 'ms-3 border-s border-outline-gray-1 ps-1' : ''">
		<li v-for="sub in listing.folders" :key="sub">
			<button
				type="button"
				class="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-start hover:bg-surface-gray-2"
				:aria-expanded="!closed.has(sub)"
				@click="toggle(sub)"
			>
				<span
					:class="closed.has(sub) ? 'lucide-folder' : 'lucide-folder-open'"
					class="size-4 shrink-0 text-ink-gray-6"
					aria-hidden="true"
				/>
				<span class="truncate text-p-sm text-ink-gray-8">{{
					baseName(sub)
				}}</span>
			</button>
			<ArchiveTree
				v-if="!closed.has(sub)"
				:folder="sub"
				:files="files"
				:selected="selected"
				@select="(path: string) => emit('select', path)"
			/>
		</li>
		<li v-for="file in listing.files" :key="file.path">
			<button
				type="button"
				class="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-start"
				:class="
					file.path === selected
						? 'bg-surface-gray-3 text-ink-gray-9'
						: 'text-ink-gray-7 hover:bg-surface-gray-2'
				"
				:aria-current="file.path === selected ? 'true' : undefined"
				@click="emit('select', file.path)"
			>
				<span
					class="lucide-file size-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				<span class="truncate text-p-sm">{{ baseName(file.path) }}</span>
			</button>
		</li>
	</ul>
</template>

<script setup lang="ts">
// The folders and files of an Assignment Kit submission (ArchiveReview), one level per
// instance; folders start open and fold on click.
import { computed, reactive } from 'vue'
// Itself, for the subfolders.
import ArchiveTree from '@/components/ArchiveTree.vue'
import { folderEntries } from '@/utils/packageLinks'
import type { PackageFile } from '@/utils/packageLinks'

const props = defineProps<{
	folder: string
	files: PackageFile[]
	selected: string
}>()
const emit = defineEmits<{ select: [path: string] }>()

const listing = computed(() => folderEntries(props.folder, props.files))
const closed = reactive(new Set<string>())
const toggle = (path: string) =>
	closed.has(path) ? closed.delete(path) : closed.add(path)
const baseName = (path: string) => path.split('/').pop() || path
</script>
