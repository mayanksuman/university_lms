import {
	afterAll,
	afterEach,
	beforeEach,
	describe,
	expect,
	it,
	vi,
} from 'vitest'
import { config, flushPromises, mount } from '@vue/test-utils'
import { translate } from './helpers/translate'

config.global.mocks.__ = translate

// PdfViewer's labels go through __(), which the app installs globally.
const TRANSLATE = { mocks: { __: translate } }

// `new pdfjsLib.PDFWorker({ port })` reaches the REAL pdf.js class here even
// though `getDocument` is mocked, so pdf.js spins up its in-process fallback
// worker and rejects "Worker was terminated" when the port is torn down. That
// rejection is unobservable from our code and would fail the whole run despite
// every assertion passing. Absorb only that one message, and fail loudly on
// anything else so this cannot hide a real defect.
const EXPECTED_TEARDOWN_REJECTION = 'Worker was terminated'
const unexpectedRejections: string[] = []
const onRejection = (reason: unknown) => {
	const message = (reason as Error)?.message
	if (message !== EXPECTED_TEARDOWN_REJECTION) {
		unexpectedRejections.push(String(message ?? reason))
	}
}
process.on('unhandledRejection', onRejection)
afterAll(() => {
	process.off('unhandledRejection', onRejection)
	expect(unexpectedRejections).toEqual([])
})

// pdf.js can't be imported in vitest+jsdom (ReferenceError: DOMMatrix), and it
// needs no real rendering to test the lifecycle, so mock it. A shared `state`
// lets each test steer getDocument to resolve or reject.
const state = vi.hoisted(() => ({
	shouldReject: false,
	destroy: vi.fn(),
	cancel: vi.fn(),
	workerPort: null as unknown,
	// The PDFWorker PdfViewer owns itself, plus the loading task it cancels.
	pdfWorkerDestroy: vi.fn(),
	taskDestroy: vi.fn(),
	pdfWorkers: 0,
	// Link annotations every mocked page returns (PDF space, 600 × 800 page).
	annotations: [] as unknown[],
	outline: [] as unknown[],
	pageTexts: {} as Record<number, string>,
	textReads: [] as number[],
	// Annotation editor storage backing the mocked pdfDocument. Tests observe
	// hydration via setValue calls, and serialisation through this.map.
	storageSet: vi.fn(),
	storageMap: new Map<string, unknown>(),
	saveDocument: vi.fn(async () => new Uint8Array([0x25, 0x50, 0x44, 0x46])), // "%PDF"
	pageCleanup: vi.fn((_n: number) => true),
	// A page's size, if not 600x800, and a hold on every page after the first.
	pageSizes: {} as Record<number, [number, number]>,
	laterPages: null as Promise<void> | null,
	renderDone: null as Promise<void> | null, // a hold on every render
	docCleanup: vi.fn(async () => {}),
	// EventBus listeners registered on the current instance, so tests can
	// dispatch state changes that PdfViewer responds to.
	busListeners: new Map<string, Set<(e: unknown) => void>>(),
	// Captures the arguments passed to new AnnotationEditorUIManager(...).
	uiManagerArgs: [] as unknown[],
	uiManagerUpdateMode: vi.fn(),
	uiManagerUpdateParams: vi.fn(),
	editorLayersBuilt: [] as number[], // updateParams calls made before each layer
	editorLayerTextDivs: [] as (HTMLElement | null)[],
	deserialized: [] as unknown[], // saved annotations rebuilt as editors
	shown: [] as unknown[],
	uiManager: null as any, // the viewer's own
	selected: null as unknown, // the UIManager's selected editor
	uiManagerUndo: vi.fn(),
	uiManagerRedo: vi.fn(),
	uiManagerDestroy: vi.fn(),
	uiManagerOnScaleChanging: vi.fn(),
}))

// A text box as pdf.js rebuilds one, on an unrotated 600x800pt page: placed as
// a paste, off where it was saved, with pdf.js's 2pt padding and its rect maths.
const pastedTextBox = () => ({
	editorType: 'freetext',
	constructor: { _internalPadding: 2 },
	parentScale: 1,
	pageDimensions: [600, 800],
	pageTranslation: [0, 0],
	x: 0.5,
	y: 0.5,
	width: 0.1,
	height: 0.05,
	getRect(tx: number, ty: number) {
		const [x, y, w, h] = [this.x * 600, this.y * 800, this.width * 600, this.height * 800]
		return [x + tx, 800 - y - ty - h, x + tx + w, 800 - y - ty]
	},
	getRectInCurrentCoords(rect: number[], pageHeight: number) {
		return [rect[0], pageHeight - rect[3], rect[2] - rect[0], rect[3] - rect[1]]
	},
	fixAndSetPosition: vi.fn(),
})

const makePdf = () => ({
	numPages: 3,
	destroy: state.destroy,
	cleanup: state.docCleanup,
	getPage: vi.fn(async (_n: number) => {
		if (_n > 1) await state.laterPages
		const [w, h] = state.pageSizes[_n] ?? [600, 800]
		return {
			cleanup: () => state.pageCleanup(_n),
			getViewport: (opts: { scale: number; dontFlip?: boolean }) => ({
				scale: opts?.scale ?? 1,
				width: w * (opts?.scale ?? 1),
				height: h * (opts?.scale ?? 1),
				clone(o: { scale: number }) {
					return { ...this, scale: o.scale, width: w * o.scale, height: h * o.scale }
				},
				// PDF space has its origin at the bottom left; the viewport's is top left.
				convertToViewportRectangle: ([x1, y1, x2, y2]: number[]) => [
					x1,
					800 - y1,
					x2,
					800 - y2,
				],
			}),
			render: () => ({
				promise: state.renderDone ?? Promise.resolve(),
				cancel: state.cancel,
			}),
			getAnnotations: async () => state.annotations,
			streamTextContent: () => ({}),
			getTextContent: async () => {
				state.textReads.push(_n)
				return { items: [{ str: state.pageTexts[_n] ?? '' }] }
			},
		}
	}),
	// Every named destination points at the third page.
	getDestination: vi.fn(async () => [{ num: 9, gen: 0 }, { name: 'Fit' }]),
	getOutline: async () => state.outline,
	getPageIndex: vi.fn(async () => 2),
	// Minimal annotationStorage: PdfViewer calls setValue (hydration) and reads
	// serializable (autosave). A spy lets the hydration test observe each entry;
	// map is the source of truth for serialisation.
	annotationStorage: {
		setValue: vi.fn((key: string, value: unknown) => {
			state.storageSet(key, value)
			state.storageMap.set(key, value)
		}),
		get serializable() {
			return { map: state.storageMap }
		},
		getRawValue: vi.fn((key: string) => state.storageMap.get(key)),
		remove: vi.fn((key: string) => state.storageMap.delete(key)),
	},
	saveDocument: state.saveDocument,
})

const AnnotationEditorType = {
	DISABLE: -1,
	NONE: 0,
	FREETEXT: 3,
	HIGHLIGHT: 9,
	STAMP: 13,
	INK: 15,
}

const AnnotationEditorParamsType = {
	INK_COLOR: 11,
	INK_THICKNESS: 12,
	INK_OPACITY: 13,
	HIGHLIGHT_COLOR: 31,
	HIGHLIGHT_DEFAULT_COLOR: 32,
	FREETEXT_COLOR: 1,
	FREETEXT_SIZE: 2,
	FREETEXT_OPACITY: 3,
}

vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => ({
	getDocument: vi.fn(() => ({
		promise: state.shouldReject
			? Promise.reject(new Error('boom'))
			: Promise.resolve(makePdf()),
		destroy: state.taskDestroy,
	})),
	// PdfViewer wraps the shared port in its own PDFWorker and passes it to
	// getDocument, so no loading task can destroy the port other viewers share.
	PDFWorker: class {
		destroy = state.pdfWorkerDestroy
		constructor() {
			state.pdfWorkers++
		}
	},
	GlobalWorkerOptions: {
		set workerPort(v: unknown) {
			state.workerPort = v
		},
		get workerPort() {
			return state.workerPort
		},
	},
	AnnotationEditorType,
	AnnotationEditorParamsType,
	PixelsPerInch: { PDF_TO_CSS_UNITS: 96 / 72 },
	// A spying UIManager captures the constructor args so we can check pdf.js's
	// own invocation shape doesn't regress, and exposes update methods as spies.
	AnnotationEditorUIManager: class {
		constructor(...args: unknown[]) {
			state.uiManagerArgs = args
			state.uiManager = this
		}
		updateMode = state.uiManagerUpdateMode
		updateParams = state.uiManagerUpdateParams
		undo = state.uiManagerUndo
		redo = state.uiManagerRedo
		destroy = state.uiManagerDestroy
		onScaleChanging = state.uiManagerOnScaleChanging
		commands: unknown[] = []
		addCommands(command: unknown) {
			this.commands.push(command)
			state.busListeners
				.get('annotationeditorstateschanged')
				?.forEach((cb) =>
					cb({ details: { hasSomethingToUndo: true, hasSomethingToRedo: false } }),
				)
		}
		registerEditorTypes() {}
		addLayer() {}
		removeLayer() {}
		getEditors = () => []
		isSelected = () => false
		unselectAll() {}
		commitOrRemove() {}
		get firstSelectedEditor() {
			return state.selected
		}
	},
	AnnotationEditorLayer: class {
		div: HTMLElement
		shownHere = 0
		constructor(opts: { div: HTMLElement; textLayer: { div: HTMLElement } | null }) {
			this.div = opts.div
			this.div.hidden = true // pdf.js hides a layer built empty
			state.editorLayerTextDivs.push(opts.textLayer?.div ?? null)
			// pdf.js registers its editor types here: only then do params apply.
			state.editorLayersBuilt.push(
				state.uiManagerUpdateParams.mock.calls.length,
			)
		}
		render = vi.fn()
		update = vi.fn()
		destroy = vi.fn()
		deserialize = vi.fn(async (data: { annotationType?: number; rect?: number[] }) => {
			state.deserialized.push(data)
			return data.annotationType === 3 && data.rect ? pastedTextBox() : { data }
		})
		addOrRebuild = vi.fn((editor: unknown) => {
			state.shown.push(editor)
			this.shownHere++
			this.addUndoableEditor()
		})
		// As pdf.js does for a stroke or highlight it adds: now there's an undo.
		addUndoableEditor() {
			state.busListeners
				.get('annotationeditorstateschanged')
				?.forEach((cb) =>
					cb({ details: { hasSomethingToUndo: true, hasSomethingToRedo: false } }),
				)
		}
		get isEmpty() {
			return this.shownHere === 0
		}
	},
	TextLayer: class {
		constructor(_opts: unknown) {}
		render = vi.fn(async () => {})
		update = vi.fn()
		cancel = vi.fn()
	},
	DrawLayer: class {
		constructor(_opts: unknown) {}
		setParent = vi.fn()
		destroy = vi.fn()
	},
}))

// EventBus lives in the web module. Give tests a hook to dispatch events the
// component listens to.
vi.mock('pdfjs-dist/legacy/web/pdf_viewer.mjs', () => ({
	EventBus: class {
		on(event: string, cb: (e: unknown) => void) {
			if (!state.busListeners.has(event)) state.busListeners.set(event, new Set())
			state.busListeners.get(event)!.add(cb)
		}
		off(event: string, cb: (e: unknown) => void) {
			state.busListeners.get(event)?.delete(cb)
		}
		dispatch(event: string, payload: unknown) {
			state.busListeners.get(event)?.forEach((cb) => cb(payload))
		}
	},
}))

// pdf.js's editor stylesheet; jsdom doesn't parse real CSS, so an empty mock
// keeps the import from touching the filesystem.
vi.mock('pdfjs-dist/web/pdf_viewer.css', () => ({}))

// Worker creation is mocked at its module boundary (Vite's worker transform
// can't run pdf.js's worker in jsdom). Count creations + terminations to prove
// the shared, ref-counted worker lifecycle.
const terminate = vi.fn()
const createPdfWorker = vi.hoisted(() => vi.fn())
vi.mock('@/utils/pdfWorker', () => ({ createPdfWorker }))

// frappe-ui's call, which a course package's PDF uses for its link index.
const frappeCall = vi.hoisted(() => vi.fn(async (..._args: unknown[]): Promise<unknown> => []))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	call: frappeCall,
}))

beforeEach(() => {
	// jsdom's rAF fires on a ~16ms timer, so `nextFrame()` outlives
	// flushPromises() and load() is still mid-flight when a test ends. Running
	// the callback synchronously lets load() finish inside the test instead of
	// leaving pdf.js work pending across teardown (which surfaces as an
	// unhandled "Worker was terminated" rejection and fails the whole run).
	// No frame id is left pending: return undefined, as the viewer's
	// `rafId != null` guard would read a 0 as a frame still to come.
	vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
		cb(0)
		return undefined as unknown as number
	})
	vi.stubGlobal('cancelAnimationFrame', () => {})
	state.shouldReject = false
	state.destroy.mockClear()
	state.cancel.mockClear()
	state.workerPort = null
	state.pdfWorkerDestroy.mockClear()
	state.taskDestroy.mockClear()
	state.pdfWorkers = 0
	state.annotations = []
	state.outline = []
	state.pageTexts = {}
	state.textReads = []
	state.storageSet.mockClear()
	state.storageMap.clear()
	state.saveDocument.mockClear()
	state.pageCleanup.mockClear()
	state.docCleanup.mockReset()
	state.pageSizes = {}
	state.laterPages = null
	state.renderDone = null
	state.busListeners.clear()
	state.uiManagerArgs = []
	state.uiManagerUpdateMode.mockClear()
	state.uiManagerUpdateParams.mockClear()
	state.editorLayersBuilt = []
	state.editorLayerTextDivs = []
	state.deserialized = []
	state.shown = []
	state.selected = null
	state.uiManagerUndo.mockClear()
	state.uiManagerRedo.mockClear()
	state.uiManagerDestroy.mockClear()
	state.uiManagerOnScaleChanging.mockClear()
	terminate.mockClear()
	createPdfWorker.mockReset()
	createPdfWorker.mockImplementation(() => ({
		terminate,
		postMessage: vi.fn(),
	}))
})
afterEach(() => {
	vi.resetModules()
})

async function mountPdf(props: Record<string, unknown> = {}) {
	const { default: PdfViewer } = await import('@/components/PdfViewer.vue')
	const wrapper = mount(PdfViewer, {
		// The signed-in user, as the app provides it: a comment's author.
		global: { ...TRANSLATE, provide: { $user: { data: { full_name: 'Ada Grader' } } } },
		props: { file: '/files/x.pdf', ...props },
	})
	await flushPromises()
	await flushPromises()
	return wrapper
}

// jsdom lays nothing out, so the viewer's "most visible page" check would see
// every page at 0x0. Stack pages 100px apart in a 100px-tall scroller instead.
async function withPageLayout(run: () => Promise<void>) {
	const page = 100
	const offsetTop = vi
		.spyOn(HTMLElement.prototype, 'offsetTop', 'get')
		.mockImplementation(function (this: HTMLElement) {
			const pages = [...(this.parentElement?.querySelectorAll('.pdf-page') ?? [])]
			return this.classList.contains('pdf-page') ? 12 + pages.indexOf(this) * page : 0
		})
	const rect = vi
		.spyOn(Element.prototype, 'getBoundingClientRect')
		.mockImplementation(function (this: Element) {
			const scroller = this.closest('.pdf-scroll') as HTMLElement | null
			if (this.classList.contains('pdf-scroll')) return { top: 0, bottom: page } as DOMRect
			if (!this.classList.contains('pdf-page') || !scroller) return { top: 0, bottom: 0 } as DOMRect
			const top = (this as HTMLElement).offsetTop - scroller.scrollTop
			return { top, bottom: top + page } as DOMRect
		})
	try {
		await run()
	} finally {
		offsetTop.mockRestore()
		rect.mockRestore()
	}
}

