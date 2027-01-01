// The lesson editor's Upload block, extended for PDFs: LMS's own viewer
// (PdfViewer.vue) when the course opts in, "Start at page" / "or start at
// bookmark" controls, and the last page remembered per lesson in the editor.
//
// A subclass in its own file, registered in getEditorTools (utils/index.js),
// so upstream's utils/upload.ts stays untouched and keeps rebasing cleanly.
// Everything that is not a PDF goes to the upstream Upload unchanged.
import { createApp } from 'vue'
import PdfViewer from '@/components/PdfViewer.vue'
import { registerDirectives } from '@/directives'
import { usesWebkitPdfViewer } from '@/utils/pdfViewer'
import { embedFrame } from '@/utils/blockDom'
import { Upload } from '@/utils/upload'
import {
	courseFromLocation,
	inlinePdfSetting,
	loadInlinePdfSetting,
} from '@/utils/coursePdfViewer'
import translationPlugin from '../translation'
import { useFrappe } from '@/data'
import {
	COMPONENTS_METHOD,
	isPackageUrl,
	packageFileUrl,
} from '@/utils/packageLinks'
import type { CourseComponent } from '@/utils/courseComponents'

// What the block saves for a PDF, on top of Upload's own fields.
interface PdfStart {
	// The page the viewer opens at, when not the first.
	start_page?: number
	// Or the bookmark it opens at, by its path of titles. start_page holds that
	// bookmark's page, for the browser's own viewer and as a fallback.
	start_bookmark?: string[]
}

type UploadArgs = ConstructorParameters<typeof Upload>[0]
type UploadedFile = Parameters<Upload['renderFile']>[0]
type PdfData = Upload['data'] & PdfStart

// A bookmark as PdfViewer reports it to the editor.
interface PdfBookmark {
	title: string
	page: number | null
	depth: number
	path: string[]
}

// What the PDF viewer exposes (PdfViewer.vue's defineExpose) that the block uses.
interface PdfViewerApi {
	goToPage(page: number): void
}

// A stored start page as a whole page number, 1 when absent or invalid.
const startPageOf = (data: PdfStart): number => {
	const page = Math.floor(Number(data?.start_page))
	return Number.isFinite(page) && page > 1 ? page : 1
}

// A stored start bookmark as a list of titles, empty when absent or invalid.
const startBookmarkOf = (data: PdfStart): string[] => {
	const path = data?.start_bookmark
	return Array.isArray(path) && path.every((t) => typeof t === 'string')
		? path
		: []
}

const samePath = (a: string[], b: string[]) =>
	a.length === b.length && a.every((title, i) => title === b[i])

// An iframe cannot clip its own corners in every browser, so it sits in a
// rounded wrapper (as in upload.ts).
const embedCard = (child: HTMLElement): HTMLDivElement => {
	const card = document.createElement('div')
	card.className = 'overflow-hidden rounded-7'
	card.append(child)
	return card
}

// EditorJS deep-copies plain config objects when the editor starts, so later
// changes to the upload context (docname once the lesson is saved) never reach
// the blocks. getEditorTools passes { getContext } instead; this turns it back
// into an object that reads the live context, so upstream code using
// `this.config` (the uploader's uploadContext) sees current values too.
export const liveConfig = (
	config: Record<string, unknown>
): Record<string, unknown> => {
	const getContext = config.getContext
	if (typeof getContext !== 'function') return config
	const live = (): Record<string, unknown> =>
		(getContext() as Record<string, unknown>) || {}
	return new Proxy({} as Record<string, unknown>, {
		get: (_t, key) => Reflect.get(live(), key),
		has: (_t, key) => Reflect.has(live(), key),
		ownKeys: () => Reflect.ownKeys(live()),
		getOwnPropertyDescriptor: (_t, key) => {
			const descriptor = Reflect.getOwnPropertyDescriptor(live(), key)
			if (descriptor) descriptor.configurable = true
			return descriptor
		},
	})
}

export class PdfUpload extends Upload {
	declare data: PdfData
	viewer: PdfViewerApi | null = null
	// The editor's start controls, kept so each can update the other.
	pageInput: HTMLInputElement | null = null
	bookmarkSelect: HTMLSelectElement | null = null
	bookmarks: PdfBookmark[] = []
	course: string

	constructor(args: UploadArgs) {
		super(args)
		this.config = liveConfig(this.config)
		this.course = courseFromLocation()
	}

