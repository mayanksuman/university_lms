// Fork: Assignment.vue's columns while ArchiveReview has the left one: the grading column
// folds away from its toolbar, and keeps the width the grader drags it to (PaneResizer).
import { computed, ref } from 'vue'
import type { Ref } from 'vue'
import { useStorage } from '@vueuse/core'

export function useArchiveColumns(isReview: Ref<boolean>) {
	const isGradingOpen = ref(true)
	// A fraction of the screen.
	const gradingWidth = useStorage('lms-archive-grading-width', 0.16)
	const reviewColumns = computed(() => {
		if (!isReview.value) return ''
		return isGradingOpen.value
			? '@2xl:!grid-cols-[minmax(0,1fr)_minmax(0,var(--grading-w))]'
			: '@2xl:!grid-cols-1'
	})
	return { isGradingOpen, gradingWidth, reviewColumns }
}