// Like withPageLayout, but pages take their styled height (so a zoom moves them)
// in a 400px-tall, 324px-wide scroller, 12px apart.
async function withScaledLayout(run: () => Promise<void>) {
	const height = (el: Element) => parseFloat((el as HTMLElement).style.height) || 0
	const offsetTop = vi
		.spyOn(HTMLElement.prototype, 'offsetTop', 'get')
		.mockImplementation(function (this: HTMLElement) {
			if (!this.classList.contains('pdf-page')) return 0
			const pages = [...(this.parentElement?.querySelectorAll('.pdf-page') ?? [])]
			let top = 12
			for (const p of pages.slice(0, pages.indexOf(this))) top += height(p) + 12
			return top
		})
	const clientWidth = vi
		.spyOn(HTMLElement.prototype, 'clientWidth', 'get')
		.mockImplementation(function (this: HTMLElement) {
			return this.classList.contains('pdf-scroll') ? 324 : 0
		})
	const rect = vi
		.spyOn(Element.prototype, 'getBoundingClientRect')
		.mockImplementation(function (this: Element) {
			const scroller = this.closest('.pdf-scroll') as HTMLElement | null
			if (this.classList.contains('pdf-scroll'))
				return { top: 0, bottom: 400, height: 400 } as DOMRect
			if (!this.classList.contains('pdf-page') || !scroller) return { top: 0, bottom: 0 } as DOMRect
			const top = (this as HTMLElement).offsetTop - scroller.scrollTop
			return { top, bottom: top + height(this) } as DOMRect
		})
	try {
		await run()
	} finally {
		offsetTop.mockRestore()
		clientWidth.mockRestore()
		rect.mockRestore()
	}
}

