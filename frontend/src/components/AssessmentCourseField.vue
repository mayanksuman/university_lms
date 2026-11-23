<template>
	<Link
		v-if="hasStores"
		:model-value="modelValue ?? ''"
		@update:model-value="(v: string) => emit('update:modelValue', v || null)"
		doctype="LMS Course"
		:label="__('Course')"
		:description="description"
		placeholder=" "
		variant="outline"
	/>
</template>

<script setup lang="ts">
// The author-picked Course of a quiz or programming exercise, like an assignment's
// (lms/lms/assessment_course.py): its instructors get staff access, and the lesson
// editor can list only the current course's ones. Its own component, so the
// upstream forms gain one tag.
import { computed, getCurrentInstance } from 'vue'
import Link from '@/components/Controls/Link.vue'

const props = defineProps<{
	modelValue?: string | null
	doctype: 'LMS Quiz' | 'LMS Programming Exercise'
}>()
// Link reads the settings store. The app always has one; a page mounted without
// it (its own tests) leaves the field out rather than fail.
const hasStores = Boolean(
	getCurrentInstance()?.appContext.config.globalProperties.$pinia,
)
const emit = defineEmits<{ 'update:modelValue': [value: string | null] }>()

const description = computed(() =>
	props.doctype === 'LMS Quiz'
		? __(
				"Only this course's lessons can include the quiz (clear it to use the quiz in another course), and its instructors can open it and review its submissions.",
			)
		: __(
				'Its instructors can open this exercise and review its submissions. Lessons can still use it in any course.',
			),
)
</script>