	// LMS's viewer or the browser's own: the context can force it (tests, other
	// hosts); otherwise WebKit always needs it, and a course can opt in.
	inlineViewer(fileUrl?: string): boolean | undefined {
		// A course component's PDF links to its package's files, which only LMS's
		// viewer can follow.
		if (isPackageUrl(fileUrl)) return true
		const forced = this.config.inlinePdf
		if (typeof forced === 'boolean') return forced || usesWebkitPdfViewer()
		if (usesWebkitPdfViewer()) return true
		return inlinePdfSetting(this.course)
	}

	renderFile(file: UploadedFile): void {
		if (file.file_type != 'PDF') {
			super.renderFile(file)
			return
		}
		this.wrapper.className = 'not-prose my-5'
		const inline = this.inlineViewer(file.file_url)
		if (inline === undefined) {
			// The course's setting is not known yet: render once it is.
			this.wrapper.replaceChildren()
			void loadInlinePdfSetting(this.course).then(() => {
				if (this.wrapper && this.data.file_url === file.file_url)
					this.renderFile(file)
			})
			return
		}
		this.renderPdf(file, inline)
	}

	renderPdf(file: UploadedFile, inline: boolean): void {
		this.app?.unmount()
		this.app = null
		this.viewer = null
		const startPage = startPageOf(this.data)
		// Bookmarks are read by LMS's viewer; the browser's own viewer can't list them.
		const controls = this.readOnly ? [] : this.startControls(inline)
		if (!inline) {
			// The browser's own viewer opens at #page=N. Added here, after the server
			// has rewritten a private file's URL, so the fragment never reaches it.
			const frame = embedFrame(
				startPage > 1 ? `${file.file_url}#page=${startPage}` : file.file_url,
				{
					width: '100%',
					height: '700px',
					class: 'block',
					type: 'application/pdf',
				},
				__('PDF document')
			)
			this.wrapper.replaceChildren(
				...controls,
				...(frame ? [embedCard(frame)] : [])
			)
			return
		}
		// mount()/unmount() is tracked so destroy() can tear the pdf.js worker and
		// render tasks down.
		const host = document.createElement('div')
		this.wrapper.replaceChildren(...controls, host)
		this.app = createApp(PdfViewer, {
			file: file.file_url,
			startPage,
			startBookmark: startBookmarkOf(this.data),
			onOutline: this.readOnly
				? null
				: (items: PdfBookmark[]) => this.fillBookmarks(items),
			// The lesson editor remembers the last page per lesson and PDF.
			positionKey: this.positionKey(file.file_url),
		})
		registerDirectives(this.app)
		this.app.use(translationPlugin)
		this.viewer = this.app.mount(host) as unknown as PdfViewerApi
	}

	// Editor only: besides uploading, a PDF from one of the course's components.
	renderFileUploader(): void {
		super.renderFileUploader()
		if (!this.readOnly && this.course) void this.addComponentPicker()
	}

	async addComponentPicker(): Promise<void> {
		const get = <T>(method: string, params: object): Promise<T | null> =>
			useFrappe()
				.call.get<{ message: T }>(method, params)
				.then((r) => r.message)
				.catch(() => null)
		const components = await get<CourseComponent[]>(COMPONENTS_METHOD, {
			course: this.course,
		})
		const groups = await Promise.all(
			(components || [])
				.filter((component) => component.can_open)
				.map(async (component) => {
					const tree = await get<{ files: { path: string }[] }>(
						'lms.lms.course_packages.get_package_tree',
						{ component: component.name }
					)
					const pdfs = (tree?.files || [])
						.map((file) => file.path)
						.filter((path) => path.toLowerCase().endsWith('.pdf'))
					return { component, pdfs }
				})
		)
		const offered = groups.filter((group) => group.pdfs.length)
		if (!this.wrapper || this.data.file_url || !offered.length) return

		const label = document.createElement('label')
		label.className = 'mt-2 flex items-center gap-2 text-p-sm text-ink-gray-7'
		label.append(__('or a PDF from a component'))
		const select = document.createElement('select')
		select.className =
			'h-7 max-w-xs rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8'
		select.append(new Option(__('Choose…'), ''))
		for (const { component, pdfs } of offered) {
			const group = document.createElement('optgroup')
			group.label = component.title
			for (const path of pdfs) {
				const main = path === component.main_file ? ` (${__('main')})` : ''
				group.append(
					new Option(`${path}${main}`, packageFileUrl(component.name, path))
				)
			}
			select.append(group)
		}
		select.addEventListener('change', () => {
			if (!select.value) return
			this.data.file_url = select.value
			this.data.file_type = 'PDF'
			this.uploader?.unmount()
			this.uploader = null
			this.wrapper.replaceChildren()
			this.renderFile(this.data as UploadedFile)
		})
		label.append(select)
		this.wrapper.append(label)
	}

