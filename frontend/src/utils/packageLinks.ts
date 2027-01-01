// Fork: course component packages (lms/lms/course_packages.py):
// their URLs and how each file type opens. Links in a package PDF are resolved on
// the server (resolve_link), once, when it unpacks the package. Free of Vue so it
// can be unit tested.

export const COMPONENTS_METHOD = 'lms.lms.course_packages.get_course_components'
export const PACKAGE_PREFIX = '/course-package/'

export interface PackageLocation {
	component: string
	path: string
}

export interface PackageFile {
	path: string
	size: number
	openable: boolean
}

export type PackageDest = { page: number } | { named: string } | null

export type FileView =
	| 'pdf'
	| 'video'
	| 'image'
	| 'html'
	| 'notebook'
	| 'text'
	| 'other'

const VIEWS: Record<string, FileView> = {
	pdf: 'pdf',
	mp4: 'video',
	webm: 'video',
	ogv: 'video',
	mov: 'video',
	png: 'image',
	jpg: 'image',
	jpeg: 'image',
	gif: 'image',
	svg: 'image',
	html: 'html',
	htm: 'html',
	ipynb: 'notebook',
	py: 'text',
	txt: 'text',
	csv: 'text',
	json: 'text',
	xml: 'text',
	md: 'text',
}

// Text views read the file into the page; past this, it is only in the download.
export const TEXT_VIEW_MAX_BYTES = 2 * 1024 * 1024

export function extensionOf(path: string): string {
	const name = path.split('/').pop() || ''
	const dot = name.lastIndexOf('.')
	return dot > 0 ? name.slice(dot + 1).toLowerCase() : ''
}

export function fileView(path: string, size = 0): FileView {
	const extension = extensionOf(path)
	// Extensionless files (ReadMe) are text.
	const view = extension ? VIEWS[extension] || 'other' : 'text'
	if ((view === 'text' || view === 'notebook') && size > TEXT_VIEW_MAX_BYTES)
		return 'other'
	return view
}

/** `/course-package/<component>/[v<n>/]<path>` (or an absolute URL to it). */
export function parsePackageUrl(
	url: string | undefined | null
): PackageLocation | null {
	if (!url) return null
	let pathname = url
	try {
		pathname = new URL(url, 'http://x').pathname
	} catch {
		return null
	}
	if (!pathname.startsWith(PACKAGE_PREFIX)) return null
	const [component, ...rest] = pathname.slice(PACKAGE_PREFIX.length).split('/')
	if (/^v\d+$/.test(rest[0] || '')) rest.shift()
	const path = rest.map((part) => safeDecode(part)).join('/')
	return component && path ? { component, path } : null
}

function safeDecode(part: string): string {
	try {
		return decodeURIComponent(part)
	} catch {
		return part
	}
}

export function isPackageUrl(url: string | undefined | null): boolean {
	return parsePackageUrl(url) !== null
}

/** The unversioned URL lessons store; the server redirects it to the current version. */
export function packageFileUrl(component: string, path: string): string {
	return `${PACKAGE_PREFIX}${component}/${path
		.split('/')
		.map(encodeURIComponent)
		.join('/')}`
}

export function packageDownloadUrl(component: string): string {
	return `/api/method/lms.lms.course_packages.download_package?component=${encodeURIComponent(
		component
	)}`
}

/** `#page=N`, `#nameddest=X` or a bare `#X` (a named destination). */
export function parseFragment(
	fragment: string | null | undefined
): PackageDest {
	if (!fragment) return null
	const page = /^page=(\d+)/.exec(fragment)
	if (page) return { page: Number(page[1]) }
	const named = /^nameddest=(.+)$/.exec(fragment)
	return { named: safeDecode(named ? named[1] : fragment) }
}

/** The files directly in `folder`, and its direct subfolders. */
export function folderEntries(
	folder: string,
	files: PackageFile[]
): { folders: string[]; files: PackageFile[] } {
	const prefix = folder ? `${folder}/` : ''
	const folders = new Set<string>()
	const direct: PackageFile[] = []
	for (const file of files) {
		if (!file.path.startsWith(prefix)) continue
		const rest = file.path.slice(prefix.length)
		const slash = rest.indexOf('/')
		if (slash < 0) direct.push(file)
		else folders.add(prefix + rest.slice(0, slash))
	}
	return { folders: [...folders].sort(), files: direct }
}

export function formatBytes(bytes: number): string {
	if (bytes < 1024) return `${bytes} B`
	const units = ['KB', 'MB', 'GB']
	let value = bytes / 1024
	let unit = 0
	while (value >= 1024 && unit < units.length - 1) {
		value /= 1024
		unit++
	}
	return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`
}
