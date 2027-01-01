<template>
	<Dialog
		v-model:open="isOpen"
		size="3xl"
		:title="__('Chapters from bookmarks: {0}').format(title)"
	>
		<div
			v-if="!preview && !previewError"
			class="p-6 text-p-base text-ink-gray-6"
		>
			{{ __('Reading the bookmarks…') }}
		</div>
		<div v-else-if="previewError" class="p-6 text-p-base text-ink-red-6">
			{{ errorMessage }}
		</div>
		<div v-else-if="preview" class="space-y-3">
			<div class="flex flex-wrap items-center gap-4 text-p-sm text-ink-gray-7">
				<label class="flex items-center gap-2">
					{{ __('Chapters from bookmark level') }}
					<select v-model.number="chapterLevel" :class="selectClass">
						<option v-for="level in depth" :key="level" :value="level">
							{{ level }}
						</option>
					</select>
				</label>
				<label class="flex items-center gap-2">
					{{ __('Lessons from level') }}
					<select v-model.number="lessonLevel" :class="selectClass">
						<option :value="chapterLevel">
							{{ __('none: one lesson per chapter') }}
						</option>
						<option v-for="level in lessonLevels" :key="level" :value="level">
							{{ level }}
						</option>
					</select>
				</label>
			</div>
			<p class="text-p-sm text-ink-gray-6">
				{{
					__(
						'Untick what should not become a chapter or lesson. Each lesson opens {0} at its bookmark. Bookmarks a lesson already opens are left out, and references, bibliographies and appendices start unticked.'
					).format(preview.main_file)
				}}
			</p>
			<div
				class="max-h-[55vh] space-y-2 overflow-y-auto rounded border border-outline-gray-2 p-2"
			>
				<div v-for="chapter in plan" :key="chapter.key">
					<label class="flex items-center gap-2">
						<Checkbox
							v-model="chapter.include"
							:aria-label="chapter.title"
							@update:model-value="(on: unknown) => on && tickChapter(chapter)"
						/>
						<input
							v-model="chapter.title"
							class="h-7 flex-1 rounded border border-outline-gray-2 bg-surface-base px-2 text-base-medium text-ink-gray-9"
							:disabled="!chapter.include"
						/>
					</label>
					<div v-if="chapter.include" class="ms-6 mt-1 space-y-1">
						<label
							v-for="lesson in chapter.lessons"
							:key="lesson.key"
							class="flex items-center gap-2 text-p-sm"
						>
							<Checkbox
								v-model="lesson.include"
								:disabled="lesson.exists"
								:aria-label="lesson.title"
							/>
							<input
								v-model="lesson.title"
								class="h-7 flex-1 rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8"
								:disabled="!lesson.include || lesson.exists"
							/>
							<span class="shrink-0 text-ink-gray-6">
								{{
									lesson.exists
										? __('already in the course')
										: __('page {0}').format(lesson.page)
								}}
							</span>
						</label>
					</div>
				</div>
				<div
					v-if="!plan.length"
					class="p-4 text-center text-p-base text-ink-gray-6"
				>
					{{ __('No bookmarks at this level.') }}
				</div>
			</div>
			<div class="flex items-center justify-end gap-3">
				<span class="text-p-sm text-ink-gray-6">
					{{
						__('{0} chapters, {1} lessons').format(payload.length, lessonCount)
					}}
				</span>
				<Button
					variant="solid"
					:disabled="!payload.length"
					:loading="importing"
					@click="run({ component, chapters: payload })"
				>
					{{ __('Create') }}
				</Button>
			</div>
		</div>
	</Dialog>
</template>

<script setup lang="ts">
import { Button, Checkbox, Dialog, toast } from 'frappe-ui'
import { computed, ref, watch } from 'vue'
import { useFrappeGetCall, useFrappeMutation } from '@/data'
import { OUTLINE_METHOD } from '@/data/queries/courses'
import { COMPONENTS_METHOD } from '@/utils/packageLinks'
import { resourceErrorMessage } from '@/utils/resource'
import {
	bookmarkPlan,
	importPayload,
	outlineDepth,
	tickChapter,
} from '@/utils/courseComponents'
import type { OutlineNode, PlanChapter } from '@/utils/courseComponents'

/** Fork. Builds a component's chapters and lessons from its main PDF's bookmarks. */
const props = defineProps<{ component: string; title: string }>()
const emit = defineEmits<{ close: [] }>()

const isOpen = ref(true)
watch(isOpen, (open) => !open && emit('close'))

interface Preview {
	main_file: string
	items: OutlineNode[]
	chapter_level: number
	lesson_level: number
	existing: string[]
}

const selectClass =
	'h-7 rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8'

const chapterLevel = ref(1)
const lessonLevel = ref(2)
const plan = ref<PlanChapter[]>([])

const { data, error: previewError } = useFrappeGetCall<{ message: Preview }>(
	'lms.lms.course_bookmarks.preview_bookmark_import',
	() => ({ component: props.component })
)
const preview = computed(() => data.value?.message)
watch(
	preview,
	(found) => {
		if (!found) return
		chapterLevel.value = found.chapter_level
		lessonLevel.value = found.lesson_level
		rebuild()
	},
	{ immediate: true }
)

const items = computed<OutlineNode[]>(() => preview.value?.items || [])
const depth = computed(() => Math.max(outlineDepth(items.value), 1))
const lessonLevels = computed(() =>
	Array.from(
		{ length: depth.value - chapterLevel.value },
		(_, i) => chapterLevel.value + 1 + i
	)
)

function rebuild() {
	plan.value = bookmarkPlan(
		items.value,
		chapterLevel.value,
		lessonLevel.value,
		preview.value?.existing || []
	)
}

watch(chapterLevel, (level) => {
	if (lessonLevel.value <= level)
		lessonLevel.value = Math.min(level + 1, depth.value)
	rebuild()
})
watch(lessonLevel, rebuild)

const errorMessage = computed(() =>
	resourceErrorMessage(
		previewError.value,
		__('The bookmarks could not be read.')
	)
)

const payload = computed(() => importPayload(plan.value))
const lessonCount = computed(() =>
	payload.value.reduce((n, c) => n + c.lessons.length, 0)
)

const { run, loading: importing } = useFrappeMutation({
	method: 'lms.lms.course_bookmarks.import_bookmarks',
	refreshes: [[OUTLINE_METHOD], [COMPONENTS_METHOD]],
	onSuccess({ message }: { message: { chapters: number; lessons: number } }) {
		toast.success(
			__('{0} chapters and {1} lessons created.').format(
				message.chapters,
				message.lessons
			)
		)
		isOpen.value = false
	},
	onError: (error: unknown) =>
		toast.error(
			resourceErrorMessage(error, __('The chapters could not be created.'))
		),
})
</script>