describe('PdfViewer', () => {
	it('loads PDFs with eval and PDF scripting turned off', async () => {
		const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs')
		const wrapper = await mountPdf()
		expect(pdfjs.getDocument).toHaveBeenCalledWith(
			expect.objectContaining({ isEvalSupported: false, enableScripting: false })
		)
		wrapper.unmount()
	})

	it('opens at its start page once the document has loaded', async () => {
		await withPageLayout(async () => {
			const wrapper = await mountPdf({ startPage: 3 })
			expect(wrapper.text()).toContain('3 / 3')
			wrapper.unmount()
		})
	})

	it('reopens at the page this reader was last on, before the start bookmark', async () => {
		localStorage.setItem('lms-pdf-page:lesson-1:/files/x.pdf', '2')
		state.outline = [{ title: 'Module 2', dest: 'm2', items: [] }] // resolves to page 3
		try {
			await withPageLayout(async () => {
				const wrapper = await mountPdf({
					positionKey: 'lesson-1:/files/x.pdf',
					startBookmark: ['Module 2'],
					startPage: 3,
				})
				await flushPromises()
				expect(wrapper.text()).toContain('2 / 3')
				wrapper.unmount()
			})
		} finally {
			localStorage.clear()
		}
	})

	it('searches the text of every page and lists the matches', async () => {
		state.pageTexts = { 1: 'Remote sensing', 3: 'GIS and remote SENSING data' }
		await withPageLayout(async () => {
			const wrapper = await mountPdf()
			await wrapper.get('button[aria-label="Search"]').trigger('click')
			await flushPromises()
			// Opening the pane reads every page's text, once, before anything is typed,
			// and goes on when the pane is closed straight away.
			await wrapper.get('button[aria-label="Hide search"]').trigger('click')
			await flushPromises()
			expect(state.textReads).toEqual([1, 2, 3])
			await wrapper.get('button[aria-label="Search"]').trigger('click')
			await wrapper.get('input[type="search"]').setValue('remote  sensing')
			await wrapper.get('form[role="search"]').trigger('submit')
			await flushPromises()
			const hits = wrapper.findAll('.pdf-search-hit')
			expect(hits.map((h) => h.get('mark').text())).toEqual([
				'Remote sensing',
				'remote SENSING',
			])
			expect(wrapper.text()).toContain('2 results')
			await hits[1].trigger('click')
			await flushPromises()
			expect(wrapper.text()).toContain('3 / 3')

			await wrapper.get('input[type="search"]').setValue('lidar')
			await wrapper.get('form[role="search"]').trigger('submit')
			await flushPromises()
			expect(wrapper.find('.pdf-search-hit').exists()).toBe(false)
			expect(wrapper.text()).toContain('No results')
			expect(state.textReads).toEqual([1, 2, 3])
			wrapper.unmount()
		})
	})

	it('remembers the page the reader moves to, and nothing without a key', async () => {
		try {
			await withPageLayout(async () => {
				const remembering = await mountPdf({ positionKey: 'lesson-1:/files/x.pdf' })
				// Opening at page 1 is not a move; a stored position must survive loading.
				expect(localStorage.getItem('lms-pdf-page:lesson-1:/files/x.pdf')).toBeNull()
				;(remembering.vm as unknown as { goToPage: (n: number) => void }).goToPage(3)
				await flushPromises()
				expect(localStorage.getItem('lms-pdf-page:lesson-1:/files/x.pdf')).toBe('3')
				remembering.unmount()

				const editor = await mountPdf()
				;(editor.vm as unknown as { goToPage: (n: number) => void }).goToPage(2)
				await flushPromises()
				expect(Object.keys(localStorage)).toEqual(['lms-pdf-page:lesson-1:/files/x.pdf'])
				editor.unmount()
			})
		} finally {
			localStorage.clear()
		}
	})

	it('opens at its start bookmark, found again by its titles', async () => {
		// Every destination resolves to the third page in this mock.
		state.outline = [
			{ title: 'Module 1', dest: 'm1', items: [] },
			{ title: 'Module 2', dest: 'm2', items: [{ title: 'Autoencoders', dest: 'ae', items: [] }] },
		]
		const reported: unknown[] = []
		await withPageLayout(async () => {
			const wrapper = await mountPdf({
				startBookmark: ['Module 2', 'Autoencoders'],
				onOutline: (items: unknown[]) => reported.push(...items),
			})
			await flushPromises()
			expect(wrapper.text()).toContain('3 / 3')
			wrapper.unmount()
		})
		expect(reported).toContainEqual({
			title: 'Autoencoders',
			page: 3,
			depth: 1,
			path: ['Module 2', 'Autoencoders'],
		})
	})

	it('shows pdf links alongside the editor tools', async () => {
		state.annotations = [
			{ id: 'a1', subtype: 'Link', rect: [0, 700, 120, 780], dest: 'slide:ahp' },
			{ id: 'a2', subtype: 'Link', rect: [300, 100, 420, 140], url: 'https://www.iitj.ac.in' },
			{ id: 'a3', subtype: 'Link', rect: [0, 0, 10, 10], unsafeUrl: 'javascript:alert(1)' },
		]
		const wrapper = await mountPdf()
		// Links load for pages near the viewport, checked on scroll.
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		const first = wrapper.findAll('.pdf-page')[0]
		const links = first.findAll('.pdf-link')
		expect(links).toHaveLength(2) // the javascript: link is dropped

		const web = first.find('a.pdf-link[target="_blank"]')
		expect(web.attributes('href')).toBe('https://www.iitj.ac.in')
		expect(web.attributes('rel')).toContain('noopener')

		const jump = first.find('a.pdf-link[href="#"]')
		expect(jump.attributes('style')).toContain('left: 0%')
		await jump.trigger('click')
		await flushPromises()
		expect(wrapper.text()).toContain('3 / 3')
		wrapper.unmount()
	})

	it("draws a package PDF's file links from the server's link index", async () => {
		const link = (target: string, extra = {}) => ({
			page: 1,
			rect: [0, 700, 100, 780],
			kind: 'link',
			target,
			dest: null,
			exists: true,
			folder: false,
			...extra,
		})
		frappeCall.mockResolvedValueOnce([
			link('code/A.py'),
			link('data/lab1', { folder: true }),
			link('video/scan.mp4', { kind: 'movie' }),
			link('code/missing.py', { exists: false }),
			link('main.pdf', { page: 2 }),
		])
		// pdf.js's own file link is left to the index; a web link stays.
		state.annotations = [
			{ id: 'a1', subtype: 'Link', rect: [0, 0, 50, 50], unsafeUrl: 'code/a.py' },
			{ id: 'a2', subtype: 'Link', rect: [300, 100, 420, 140], url: 'https://example.com' },
		]
		const wrapper = await mountPdf({ file: '/course-package/abc/main.pdf' })
		expect(frappeCall).toHaveBeenCalledWith('lms.lms.course_packages.get_link_index', {
			component: 'abc',
			path: 'main.pdf',
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		const first = wrapper.findAll('.pdf-page')[0]
		expect(first.findAll('.pdf-link').map((l) => l.attributes('title'))).toEqual([
			'Open code/A.py',
			'Open data/lab1',
			'Open video/scan.mp4',
			'This file is not in the package: code/missing.py',
			'https://example.com',
		])
		expect(first.findAll('.pdf-link--movie')).toHaveLength(1)
		wrapper.unmount()
	})

	it('draws pages on a canvas kept in memory, as pdf.js does', async () => {
		const getContext = vi
			.spyOn(HTMLCanvasElement.prototype, 'getContext')
			.mockReturnValue({} as unknown as CanvasRenderingContext2D)
		const wrapper = await mountPdf()
		// jsdom lays nothing out, so every page counts as near the viewport.
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		expect(getContext).toHaveBeenCalledWith('2d', {
			alpha: false,
			willReadFrequently: true,
		})
		wrapper.unmount()
	})

	it('frees a page pdf.js drew once it leaves the screen, but not on a zoom', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		await withScaledLayout(async () => {
			const wrapper = await mountPdf() // 400px pages in a 400px scroller
			const scroller = wrapper.find('.pdf-scroll').element as HTMLElement
			await wrapper.find('.pdf-scroll').trigger('scroll')
			await flushPromises()
			const pageTop = (n: number) =>
				(wrapper.findAll('.pdf-page')[n - 1].element as HTMLElement).offsetTop
			expect(state.pageCleanup).not.toHaveBeenCalled()
			scroller.scrollTop = pageTop(3) // page 1 is now over a screen away
			await wrapper.find('.pdf-scroll').trigger('scroll')
			await flushPromises()
			expect(state.pageCleanup.mock.calls).toEqual([[1]])
			state.pageCleanup.mockClear()
			await wrapper.find('button[aria-label="Zoom in"]').trigger('click')
			await flushPromises()
			expect(state.pageCleanup).not.toHaveBeenCalled() // drawn again at once
			wrapper.unmount()
		})
	})

	it('frees the document\'s caches after 30 seconds without drawing', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		try {
			const wrapper = await mountPdf()
			await wrapper.find('.pdf-scroll').trigger('scroll') // draws the pages
			await flushPromises()
			// pdf.js refuses while a page draws: tried again after another spell.
			state.docCleanup.mockRejectedValueOnce(new Error('Page 1 is rendering'))
			await vi.advanceTimersByTimeAsync(29_000)
			expect(state.docCleanup).not.toHaveBeenCalled()
			await vi.advanceTimersByTimeAsync(1_000)
			expect(state.docCleanup).toHaveBeenCalledTimes(1)
			await vi.advanceTimersByTimeAsync(30_000)
			expect(state.docCleanup).toHaveBeenCalledTimes(2)
			await vi.advanceTimersByTimeAsync(60_000)
			expect(state.docCleanup).toHaveBeenCalledTimes(2) // done: nothing drawn since
			wrapper.unmount()
		} finally {
			vi.useRealTimers()
		}
	})

	it('keeps the current page on screen when zooming in, out and back to fit', async () => {
		await withScaledLayout(async () => {
			// Fit width: 300px of room for a 600x800 page, so scale 0.5 and 400px pages.
			const wrapper = await mountPdf()
			const scroller = wrapper.find('.pdf-scroll').element as HTMLElement
			const pageTop = (n: number) =>
				(wrapper.findAll('.pdf-page')[n - 1].element as HTMLElement).offsetTop
			const click = async (label: string) => {
				await wrapper.find(`button[aria-label="${label}"]`).trigger('click')
				await flushPromises()
			}
			// Halfway down page 2.
			scroller.scrollTop = pageTop(2) + 200
			await wrapper.find('.pdf-scroll').trigger('scroll')
			expect(wrapper.text()).toContain('2 / 3')

			await click('Zoom in') // scale 0.625: 500px pages
			expect(scroller.scrollTop).toBe(pageTop(2) + 250)
			expect(wrapper.text()).toContain('2 / 3')

			await click('Zoom out') // back to scale 0.5
			expect(scroller.scrollTop).toBe(pageTop(2) + 200)
			expect(wrapper.text()).toContain('2 / 3')

			await click('Zoom in')
			await click('Fit width')
			expect(scroller.scrollTop).toBe(pageTop(2) + 200)
			expect(wrapper.text()).toContain('2 / 3')
			wrapper.unmount()
		})
	})

	it('shows a loading state, then renders one placeholder per page', async () => {
		const wrapper = await mountPdf()
		expect(wrapper.findAll('.pdf-page')).toHaveLength(3)
		expect(wrapper.text()).toContain('1 / 3')
		expect(wrapper.find('.pdf-status').exists()).toBe(false)
		wrapper.unmount()
	})

	it('shows the first page before reading every page\'s size', async () => {
		let release = () => {}
		state.laterPages = new Promise<void>((r) => (release = r))
		const wrapper = await mountPdf()
		// Pages 2 and 3 not read yet: sized as the first, and the viewer is up.
		expect(wrapper.find('.pdf-status').exists()).toBe(false)
		const heights = () =>
			wrapper.findAll('.pdf-page').map((p) => (p.element as HTMLElement).style.height)
		expect(new Set(heights()).size).toBe(1)
		release()
		await flushPromises()
		expect(new Set(heights()).size).toBe(1) // all alike: nothing changes
		wrapper.unmount()
	})

	it('opening at a later page, draws and shows nothing until it is there', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		let release = () => {}
		state.laterPages = new Promise<void>((r) => (release = r))
		await withScaledLayout(async () => {
			const wrapper = await mountPdf({ startPage: 3 })
			const scroller = wrapper.find('.pdf-scroll')
			const drawn = () =>
				wrapper
					.findAll('.pdf-page canvas')
					.map((c) => (c.element as HTMLCanvasElement).width > 0)
			// Waiting for the pages' sizes: page 1 would flash by here.
			expect(scroller.classes()).toContain('pdf-scroll--opening')
			expect(wrapper.find('.pdf-status--over').exists()).toBe(true)
			expect(drawn()).toEqual([false, false, false])
			release()
			await flushPromises()
			expect(scroller.classes()).not.toContain('pdf-scroll--opening')
			expect(wrapper.find('.pdf-status--over').exists()).toBe(false)
			expect(wrapper.text()).toContain('3 / 3')
			expect(drawn()).toEqual([false, true, true]) // page 1 never drawn
			// Each canvas shown only once drawn: an opaque one is black till then.
			const shown = wrapper
				.findAll('.pdf-page canvas')
				.map((c) => (c.element as HTMLCanvasElement).style.visibility)
			expect(shown.slice(1)).toEqual(['', ''])
			wrapper.unmount()
		})
	})

	it('keeps a page\'s canvas hidden until pdf.js has painted it', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		let painted = () => {}
		state.renderDone = new Promise<void>((r) => (painted = r))
		const wrapper = await mountPdf()
		const canvas = wrapper.find('.pdf-page canvas').element as HTMLCanvasElement
		expect(canvas.width).toBeGreaterThan(0) // sized, so black till painted
		expect(canvas.style.visibility).toBe('hidden')
		painted()
		await flushPromises()
		expect(canvas.style.visibility).toBe('')
		wrapper.unmount()
	})

	it('gives each page its own size once read, refitting an unzoomed view', async () => {
		state.pageSizes = { 2: [1000, 500] } // a wide page among tall ones
		await withScaledLayout(async () => {
			const wrapper = await mountPdf() // 300px of room in a 324px-wide scroller
			await flushPromises()
			const size = (n: number) => {
				const s = (wrapper.findAll('.pdf-page')[n - 1].element as HTMLElement).style
				return [s.width, s.height]
			}
			// Fitted to the widest page: 300 / 1000.
			expect(size(2)).toEqual(['300px', '150px'])
			expect(size(1)).toEqual(['180px', '240px'])
			wrapper.unmount()
		})
	})

	it('shows an error state with a fallback link when the PDF fails to load', async () => {
		const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
		state.shouldReject = true
		const wrapper = await mountPdf()
		expect(logged).toHaveBeenCalledWith(
			'PdfViewer: failed to load PDF',
			expect.any(Error)
		)
		expect(wrapper.find('.pdf-error').exists()).toBe(true)
		expect(wrapper.find('.pdf-fallback-link').attributes('href')).toBe(
			'/files/x.pdf'
		)
		wrapper.unmount()
	})

	it('destroys the document and terminates the worker on unmount', async () => {
		const wrapper = await mountPdf()
		expect(state.destroy).not.toHaveBeenCalled()
		wrapper.unmount()
		expect(state.destroy).toHaveBeenCalledTimes(1)
		// last holder released -> our PDFWorker destroyed, then the port
		expect(state.pdfWorkerDestroy).toHaveBeenCalledTimes(1)
		expect(terminate).toHaveBeenCalledTimes(1)
		// The pdf.js global is never written, so no viewer can strand a
		// terminated port there for the next one to pick up.
		expect(state.workerPort).toBeNull()
	})

	it('releases the worker even if unmounted before load() finishes', async () => {
		// The ref is taken synchronously at mount, so an unmount that races the
		// in-flight dynamic import must still balance it (no stranded worker).
		const { default: PdfViewer } = await import('@/components/PdfViewer.vue')
		const wrapper = mount(PdfViewer, { global: TRANSLATE, props: { file: '/files/x.pdf' } })
		expect(createPdfWorker).toHaveBeenCalledTimes(1)
		wrapper.unmount() // before any flushPromises -> load() still pending
		expect(terminate).toHaveBeenCalledTimes(1)
		await flushPromises()
		await flushPromises()
		// the late-resolving load() must not re-acquire a worker
		expect(createPdfWorker).toHaveBeenCalledTimes(1)
	})

	it('ref-counts the shared worker across instances', async () => {
		const { default: PdfViewer } = await import('@/components/PdfViewer.vue')
		const a = mount(PdfViewer, { global: TRANSLATE, props: { file: '/files/a.pdf' } })
		const b = mount(PdfViewer, { global: TRANSLATE, props: { file: '/files/b.pdf' } })
		await flushPromises()
		await flushPromises()
		// one worker shared by both
		expect(createPdfWorker).toHaveBeenCalledTimes(1)

		// ...and one PDFWorker wrapping it, owned by the module, not by either
		// loading task, so a's teardown can't strand b on the spinner forever.
		expect(state.pdfWorkers).toBe(1)

		a.unmount()
		expect(terminate).not.toHaveBeenCalled() // b still holds it
		expect(state.pdfWorkerDestroy).not.toHaveBeenCalled()
		b.unmount()
		expect(terminate).toHaveBeenCalledTimes(1) // last holder released
		expect(state.pdfWorkerDestroy).toHaveBeenCalledTimes(1)
	})

	// The bug this pins: via GlobalWorkerOptions.workerPort, pdf.js records the
	// SHARED worker on each document's loading task, so one viewer's
	// pdfDoc.destroy() tears down the port-level message handler its siblings
	// are still listening on. Their load then never resolves *and never
	// rejects*, leaving a permanent "Loading PDF…". Passing `worker` explicitly
	// makes pdf.js skip that ownership assignment.
	it('passes the shared worker explicitly instead of via the pdf.js global', async () => {
		const pdf = await import('pdfjs-dist/legacy/build/pdf.mjs')
		const a = await mountPdf() // fully settled: leaves no pending load()
		const arg = vi.mocked(pdf.getDocument).mock.calls[0][0] as {
			worker?: unknown
		}
		expect(arg.worker).toBeTruthy() // ours, not the loading task's
		expect(state.pdfWorkers).toBe(1)
		expect(state.workerPort).toBeNull() // the global is never written
		a.unmount()
	})

	it('cancels a loading task that has not resolved yet', async () => {
		const { default: PdfViewer } = await import('@/components/PdfViewer.vue')
		const pdf = await import('pdfjs-dist/legacy/build/pdf.mjs')
		// A load still in flight at unmount: pdfDoc is null, so pdfDoc.destroy()
		// is a no-op and only task.destroy() can cancel it. Settled at the end of
		// the test rather than left dangling: a pending load that outlives
		// vi.resetModules() re-imports the REAL pdf.js and leaks a rejection.
		let settle: (v: unknown) => void = () => {}
		vi.mocked(pdf.getDocument).mockReturnValueOnce({
			promise: new Promise((r) => {
				settle = r
			}),
			destroy: state.taskDestroy,
		} as unknown as ReturnType<typeof pdf.getDocument>)
		const wrapper = mount(PdfViewer, { global: TRANSLATE, props: { file: '/files/slow.pdf' } })
		await flushPromises()
		wrapper.unmount()
		expect(state.taskDestroy).toHaveBeenCalledTimes(1)
		settle(makePdf())
		await flushPromises()
	})

	// --- editor and persistence ---

	// With editable=false (a learner's read-only replay) PdfViewer offers no
	// annotation tools and never builds the UIManager. That keeps the learner's
	// `editable=false` path free of edit-mode side effects.
	it('hides every annotation tool when editable is false', async () => {
		const wrapper = await mountPdf({
			editable: false,
			annotationPersistence: 'optional-on',
		})
		expect(wrapper.find('button[aria-label="Pen"]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label="Highlight"]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label="Text"]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label="Autosave on"]').exists()).toBe(
			false
		)
		wrapper.unmount()
	})

	it('builds the UIManager with the expected shape when editable', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		// UIManager args: (container, viewer, altTextManager, eventBus,
		// pdfDocument, pageColors, highlightColors, enableHighlightFloating,
		// enableUpdatedAddImage, enableNewAltText, mlManager, editorUndoBar,
		// supportsPinchToZoom).
		expect(state.uiManagerArgs.length).toBe(13)
		expect(state.uiManagerArgs[2]).toBeNull() // altTextManager
		// highlightColors: a highlight looks its colour's name up in them.
		expect(state.uiManagerArgs[6]).toBe(
			'yellow=#fff066,green=#53ffbc,blue=#80ebff,pink=#ffcbe6',
		)
		expect(state.uiManagerArgs[10]).toBeNull() // mlManager
		expect(state.uiManagerArgs[11]).toBeNull() // editorUndoBar
		// Start in NONE; the laser tool is PdfViewer's default.
		expect(state.uiManagerUpdateMode).toHaveBeenCalledWith(
			AnnotationEditorType.NONE
		)
		wrapper.unmount()
	})

	it('hides the autosave toggle by default', async () => {
		const wrapper = await mountPdf({ editable: true })
		expect(wrapper.find('button[aria-label="Autosave off"]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label="Autosave on"]').exists()).toBe(false)
		wrapper.unmount()
	})

	it('shows the autosave toggle off when persistence is optional-off', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-off',
		})
		expect(wrapper.find('button[aria-label="Autosave off"]').exists()).toBe(true)
		wrapper.unmount()
	})

	it('shows the autosave toggle on when persistence is optional-on', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		expect(wrapper.find('button[aria-label="Autosave on"]').exists()).toBe(true)
		wrapper.unmount()
	})

	it('switches to INK mode on clicking Pen', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		state.uiManagerUpdateMode.mockClear()
		await wrapper.find('button[aria-label="Pen"]').trigger('click')
		expect(state.uiManagerUpdateMode).toHaveBeenCalledWith(
			AnnotationEditorType.INK
		)
		wrapper.unmount()
	})

	it("sets each tool's colour once a page layer can take it, not before", async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const wrapper = await mountPdf({ editable: true })
		// jsdom lays nothing out, so every page counts as near the viewport.
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		expect(state.editorLayersBuilt.length).toBeGreaterThan(0)
		expect(state.editorLayersBuilt[0]).toBe(0) // nothing sent before the first layer
		const sent = state.uiManagerUpdateParams.mock.calls
		expect(sent).toContainEqual([
			AnnotationEditorParamsType.INK_COLOR,
			'#e03131',
		])
		expect(sent).toContainEqual([
			AnnotationEditorParamsType.FREETEXT_COLOR,
			'#e03131',
		])
		expect(sent).toContainEqual([
			AnnotationEditorParamsType.HIGHLIGHT_DEFAULT_COLOR,
			'#fff066',
		])
		wrapper.unmount()
	})

	it("lays a text layer under each page's editor layer, for the highlighter", async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const wrapper = await mountPdf({ editable: true })
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		const textDiv = state.editorLayerTextDivs[0]!
		expect(textDiv.className).toBe('textLayer')
		const pageWrapper = textDiv.parentElement!
		expect(textDiv.nextElementSibling?.className).toBe('annotationEditorLayer')
		// pdf.js sizes the text by it.
		expect(pageWrapper.style.getPropertyValue('--scale-factor')).not.toBe('')
		wrapper.unmount()
	})

	// pdf.js's UIManager announces no mode change (only its full PDFViewer does).
	it('shows a tool\'s colours on hover; a colour starts the tool with it', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const tool = (label: string) =>
			wrapper
				.findAll('.pdf-tool')
				.find((t) => t.find(`button[aria-label="${label}"]`).exists())!
		const pressed = (label: string) =>
			wrapper.find(`button[aria-label="${label}"]`).attributes('aria-pressed')
		const toolbar = () =>
			wrapper
				.findAll('[aria-label="Annotation tools"] button:not(.pdf-swatch)')
				.map((b) => b.attributes('aria-label'))
		const before = toolbar()
		// Hover: the colours, the first marked; nothing starts yet.
		await tool('Highlight').trigger('mouseenter')
		const menu = tool('Highlight').find('.pdf-color-menu')
		expect(menu.findAll('button').map((b) => b.attributes('aria-label'))).toEqual([
			'Yellow',
			'Green',
			'Blue',
			'Pink',
		])
		expect(menu.find('[aria-pressed="true"]').attributes('aria-label')).toBe('Yellow')
		expect(pressed('Highlight')).toBe('false')
		// A colour: the tool starts with it, and the menu goes.
		state.uiManagerUpdateParams.mockClear()
		state.uiManagerUpdateMode.mockClear()
		await menu.find('button[aria-label="Pink"]').trigger('click')
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.HIGHLIGHT_DEFAULT_COLOR,
			'#ffcbe6',
		)
		expect(state.uiManagerUpdateMode).toHaveBeenLastCalledWith(
			AnnotationEditorType.HIGHLIGHT,
		)
		expect(pressed('Highlight')).toBe('true')
		expect(wrapper.find('.pdf-color-menu').exists()).toBe(false)
		expect(toolbar()).toEqual(before) // nothing in the toolbar moves
		// Another tool's colour switches to it.
		await tool('Text').trigger('mouseenter')
		await tool('Text').find('button[aria-label="Blue"]').trigger('click')
		expect(pressed('Text')).toBe('true')
		expect(pressed('Highlight')).toBe('false')
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.FREETEXT_COLOR,
			'#1971c2',
		)
		// The tool itself: its last colour, still marked; a second click puts it away.
		await tool('Highlight').trigger('mouseenter')
		expect(
			tool('Highlight')
				.find('.pdf-color-menu [aria-pressed="true"]')
				.attributes('aria-label'),
		).toBe('Pink')
		await tool('Highlight').trigger('mouseleave')
		expect(wrapper.find('.pdf-color-menu').exists()).toBe(false)
		await wrapper.find('button[aria-label="Pen"]').trigger('click')
		expect(pressed('Pen')).toBe('true')
		await wrapper.find('button[aria-label="Pen"]').trigger('click')
		expect(state.uiManagerUpdateMode).toHaveBeenLastCalledWith(AnnotationEditorType.NONE)
		expect(pressed('Pen')).toBe('false')
		wrapper.unmount()
	})

	// The debounce is 800ms in the component; this wait only has to outlast it.
	const DEBOUNCE_WAIT = 900
	const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

	it('emits a serialised change when autosave is on and the editor fires a state change', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		// Seed the storage so the emission carries a non-empty payload.
		state.storageMap.set('edit-1', {
			annotationType: AnnotationEditorType.INK,
			color: [224, 49, 49],
			paths: [],
		})
		// As pdf.js does with every edit.
		state.uiManager.addCommands({})
		await wait(DEBOUNCE_WAIT)
		const changes = wrapper.emitted('change') ?? []
		expect(changes.length).toBeGreaterThan(0)
		const payload = changes.at(-1)?.[0] as Record<string, unknown>
		expect(payload['edit-1']).toBeTruthy()
		wrapper.unmount()
	})

	it('does not emit changes when autosave is off', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-off',
		})
		state.storageMap.set('edit-1', { color: [0, 0, 0] })
		state.uiManager.addCommands({})
		await wait(DEBOUNCE_WAIT)
		expect(wrapper.emitted('change') ?? []).toEqual([])
		wrapper.unmount()
	})

	// Seeded into the storage, they'd never show, and their keys (editor ids)
	// would keep pdf.js from storing new editors that reuse those ids.
	it('shows saved annotations as editors on their page, once', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const hydration = {
			pdfjs_internal_editor_0: {
				annotationType: AnnotationEditorType.INK,
				pageIndex: 0,
			},
			pdfjs_internal_editor_1: {
				annotationType: AnnotationEditorType.FREETEXT,
				pageIndex: 0,
			},
			// A free highlight: pdf.js rebuilds it from inkLists.
			pdfjs_internal_editor_2: {
				annotationType: AnnotationEditorType.HIGHLIGHT,
				quadPoints: null,
				outlines: { outline: [], points: [[1, 2, 3, 4]] },
				pageIndex: 0,
			},
		}
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
			initialAnnotations: hydration,
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		expect(state.storageSet).not.toHaveBeenCalled()
		expect(state.deserialized.slice(0, 2)).toEqual(
			Object.values(hydration).slice(0, 2),
		)
		expect(state.deserialized[2]).toMatchObject({ inkLists: [[1, 2, 3, 4]] })
		// pdf.js hid the layer as empty; a text box inside it must show.
		expect(
			(wrapper.find('.annotationEditorLayer').element as HTMLElement).hidden,
		).toBe(false)
		expect(state.shown).toHaveLength(3)
		await wrapper.find('.pdf-scroll').trigger('scroll') // the page again: no copies
		await flushPromises()
		expect(state.deserialized).toHaveLength(3)
		wrapper.unmount()
	})

	it('saves only after an edit, and keeps the annotations of pages not opened', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const opened = { annotationType: AnnotationEditorType.INK, pageIndex: 0 }
		const unopened = { annotationType: AnnotationEditorType.INK, pageIndex: 99 }
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
			initialAnnotations: {
				pdfjs_internal_editor_0: opened,
				pdfjs_internal_editor_1: unopened,
			},
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		expect(state.deserialized).toEqual([opened])
		await wait(DEBOUNCE_WAIT)
		expect(wrapper.emitted('change')).toBeUndefined()
		expect(
			wrapper.find('button[aria-label="Undo"]').attributes('disabled'),
		).toBeDefined()

		// A new stroke, under an id the unopened page's annotation was saved with.
		const drawn = { annotationType: AnnotationEditorType.INK, pageIndex: 0, thickness: 3 }
		state.storageMap.set('pdfjs_internal_editor_1', drawn)
		state.uiManager.addCommands({})
		await wait(DEBOUNCE_WAIT)
		const saved = Object.values(
			wrapper.emitted('change')!.at(-1)![0] as Record<string, unknown>,
		)
		expect(saved).toHaveLength(2)
		expect(saved).toEqual(expect.arrayContaining([drawn, unopened]))
		wrapper.unmount()
	})

	it('saves an edit made just before the viewer goes', async () => {
		const wrapper = await mountPdf({ editable: true, annotationPersistence: 'forced' })
		state.storageMap.set('edit-1', { annotationType: AnnotationEditorType.INK })
		state.uiManager.addCommands({})
		wrapper.unmount()
		expect(wrapper.emitted('change')).toEqual([[{ 'edit-1': { annotationType: 15 } }]])
	})

	it('saves while edits keep coming, not only once they pause', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
		try {
			const wrapper = await mountPdf({ editable: true, annotationPersistence: 'forced' })
			for (let i = 0; i < 12; i++) {
				state.uiManager.addCommands({})
				vi.advanceTimersByTime(500)
			}
			expect(wrapper.emitted('change')).toHaveLength(1)
			wrapper.unmount()
		} finally {
			vi.useRealTimers()
		}
	})

	it('tells pdf.js the page in view and the scale it counts in', async () => {
		const pages: unknown[] = []
		await withPageLayout(async () => {
			const wrapper = await mountPdf()
			state.busListeners.set(
				'pagechanging',
				new Set([(e: any) => pages.push(e.pageNumber)]),
			)
			await wrapper.find('button[aria-label="Zoom in"]').trigger('click')
			expect(state.uiManagerOnScaleChanging).toHaveBeenLastCalledWith({
				scale: (1.25 * 72) / 96,
			})
			wrapper.find('.pdf-scroll').element.scrollTop = 212
			await wrapper.find('.pdf-scroll').trigger('scroll')
			expect(pages.at(-1)).toBe(3)
			wrapper.unmount()
		})
	})

	it('shows a reader annotations released after the PDF has loaded', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const wrapper = await mountPdf({ editable: false, initialAnnotations: null })
		const ink = { annotationType: AnnotationEditorType.INK, pageIndex: 0 }
		await wrapper.setProps({ initialAnnotations: { a: ink } })
		await flushPromises()
		await flushPromises()
		expect(state.deserialized).toEqual([ink])
		wrapper.unmount()
	})

	it('sizes text from the slider in the Text tool\'s menu', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const tool = wrapper
			.findAll('.pdf-tool')
			.find((t) => t.find('button[aria-label="Text"]').exists())!
		await tool.trigger('mouseenter')
		const slider = tool.find('input[type="range"][aria-label="Text size"]')
		expect((slider.element as HTMLInputElement).value).toBe('12')
		state.uiManagerUpdateParams.mockClear()
		await slider.setValue('18')
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.FREETEXT_SIZE,
			18,
		)
		expect(state.uiManagerUpdateMode).toHaveBeenLastCalledWith(
			AnnotationEditorType.FREETEXT,
		)
		expect(tool.find('.pdf-size span').text()).toBe('18')
		wrapper.unmount()
	})

	it('sets the pen\'s thickness from the slider in its menu', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const tool = wrapper
			.findAll('.pdf-tool')
			.find((t) => t.find('button[aria-label="Pen"]').exists())!
		await tool.trigger('mouseenter')
		const slider = tool.find('input[type="range"][aria-label="Pen thickness"]')
		expect((slider.element as HTMLInputElement).value).toBe('3')
		state.uiManagerUpdateParams.mockClear()
		await slider.setValue('8')
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.INK_THICKNESS,
			8,
		)
		expect(state.uiManagerUpdateMode).toHaveBeenLastCalledWith(AnnotationEditorType.INK)
		wrapper.unmount()
	})

	it('sets the pen\'s opacity from the slider in its menu, 75% at first', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const tool = wrapper
			.findAll('.pdf-tool')
			.find((t) => t.find('button[aria-label="Pen"]').exists())!
		await tool.trigger('mouseenter')
		const slider = tool.find('input[type="range"][aria-label="Pen opacity"]')
		expect((slider.element as HTMLInputElement).value).toBe('75')
		state.uiManagerUpdateParams.mockClear()
		await slider.setValue('50')
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.INK_OPACITY,
			0.5,
		)
		expect(tool.findAll('.pdf-size span')[1].text()).toBe('50%')
		wrapper.unmount()
	})

	it('gives a selected pen stroke its thickness and opacity, each a slider', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const toolbar = document.createElement('div')
		state.selected = {
			editorType: 'ink',
			propertiesToUpdate: [
				[AnnotationEditorParamsType.INK_THICKNESS, 3],
				[AnnotationEditorParamsType.INK_COLOR, '#e03131'],
				[AnnotationEditorParamsType.INK_OPACITY, 0.8],
			],
			div: toolbar,
			_editToolbar: {
				addColorPicker: (p: { renderButton: () => HTMLElement }) =>
					toolbar.append(p.renderButton()),
			},
		}
		state.busListeners.get('annotationeditorparamschanged')?.forEach((cb) => cb({}))
		const [thickness, opacity] = toolbar.querySelectorAll('.sizePicker')
		const button = (p: Element) => p.querySelector('.sizeValue') as HTMLButtonElement
		expect(button(thickness).textContent).toBe('3')
		expect(button(opacity).textContent).toBe('80%')
		expect(button(opacity).getAttribute('aria-label')).toBe('Pen opacity')
		button(thickness).click()
		button(opacity).click() // one dropdown open at a time
		const open = (p: Element) =>
			!p.querySelector('.dropdown')!.classList.contains('hidden')
		expect([open(thickness), open(opacity)]).toEqual([false, true])
		const slider = opacity.querySelector('input[type="range"]') as HTMLInputElement
		expect(slider.value).toBe('80')
		state.uiManagerUpdateParams.mockClear()
		slider.value = '40'
		slider.dispatchEvent(new Event('input'))
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.INK_OPACITY,
			0.4,
		)
		expect(button(opacity).textContent).toBe('40%')
		wrapper.unmount()
	})

	it('puts a saved text box back where it was saved', async () => {
		const rect = [120, 400, 180, 440]
		const wrapper = await mountPdf({
			editable: true,
			initialAnnotations: {
				pdfjs_internal_editor_0: {
					annotationType: AnnotationEditorType.FREETEXT,
					pageIndex: 0,
					rect,
				},
			},
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		const box = state.shown[0] as ReturnType<typeof pastedTextBox>
		expect(box.fixAndSetPosition).toHaveBeenCalled()
		// Saved again, it gives the same rect: the padding is added back once.
		expect(box.getRect(2, 2).map((v) => +v.toFixed(6))).toEqual(rect)
		wrapper.unmount()
	})

	it('gives a selected pen stroke or text box a toolbar colour picker', async () => {
		const wrapper = await mountPdf({ editable: true })
		await flushPromises()
		const fire = (event: string, payload: unknown = {}) =>
			state.busListeners.get(event)?.forEach((cb) => cb(payload))
		const toolbar = document.createElement('div')
		let picked: { hideDropdown: () => void; destroy: () => void } | null = null
		const editor = {
			editorType: 'freetext',
			propertiesToUpdate: [
				[AnnotationEditorParamsType.FREETEXT_SIZE, 10],
				[AnnotationEditorParamsType.FREETEXT_COLOR, '#e03131'],
			],
			div: toolbar,
			_editToolbar: {
				addColorPicker: (p: { renderButton: () => HTMLElement }) => {
					picked = p as typeof picked
					toolbar.append(p.renderButton())
				},
			},
		}
		state.selected = editor
		fire('annotationeditorparamschanged')
		fire('annotationeditorparamschanged') // once per toolbar
		expect(toolbar.querySelectorAll('.lms-toolbarControls')).toHaveLength(1)
		const picker = toolbar.querySelector('.colorPicker') as HTMLButtonElement
		expect(
			(picker.querySelector('.swatch') as HTMLElement).style.backgroundColor,
		).toBe('rgb(224, 49, 49)')
		const dropdown = picker.querySelector('.dropdown')!
		expect(dropdown.classList.contains('hidden')).toBe(true)
		picker.click()
		expect(dropdown.classList.contains('hidden')).toBe(false)
		picked!.hideDropdown() // pdf.js, hiding the toolbar
		expect(dropdown.classList.contains('hidden')).toBe(true)
		picked!.destroy()
		picker.click()
		state.uiManagerUpdateParams.mockClear()
		;(dropdown.querySelector('[aria-label="Blue"]') as HTMLButtonElement).click()
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.FREETEXT_COLOR,
			'#1971c2',
		)
		expect(dropdown.classList.contains('hidden')).toBe(true)
		// Its size: a number, opening a slider; one dropdown open at a time.
		const size = toolbar.querySelector('.sizeValue') as HTMLButtonElement
		expect(size.textContent).toBe('10')
		const sizeMenu = toolbar.querySelector('.sizePicker .dropdown')!
		picker.click()
		size.click()
		expect(sizeMenu.classList.contains('hidden')).toBe(false)
		expect(dropdown.classList.contains('hidden')).toBe(true)
		const slider = sizeMenu.querySelector('input[type="range"]') as HTMLInputElement
		expect(slider.value).toBe('10')
		state.uiManagerUpdateParams.mockClear()
		slider.value = '14'
		slider.dispatchEvent(new Event('input'))
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.FREETEXT_SIZE,
			14,
		)
		expect(size.textContent).toBe('14')
		picked!.hideDropdown()
		expect(sizeMenu.classList.contains('hidden')).toBe(true)
		// A highlight keeps pdf.js's own picker; its picks reach the UIManager.
		state.selected = {
			...editor,
			editorType: 'highlight',
			div: document.createElement('div'),
		}
		fire('annotationeditorparamschanged')
		fire('switchannotationeditorparams', {
			type: AnnotationEditorParamsType.HIGHLIGHT_COLOR,
			value: '#53ffbc',
		})
		expect(state.uiManagerUpdateParams).toHaveBeenLastCalledWith(
			AnnotationEditorParamsType.HIGHLIGHT_COLOR,
			'#53ffbc',
		)
		wrapper.unmount()
	})

	it('shows a comment\'s author, and makes whoever edits it its author', async () => {
		const bobs = {
			annotationType: 'comment',
			pageIndex: 0,
			x: 0.5,
			y: 0.5,
			text: 'Check units.',
			author: 'Bob',
			date: 1765000000000,
		}
		const reader = await mountPdf({
			editable: false,
			initialAnnotations: { comment_a_0: bobs },
		})
		await reader.find('.pdf-comment-pin').trigger('click')
		expect(reader.find('.pdf-comment-author span').text()).toBe('Bob')
		expect(reader.find('.pdf-comment-author time').attributes('datetime')).toBe(
			new Date(1765000000000).toISOString(),
		)
		reader.unmount()
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
			initialAnnotations: { comment_a_0: bobs },
		})
		await wrapper.find('.pdf-comment-pin').trigger('click')
		// Only spaces added: not a change, so still Bob's, and saved without them.
		await wrapper.find('textarea').setValue('  Check units. \n')
		await wait(DEBOUNCE_WAIT)
		const same = wrapper.emitted('change')!.at(-1)![0] as Record<string, any>
		expect(same.comment_a_0).toMatchObject({ text: 'Check units.', author: 'Bob' })
		expect(same.comment_a_0.date).toBe(bobs.date)
		await wrapper.find('textarea').setValue(' Check units, and label the axes. ')
		await wrapper.findAll('.pdf-comment-action')[1].trigger('click') // Done
		const saved = wrapper.emitted('change')!.at(-1)![0] as Record<string, any>
		expect(saved.comment_a_0.author).toBe('Ada Grader') // the signed-in grader
		expect(saved.comment_a_0.text).toBe('Check units, and label the axes.')
		expect(saved.comment_a_0.date).toBeGreaterThan(Date.now() - 60_000) // and now
		await wrapper.find('.pdf-comment-pin').trigger('click')
		expect(wrapper.find('.pdf-comment-author span').text()).toBe('Ada Grader')
		expect(
			Date.parse(wrapper.find('.pdf-comment-author time').attributes('datetime')!),
		).toBe(saved.comment_a_0.date)
		wrapper.unmount()
	})

	it('adds a comment where the page is clicked, and saves it', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		await wrapper.find('button[aria-label="Comment"]').trigger('click')
		const page = wrapper.find('.pdf-page')
		vi.spyOn(page.element, 'getBoundingClientRect').mockReturnValue({
			left: 0,
			top: 0,
			width: 200,
			height: 400,
		} as DOMRect)
		await page.trigger('click', { clientX: 50, clientY: 100 })
		const pin = wrapper.find('.pdf-comment-pin')
		expect(pin.attributes('style')).toContain('left: 25%')
		expect(pin.attributes('style')).toContain('top: 25%')
		await wrapper.find('textarea').setValue('Label the axes.')
		await wrapper.findAll('.pdf-comment-action')[1].trigger('click') // Done: saved at once
		const saved = wrapper.emitted('change')!.at(-1)![0] as Record<string, any>
		expect(Object.values(saved)).toEqual([
			{
				annotationType: 'comment',
				pageIndex: 0,
				x: 0.25,
				y: 0.25,
				text: 'Label the axes.',
				author: 'Ada Grader',
				date: expect.any(Number),
			},
		])
		await wrapper.find('.pdf-comment-pin').trigger('click')
		await wrapper.findAll('.pdf-comment-action')[0].trigger('click') // Delete
		expect(wrapper.find('.pdf-comment-pin').exists()).toBe(false)
		await wait(DEBOUNCE_WAIT)
		expect(wrapper.emitted('change')!.at(-1)![0]).toEqual({})
		wrapper.unmount()
	})

	it('shows a learner the comments, read-only', async () => {
		const wrapper = await mountPdf({
			editable: false,
			initialAnnotations: {
				comment_a: {
					annotationType: 'comment',
					pageIndex: 0,
					x: 0.5,
					y: 0.5,
					text: 'Good plot.',
				},
			},
		})
		expect(state.storageSet).not.toHaveBeenCalled() // ours, not pdf.js's
		await wrapper.find('.pdf-comment-pin').trigger('click')
		expect(wrapper.find('.pdf-comment-text').text()).toBe('Good plot.')
		expect(wrapper.find('textarea').exists()).toBe(false)
		wrapper.unmount()
	})

	it('shows a reader the saved pen, text and highlights, with no tools', async () => {
		const hydration = {
			'editor-1': { annotationType: AnnotationEditorType.INK, pageIndex: 0 },
		}
		const wrapper = await mountPdf({
			editable: false,
			initialAnnotations: hydration,
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		// pdf.js draws them only as editors: rebuilt, in its idle mode.
		expect(state.deserialized).toEqual([hydration['editor-1']])
		expect(state.uiManagerUpdateMode).toHaveBeenLastCalledWith(AnnotationEditorType.NONE)
		expect(wrapper.find('button[aria-label="Pen"]').exists()).toBe(false)
		expect(wrapper.find('button[aria-label="Undo"]').exists()).toBe(false)
		expect(wrapper.find('.annotationEditorLayer').attributes()).toHaveProperty('inert')
		expect(wrapper.find('button[aria-label="Laser pointer"]').exists()).toBe(true)
		wrapper.unmount()
	})

	it('downloads an annotated copy by calling pdfDoc.saveDocument()', async () => {
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
		})
		// jsdom's createObjectURL and anchor-click are no-ops but don't throw.
		const originalCreate = URL.createObjectURL
		const originalRevoke = URL.revokeObjectURL
		URL.createObjectURL = vi.fn(() => 'blob:fake')
		URL.revokeObjectURL = vi.fn()
		try {
			await wrapper
				.find('button[aria-label="Download annotated copy"]')
				.trigger('click')
			await flushPromises()
			expect(state.saveDocument).toHaveBeenCalledTimes(1)
			expect(URL.createObjectURL).toHaveBeenCalled()
		} finally {
			URL.createObjectURL = originalCreate
			URL.revokeObjectURL = originalRevoke
		}
		wrapper.unmount()
	})

	it('downloads the annotations of pages not opened too', async () => {
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
			{} as unknown as CanvasRenderingContext2D,
		)
		const opened = { annotationType: AnnotationEditorType.INK, pageIndex: 0 }
		const unopened = { annotationType: AnnotationEditorType.INK, pageIndex: 99 }
		const wrapper = await mountPdf({
			editable: true,
			annotationPersistence: 'optional-on',
			initialAnnotations: { a: opened, b: unopened },
		})
		await wrapper.find('.pdf-scroll').trigger('scroll')
		await flushPromises()
		expect(state.deserialized).toEqual([opened])
		let written: [string, unknown][] = []
		state.saveDocument.mockImplementationOnce(async () => {
			written = [...state.storageMap]
			return new Uint8Array()
		})
		const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fake')
		const revoke = vi.spyOn(URL, 'revokeObjectURL').mockReturnValue()
		await wrapper
			.find('button[aria-label="Download annotated copy"]')
			.trigger('click')
		await flushPromises()
		expect(written.map(([, value]) => value)).toEqual([unopened])
		// pdf.js writes only keys with its editors' prefix.
		expect(written[0][0]).toMatch(/^pdfjs_internal_editor_/)
		expect(state.storageMap.size).toBe(0) // lent for the download only
		create.mockRestore()
		revoke.mockRestore()
		wrapper.unmount()
	})
})
