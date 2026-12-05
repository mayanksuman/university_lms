// Course components (lms/lms/course_packages.py): grouping the outline's chapters
// under them, and turning a package PDF's bookmarks into chapters and lessons.
// Free of Vue so it can be unit tested.

export interface CourseComponent {
	name: string
	title: string
	description?: string | null
	position?: number
	version: number
	main_file?: string | null
	can_open: boolean
	can_download: boolean
	// Authors only.
	allow_download?: 0 | 1
	status?: 'No package' | 'Processing' | 'Ready' | 'Failed'
	error?: string | null
}

export interface ComponentGrouping {
	components: CourseComponent[]
	chapters: Record<string, string>
	can_edit: boolean
}

export interface ChapterGroup<C> {
	// null: chapters without a component, or a course without components.
	component: CourseComponent | null
	chapters: C[]
	// Where the group's first chapter sits in the course's order (0-based).
	start: number
	// No chapter has a component yet: the list shows without an "Other" heading.
	plain?: boolean
}

/**
 * The outline's chapters under their components, in the components' order, with
 * chapters without one last. A course without components is one group without a
 * heading. The server keeps each component's chapters together, so this order is
 * the course's order. Authors also get empty components, to drag chapters into.
 */
export function groupChapters<C extends { name: string }>(
	chapters: C[],
	grouping?: ComponentGrouping | null,
): ChapterGroup<C>[] {
	if (!grouping?.components?.length)
		return [{ component: null, chapters: [...chapters], start: 0 }]
	const byComponent = new Map<string, C[]>()
	const other: C[] = []
	for (const chapter of chapters) {
		const component = grouping.chapters[chapter.name]
		if (component && grouping.components.some((c) => c.name === component)) {
			if (!byComponent.has(component)) byComponent.set(component, [])
			byComponent.get(component)!.push(chapter)
		} else other.push(chapter)
	}
	if (!byComponent.size) {
		// Authors still get the components after the list, to drag chapters into.
		const empty = grouping.can_edit ? grouping.components : []
		return [
			{ component: null, chapters: other, start: 0, plain: true },
			...empty.map((component) => ({
				component,
				chapters: [],
				start: other.length,
			})),
		]
	}
	const groups: ChapterGroup<C>[] = []
	let start = 0
	for (const component of grouping.components) {
		const own = byComponent.get(component.name) || []
		if (!own.length && !grouping.can_edit) continue
		groups.push({ component, chapters: own, start })
		start += own.length
	}
	// "Other" only holds chapters: never an empty heading, for authors either.
	if (other.length) groups.push({ component: null, chapters: other, start })
	return groups
}

// --- chapters and lessons from bookmarks ---------------------------------------

export interface OutlineNode {
	title: string
	page: number | null
	unique?: boolean
	children: OutlineNode[]
}

export interface PlanLesson {
	key: string
	title: string
	page: number
	path: string[]
	unique: boolean
	// A lesson of this component already opens this bookmark.
	exists: boolean
	include: boolean
}

export interface PlanChapter {
	key: string
	title: string
	include: boolean
	lessons: PlanLesson[]
}

interface Placed {
	node: OutlineNode
	path: string[]
}

function atDepth(
	nodes: OutlineNode[],
	depth: number,
	path: string[] = [],
): Placed[] {
	const found: Placed[] = []
	for (const node of nodes) {
		const here = [...path, node.title]
		if (depth === 1) found.push({ node, path: here })
		else found.push(...atDepth(node.children, depth - 1, here))
	}
	return found
}

function firstPage(node: OutlineNode): number {
	if (node.page) return node.page
	for (const child of node.children) {
		const page = firstPage(child)
		if (page) return page
	}
	return 0
}

export function bookmarkKey(
	path: string[],
	unique: boolean,
	page: number,
): string {
	// Same keys as _bookmark_key in course_packages.py.
	return unique ? JSON.stringify(path) : `page:${Math.max(page, 1)}`
}

/** The outline's depth: 1 for a flat list. */
export function outlineDepth(nodes: OutlineNode[]): number {
	return nodes.length
		? 1 + Math.max(...nodes.map((n) => outlineDepth(n.children)))
		: 0
}

// Back matter: shown in the plan but left unticked, for the author to tick if wanted.
// A leading number ("7.", "12 ", "IV.") is ignored; "Appendix A: Tables" matches.
const BACK_MATTER =
	/^(?:(?:\d+(?:\.\d+)*|[ivxlc]+)[.):\-]?\s+)?(?:refe?rences?|bibliography|additional resources|appendix|appendices)\b/i

export const isBackMatter = (title: string): boolean =>
	BACK_MATTER.test((title || '').trim())

/**
 * Chapters from the bookmarks at `chapterLevel`, each with lessons from its
 * bookmarks at `lessonLevel`; a chapter with none there becomes one lesson of its
 * own. Bookmarks a lesson already opens are shown, unticked, and so is back matter
 * (References, Bibliography, Additional Resources, Appendix, Appendices).
 */
export function bookmarkPlan(
	items: OutlineNode[],
	chapterLevel: number,
	lessonLevel: number,
	existing: string[] = [],
): PlanChapter[] {
	const known = new Set(existing)
	const lesson = ({ node, path }: Placed, backMatter: boolean): PlanLesson => {
		const unique = node.unique !== false
		const page = firstPage(node) || 1
		const key = bookmarkKey(path, unique, page)
		const exists = known.has(key)
		return {
			key,
			title: node.title,
			page,
			path,
			unique,
			exists,
			include: !exists && !backMatter && !isBackMatter(node.title),
		}
	}
	return atDepth(items, chapterLevel).map((chapter, i) => {
		const below =
			lessonLevel > chapterLevel
				? atDepth(
						chapter.node.children,
						lessonLevel - chapterLevel,
						chapter.path,
					)
				: []
		const backMatter = isBackMatter(chapter.node.title)
		const lessons = (below.length ? below : [chapter]).map((placed) =>
			lesson(placed, backMatter),
		)
		return {
			key: `${i}:${chapter.path.join('\u0000')}`,
			title: chapter.node.title,
			include: lessons.some((l) => l.include),
			lessons,
		}
	})
}

/** Ticks a chapter, and its new lessons when none is ticked (back matter starts so). */
export function tickChapter(chapter: PlanChapter) {
	chapter.include = true
	if (chapter.lessons.some((l) => l.include)) return
	for (const lesson of chapter.lessons) lesson.include = !lesson.exists
}

/** What import_bookmarks takes: the ticked chapters with their ticked, new lessons. */
export function importPayload(plan: PlanChapter[]) {
	return plan
		.filter((chapter) => chapter.include)
		.map((chapter) => ({
			title: chapter.title.trim(),
			lessons: chapter.lessons
				.filter((l) => l.include && !l.exists)
				.map((l) => ({
					title: l.title.trim(),
					page: l.page,
					path: l.path,
					unique: l.unique,
				})),
		}))
		.filter((chapter) => chapter.lessons.length)
}
