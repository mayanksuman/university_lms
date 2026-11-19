// A PDF Upload block can open at a chosen page ("Start at page").
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'

const viewer = vi.hoisted(() => ({
	inlineEverywhere: false, // what usesWebkitPdfViewer() answers
	startPages: [] as number[], // startPage each PdfViewer mounted with
	startBookmarks: [] as unknown[], // startBookmark each PdfViewer mounted with
	positionKeys: [] as string[], // positionKey each PdfViewer mounted with
	onOutline: null as null | ((items: unknown[]) => void), // the editor's callback
	goToPage: vi.fn(),
}))

vi.mock('@/utils/pdfViewer', () => ({
	usesWebkitPdfViewer: () => viewer.inlineEverywhere,
}))
vi.mock('@/translation', () => ({ default: { install: () => {} } }))
vi.mock('@/components/PdfViewer.vue', () => ({
	default: defineComponent({
		props: {
			file: String,
			startPage: Number,
			startBookmark: Array,
			onOutline: Function,
			positionKey: String,
		},
		setup(props, { expose }) {
			viewer.positionKeys.push(props.positionKey as string)
			viewer.startPages.push(props.startPage as number)
			viewer.startBookmarks.push(props.startBookmark)
			viewer.onOutline = (props.onOutline as typeof viewer.onOutline) ?? null
			expose({ goToPage: viewer.goToPage })
			return () => h('div', { class: 'pdf-block' })
		},
	}),
}))
vi.mock('@/components/QuizBlock.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))
vi.mock('@/components/Quiz.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))
vi.mock('@/components/Modals/QuizInVideo.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} } }),
}))
vi.mock('@/utils/dialogs', () => ({ createDialog: vi.fn() }))
vi.mock('frappe-ui', () => {
	const passthrough = defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('div', slots.default?.()),
	})
	return {
		Button: passthrough,
		Dialog: passthrough,
		Dropdown: passthrough,
		call: vi.fn(),
		createResource: vi.fn(() => ({})),
	}
})

import { PdfUpload as Upload } from '@/utils/pdfUpload'

const pdf = (extra: Record<string, unknown> = {}) => ({
	file_url: '/files/deck.pdf',
	file_type: 'PDF',
	...extra,
})

const render = (
	data: Record<string, unknown>,
	{ readOnly = true, inline = true, docname = '' } = {}
) => {
	const tool = new Upload({
		data,
		readOnly,
		config: { getContext: () => ({ inlinePdf: inline, docname }) },
	})
	const wrapper = tool.render()
	document.body.append(wrapper)
	return { tool, wrapper }
}

afterEach(() => {
	document.body.replaceChildren()
	viewer.startPages = []
	viewer.startBookmarks = []
	viewer.positionKeys = []
	viewer.onOutline = null
	viewer.goToPage.mockClear()
	viewer.inlineEverywhere = false
})

describe('PDF Upload block: start page', () => {
	it('opens LMS’s viewer at the stored page', () => {
		render(pdf({ start_page: 12 }))
		expect(viewer.startPages).toEqual([12])
	})

	it('opens the browser’s own viewer at #page=N', () => {
		const { wrapper } = render(pdf({ start_page: 12 }), { inline: false })
		expect(wrapper.querySelector('iframe')!.getAttribute('src')).toBe(
			'/files/deck.pdf#page=12'
		)
	})

	it('starts at page 1 when nothing (or nonsense) is stored', () => {
		for (const start_page of [undefined, 0, -3, 'abc']) {
			viewer.startPages = []
			const { wrapper } = render(pdf({ start_page }))
			expect(viewer.startPages).toEqual([1])
			const frame = render(pdf({ start_page }), { inline: false }).wrapper
			expect(frame.querySelector('iframe')!.getAttribute('src')).toBe(
				'/files/deck.pdf'
			)
			wrapper.remove()
		}
	})

	it('shows no field on the lesson page', () => {
		const { wrapper } = render(pdf({ start_page: 12 }))
		expect(wrapper.querySelector('input')).toBeNull()
	})

	it('lets the editor set the page, moving the preview and saving it', () => {
		const { tool, wrapper } = render(pdf({ start_page: 12 }), {
			readOnly: false,
		})
		const input = wrapper.querySelector('input') as HTMLInputElement
		expect(input.value).toBe('12')
		expect(wrapper.querySelector('label')!.textContent).toContain(
			'Start at page'
		)

		input.value = '5'
		input.dispatchEvent(new Event('change'))
		expect(viewer.goToPage).toHaveBeenCalledWith(5)
		expect(tool.save().start_page).toBe(5)

		input.value = '1'
		input.dispatchEvent(new Event('change'))
		expect(tool.save()).not.toHaveProperty('start_page')
	})

	it('re-renders the browser’s own viewer at the new page in the editor', () => {
		const { wrapper } = render(pdf(), { readOnly: false, inline: false })
		const input = wrapper.querySelector('input') as HTMLInputElement
		input.value = '7'
		input.dispatchEvent(new Event('change'))
		expect(wrapper.querySelector('iframe')!.getAttribute('src')).toBe(
			'/files/deck.pdf#page=7'
		)
	})
})

