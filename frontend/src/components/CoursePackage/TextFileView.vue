<template>
	<div v-if="state.loading" class="p-6 text-p-base text-ink-gray-6">
		{{ __('Loading…') }}
	</div>
	<div v-else-if="state.error" class="p-6 text-p-base text-ink-red-6">
		{{ state.error }}
	</div>
	<div v-else-if="notebook" class="space-y-3">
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
		>{{ state.value }}</pre>
</template>

<script setup lang="ts">
// A text file or a Jupyter notebook, read into the page: a package's file
// (PackageFileDialog) or a file of an archive submission (ArchiveReview).
import { reactive, ref, watch } from 'vue'
// @ts-expect-error markdown-it ships no type declarations
import MarkdownIt from 'markdown-it'
import { readNotebook } from '@/utils/notebook'
import { safeUrl } from '@/utils/safeUrl'
import type { NotebookCell } from '@/utils/notebook'

const props = defineProps<{ url: string; notebook?: boolean }>()

const markdown = new MarkdownIt({ html: false, linkify: true })
const state = reactive({ loading: false, error: '', value: '' })
const cells = ref<NotebookCell[]>([])

watch(
	() => [props.url, props.notebook],
	async () => {
		const url = props.url
		state.loading = true
		state.error = ''
		try {
			const response = await fetch(url, { credentials: 'same-origin' })
			if (!response.ok) throw new Error(String(response.status))
			const body = await response.text()
			if (url !== props.url) return
			if (props.notebook) cells.value = readNotebook(body)
			else state.value = body
		} catch {
			state.error = __('This file could not be read.')
		} finally {
			state.loading = false
		}
	},
	{ immediate: true },
)
</script>