	save(): PdfData {
		const startPage = startPageOf(this.data)
		const startBookmark = startBookmarkOf(this.data)
		return {
			...super.save(),
			...(startPage > 1 ? { start_page: startPage } : {}),
			...(startBookmark.length ? { start_bookmark: startBookmark } : {}),
		}
	}

	// Editor only: where a PDF opens. "Start at page" moves the preview there, or
	// re-renders the browser's own viewer at the new #page. With LMS's viewer,
	// "or start at bookmark" lists the PDF's bookmarks once it has read them.
	startControls(inline: boolean): HTMLLabelElement[] {
		const pageLabel = document.createElement('label')
		pageLabel.className =
			'mb-2 flex items-center gap-2 text-p-sm text-ink-gray-7'
		pageLabel.append(__('Start at page'))
		const input = document.createElement('input')
		input.type = 'number'
		input.min = '1'
		input.step = '1'
		input.value = String(startPageOf(this.data))
		input.className =
			'h-7 w-20 rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8'
		input.addEventListener('change', () => {
			const page = Math.floor(Number(input.value))
			this.data.start_page = page > 1 ? page : undefined
			// A page typed by hand replaces a chosen bookmark.
			this.data.start_bookmark = undefined
			if (this.bookmarkSelect) this.bookmarkSelect.value = ''
			input.value = String(startPageOf(this.data))
			if (this.viewer) this.viewer.goToPage(startPageOf(this.data))
			else if (this.data.file_url) this.renderFile(this.data as UploadedFile)
		})
		pageLabel.append(input)
		this.pageInput = input
		if (!inline) return [pageLabel]

		const bookmarkLabel = document.createElement('label')
		bookmarkLabel.className =
			'mb-2 flex items-center gap-2 text-p-sm text-ink-gray-7'
		bookmarkLabel.append(__('or start at bookmark'))
		const select = document.createElement('select')
		select.className =
			'h-7 max-w-xs rounded border border-outline-gray-2 bg-surface-base px-2 text-p-sm text-ink-gray-8'
		select.disabled = true
		select.append(new Option(__('Reading bookmarks…'), ''))
		select.addEventListener('change', () => {
			const bookmark = this.bookmarks[Number(select.value)]
			if (!select.value || !bookmark) {
				this.data.start_bookmark = undefined
				return
			}
			this.data.start_bookmark = bookmark.path
			this.data.start_page =
				bookmark.page && bookmark.page > 1 ? bookmark.page : undefined
			input.value = String(startPageOf(this.data))
			this.viewer?.goToPage(bookmark.page || 1)
		})
		bookmarkLabel.append(select)
		this.bookmarkSelect = select
		return [pageLabel, bookmarkLabel]
	}

	// The key the viewer remembers the last page under, in the lesson editor
	// only: the edited lesson's and the PDF's. Students' lesson pages, and a
	// lesson not saved yet, remember nothing.
	positionKey(fileUrl: string): string {
		const lesson = this.config.docname
		return !this.readOnly && typeof lesson === 'string' && lesson
			? `${lesson}:${fileUrl}`
			: ''
	}

	// Fills "or start at bookmark" from the bookmarks the viewer read; hides it
	// for a PDF without any.
	fillBookmarks(items: PdfBookmark[]): void {
		const select = this.bookmarkSelect
		if (!select) return
		this.bookmarks = items.filter((item) => item.page)
		if (!this.bookmarks.length) {
			select.closest('label')?.remove()
			this.bookmarkSelect = null
			return
		}
		const chosen = startBookmarkOf(this.data)
		select.replaceChildren(new Option(__('None'), ''))
		this.bookmarks.forEach((item, index) => {
			// Indented by level, with the page it starts on.
			const label = `${' '.repeat(item.depth)}${item.title} (${item.page})`
			select.append(
				new Option(label, String(index), false, samePath(item.path, chosen))
			)
		})
		select.disabled = false
	}

	destroy(): void {
		super.destroy()
		this.viewer = null
		this.pageInput = null
		this.bookmarkSelect = null
	}
}