const BOOKMARKS = [
	{ title: 'Module 1', page: 2, depth: 0, path: ['Module 1'] },
	{
		title: 'Introduction',
		page: 3,
		depth: 1,
		path: ['Module 1', 'Introduction'],
	},
	{ title: 'Module 2', page: 39, depth: 0, path: ['Module 2'] },
	{
		title: 'Autoencoders',
		page: 45,
		depth: 1,
		path: ['Module 2', 'Autoencoders'],
	},
]

describe('PDF Upload block: start bookmark', () => {
	it('passes the stored bookmark to LMS\u2019s viewer', () => {
		render(
			pdf({ start_bookmark: ['Module 2', 'Autoencoders'], start_page: 45 })
		)
		expect(viewer.startBookmarks).toEqual([['Module 2', 'Autoencoders']])
		expect(viewer.onOutline).toBeNull() // the lesson page lists nothing
	})

	it('lists the PDF\u2019s bookmarks in the editor once read, with the stored one chosen', () => {
		const { wrapper } = render(
			pdf({ start_bookmark: ['Module 2', 'Autoencoders'] }),
			{
				readOnly: false,
			}
		)
		const select = wrapper.querySelector('select') as HTMLSelectElement
		expect(select.disabled).toBe(true)
		viewer.onOutline!(BOOKMARKS)
		expect(select.disabled).toBe(false)
		expect([...select.options].map((o) => o.text)).toEqual([
			'None',
			'Module 1 (2)',
			'\u2003Introduction (3)',
			'Module 2 (39)',
			'\u2003Autoencoders (45)',
		])
		expect(select.selectedOptions[0].text).toContain('Autoencoders')
	})

	it('choosing a bookmark saves it with its page and moves the preview', () => {
		const { tool, wrapper } = render(pdf(), { readOnly: false })
		viewer.onOutline!(BOOKMARKS)
		const select = wrapper.querySelector('select') as HTMLSelectElement
		select.value = '3'
		select.dispatchEvent(new Event('change'))
		expect(tool.save()).toMatchObject({
			start_bookmark: ['Module 2', 'Autoencoders'],
			start_page: 45,
		})
		expect((wrapper.querySelector('input') as HTMLInputElement).value).toBe(
			'45'
		)
		expect(viewer.goToPage).toHaveBeenCalledWith(45)
	})

	it('typing a page replaces the chosen bookmark', () => {
		const { tool, wrapper } = render(
			pdf({ start_bookmark: ['Module 1'], start_page: 2 }),
			{
				readOnly: false,
			}
		)
		viewer.onOutline!(BOOKMARKS)
		const input = wrapper.querySelector('input') as HTMLInputElement
		input.value = '7'
		input.dispatchEvent(new Event('change'))
		expect(tool.save()).not.toHaveProperty('start_bookmark')
		expect(tool.save().start_page).toBe(7)
		expect((wrapper.querySelector('select') as HTMLSelectElement).value).toBe(
			''
		)
	})

	it('hides the bookmark list for a PDF without bookmarks', () => {
		const { wrapper } = render(pdf(), { readOnly: false })
		viewer.onOutline!([])
		expect(wrapper.querySelector('select')).toBeNull()
		expect(wrapper.querySelector('input')).not.toBeNull()
	})

	it('offers no bookmark list with the browser\u2019s own viewer, which can\u2019t read them', () => {
		const { wrapper } = render(
			pdf({ start_bookmark: ['Module 1'], start_page: 2 }),
			{
				readOnly: false,
				inline: false,
			}
		)
		expect(wrapper.querySelector('select')).toBeNull()
		expect(wrapper.querySelector('iframe')!.getAttribute('src')).toBe(
			'/files/deck.pdf#page=2'
		)
	})
})

describe('PDF Upload block: remembered position (lesson editor only)', () => {
	it('gives the editor\u2019s viewer a key per lesson and PDF', () => {
		render(pdf(), { readOnly: false, docname: 'lesson-7' })
		expect(viewer.positionKeys).toEqual(['lesson-7:/files/deck.pdf'])
	})

	it('remembers nothing on students\u2019 lesson pages, or for an unsaved lesson', () => {
		render(pdf(), { readOnly: true, docname: 'lesson-7' })
		render(pdf(), { readOnly: false })
		expect(viewer.positionKeys).toEqual(['', ''])
	})
})
