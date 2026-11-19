// Finding a PDF bookmark again by its titles, for "Start at bookmark".
//
// PdfViewer.vue flattens the PDF's outline (bookmarks) in document order. A
// bookmark is stored by its path of titles from the top, e.g.
// ["Module 2", "Autoencoders"], because titles like "Introduction" repeat across
// sections. Looking it up again by title, not by page, keeps it working after
// the PDF is re-uploaded with slides added or removed.

export interface OutlineItem {
	id: number
	title: string
	page: number | null
	depth: number
	parentId: number | null
}

// Titles from the top level down to `item`.
export function outlinePath(items: OutlineItem[], item: OutlineItem): string[] {
	const path: string[] = []
	for (let node: OutlineItem | undefined = item; node; ) {
		path.unshift(node.title)
		node = node.parentId == null ? undefined : items[node.parentId]
	}
	return path
}

// The bookmark at `path`. When the outline was reorganised and that exact path
// is gone, the first bookmark with the same last title.
export function findOutlineItem(
	items: OutlineItem[],
	path: string[] | undefined
): OutlineItem | undefined {
	if (!path?.length) return undefined
	const wanted = path.join('\u0000')
	const exact = items.find(
		(item) => outlinePath(items, item).join('\u0000') === wanted
	)
	return exact || items.find((item) => item.title === path[path.length - 1])
}
