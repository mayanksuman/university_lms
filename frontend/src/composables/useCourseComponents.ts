// Fork: the course outline's chapters grouped under the course's components
// (utils/courseComponents, lms/lms/course_packages.py). CourseOutline renders one
// draggable list per group; a course without components keeps its single list.
import { computed } from 'vue'
import type { Ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappeGetCall, useFrappeMutation } from '@/data'
import { OUTLINE_METHOD } from '@/data/queries/courses'
import { COMPONENTS_METHOD } from '@/utils/packageLinks'
import { resourceErrorMessage } from '@/utils/resource'
import { groupChapters } from '@/utils/courseComponents'
import type { ChapterGroup, CourseComponent } from '@/utils/courseComponents'

interface DropEvent {
	item: { __draggable_context: { element: { name: string } } }
	from: { dataset: Record<string, string | undefined> }
	to: { dataset: Record<string, string | undefined> }
	newIndex: number
}

export interface OutlineGroup<C> extends ChapterGroup<C> {
	key: string
	// undefined: the course has no components; the list has no heading.
	heading: CourseComponent | null | undefined
}

export function useCourseComponents<
	C extends { name: string; component?: string | null }
>(
	courseName: () => string,
	chapters: Ref<C[] | null | undefined>,
	editable: () => boolean = () => false
) {
	// Asked for only when they show: an author's outline has empty ones too.
	const needed = () =>
		courseName() &&
		(editable() || chapters.value?.some((chapter) => chapter.component))
	const { data } = useFrappeGetCall<{ message: CourseComponent[] }>(
		() => (needed() ? COMPONENTS_METHOD : null),
		() => ({ course: courseName() })
	)
	const components = computed(() => data.value?.message || [])

	const groups = computed<OutlineGroup<C>[]>(() => {
		const list = chapters.value || []
		if (!components.value.length)
			// The outline's own array, so dragging reorders it as before.
			return [
				{
					key: '',
					heading: undefined,
					component: null,
					chapters: list,
					start: 0,
				},
			]
		return groupChapters(list, components.value, editable()).map((group) => ({
			...group,
			key: group.component?.name || '',
			heading: group.plain ? undefined : group.component,
		}))
	})

	const moveChapter = useFrappeMutation({
		method: 'lms.lms.course_packages.move_chapter',
		refreshes: () => [[OUTLINE_METHOD, { course: courseName() }]],
		onError: (error: unknown) => toast.error(resourceErrorMessage(error)),
	})

	/** A chapter dropped in a group: its component and place in the course's order. */
	function onChapterDrop<E extends DropEvent>(e: E, fallback: (e: E) => void) {
		if (!components.value.length) return fallback(e)
		const all = groups.value
		const target = all.find((g) => g.key === (e.to.dataset.component || ''))
		const source = all.find((g) => g.key === (e.from.dataset.component || ''))
		if (!target || !source) return
		// The server takes the chapter out first: groups after its own start one earlier.
		const shift = source !== target && source.start < target.start ? 1 : 0
		moveChapter.run({
			chapter: e.item.__draggable_context.element.name,
			component: target.key || null,
			idx: target.start - shift + e.newIndex,
		})
	}

	return { groups, onChapterDrop }
}
