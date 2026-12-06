// An Assignment Kit submission is reviewed file by file: a tree of its files, the open
// file in the viewer its type takes, and the grading column beside them.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const state = vi.hoisted(() => ({
	assignment: null as Record<string, unknown> | null,
	doc: null as Record<string, unknown> | null,
	archive: null as Record<string, unknown> | null,
	closed: false,
	docResource: null as any,
}))

// Renders its props as data attributes, so a test reads what it was given.
const probe = vi.hoisted(() => async (testid: string, props: string[]) => {
	const { defineComponent, h } = await import('vue')
	return {
		default: defineComponent({
			props,
			setup: (p) => () =>
				h('div', {
					'data-testid': testid,
					...Object.fromEntries(
						props.map((k) => [
							`data-${k.toLowerCase()}`,
							String((p as Record<string, unknown>)[k]),
						]),
					),
				}),
		}),
	}
})

const plain = vi.hoisted(() => (tag: string) => {
	// vi.mock factories run before imports; take Vue from the cache.
	const { defineComponent, h } = require('vue')
	return defineComponent({
		setup:
			(_p: unknown, { slots }: any) =>
			() =>
				h(tag, slots.default?.()),
	})
})

vi.mock('frappe-ui', () => ({
	Alert: defineComponent({
		props: ['title'],
		setup:
			(p, { slots }) =>
			() =>
				h('div', { role: 'alert' }, [p.title, slots.default?.()]),
	}),
	Badge: plain('span'),
	KeyboardShortcut: plain('span'),
	Button: plain('button'),
	ErrorMessage: plain('span'),
	FormControl: plain('div'),
	FileUploader: plain('div'),
	Skeleton: plain('div'),
	Tooltip: plain('div'),
	call: vi.fn(),
	toast: { error: vi.fn(), success: vi.fn() },
	createResource: (options: { url: string }) =>
		reactive({
			data:
				options.url === 'lms.lms.archive_review.get_archive_files'
					? state.archive
					: options.url === 'lms.lms.submission_access.get_file_access'
						? { closed: state.closed }
						: state.assignment,
			loading: false,
			error: null,
			reload: vi.fn(),
		}),
	createDocumentResource: () =>
		(state.docResource = reactive({
			doc: state.doc,
			reload: vi.fn(),
			setValue: { submit: vi.fn() },
		})),
}))
vi.mock('@/router', () => ({
	default: { push: vi.fn(), currentRoute: { value: { query: {} } } },
}))
vi.mock('@/utils', () => ({
	validateFile: vi.fn(),
	assignmentVideoExtensions: ['mp4', 'mov'],
}))
vi.mock('@/composables/useGradingLock', () => ({
	useGradingLock: () => ({ locked: false, graderName: null, opensOn: null }),
}))
vi.mock('@/components/AssignmentPdfReview.vue', () =>
	probe('pdf', ['file', 'path', 'canGrade', 'downloadable']),
)
vi.mock('@/components/AudioBlock.vue', () => probe('audio', ['file']))
vi.mock('@/components/CoursePackage/TextFileView.vue', () =>
	probe('text', ['url', 'notebook']),
)
vi.mock('@/components/RubricPreview.vue', () => probe('rubric-preview', []))
vi.mock('@/components/RichTextEditor.vue', () => probe('editor', []))

import ArchiveReview from '@/components/ArchiveReview.vue'
import Assignment from '@/components/Assignment.vue'

const translate = (message: string) =>
	/{\d+}/.test(message)
		? {
				format: (...a: unknown[]) =>
					message.replace(/{(\d+)}/g, (_m, i) => String(a[Number(i)])),
			}
		: message
const global = {
	provide: { $user: { data: { name: 'grader@example.com' } } },
	mocks: { __: translate },
}

const FILES = [
	'report.pdf',
	'code/main.py',
	'code/run.ipynb',
	'media/talk.mp3',
	'media/clip.mp4',
	'media/plot.png',
	'data.bin',
].map((path) => ({ path, size: 10, openable: true }))

const mountReview = async (canGrade = true, archive = {}) => {
	state.archive = {
		files: FILES,
		error: '',
		can_download: canGrade,
		...archive,
	}
	const wrapper = mount(ArchiveReview, {
		props: {
			submission: 'SUB 1',
			assignment: { question: '<p>Q</p>' },
			resource: null,
			canGrade,
			gradingOpen: true,
		},
		global,
	})
	await flushPromises()
	return wrapper
}

const open = async (wrapper: any, name: string) => {
	const button = wrapper
		.findAll('nav button')
		.find((b: any) => b.text() === name)
	await button.trigger('click')
}

describe('ArchiveReview', () => {
	it('opens the first file, a PDF a grader may annotate under its path', async () => {
		const wrapper = await mountReview()
		const pdf = wrapper.get('[data-testid="pdf"]')
		expect(pdf.attributes('data-path')).toBe('report.pdf')
		expect(pdf.attributes('data-file')).toBe(
			'/assignment-archive/SUB%201/report.pdf',
		)
		expect(pdf.attributes('data-cangrade')).toBe('true')
		expect(pdf.attributes('data-downloadable')).toBe('true')
	})

	it('opens a PDF at the root, outside any folder, else the first file', async () => {
		for (const [paths, opened] of [
			[['notes.txt', 'figs/a.pdf', 'report.pdf'], 'report.pdf'],
			[['s2/analysis.py', 's2/report.pdf'], 's2/analysis.py'],
			[['code/a.py', 'docs/x.pdf'], 'code/a.py'],
		] as const) {
			const files = paths.map((path) => ({ path, size: 10, openable: true }))
			const wrapper = await mountReview(true, { files })
			expect(wrapper.find('[aria-current="true"]').text()).toBe(
				opened.split('/').pop(),
			)
		}
	})

	it('shows each file in the viewer its type takes, or offers a download', async () => {
		const wrapper = await mountReview()

		await open(wrapper, 'main.py')
		expect(
			wrapper.get('[data-testid="text"]').attributes('data-notebook'),
		).toBe('false')
		await open(wrapper, 'run.ipynb')
		expect(
			wrapper.get('[data-testid="text"]').attributes('data-notebook'),
		).toBe('true')
		await open(wrapper, 'talk.mp3')
		expect(wrapper.get('[data-testid="audio"]').attributes('data-file')).toBe(
			'/assignment-archive/SUB%201/media/talk.mp3',
		)
		await open(wrapper, 'clip.mp4')
		expect(wrapper.find('video').exists()).toBe(true)
		await open(wrapper, 'plot.png')
		expect(wrapper.find('img').attributes('src')).toBe(
			'/assignment-archive/SUB%201/media/plot.png',
		)
		await open(wrapper, 'data.bin')
		expect(wrapper.text()).toContain('download it to open it')
		expect(wrapper.find('a[download]').attributes('href')).toBe(
			'/assignment-archive/SUB%201/data.bin',
		)
	})

	it('lets a learner view, and download nothing', async () => {
		const files = FILES.map((f) => ({ ...f, openable: f.path !== 'data.bin' }))
		const wrapper = await mountReview(false, { files })
		const pdf = wrapper.get('[data-testid="pdf"]')
		expect(pdf.attributes('data-cangrade')).toBe('false')
		expect(pdf.attributes('data-downloadable')).toBe('false')
		expect(wrapper.find('a[download]').exists()).toBe(false)

		await open(wrapper, 'data.bin')
		expect(wrapper.text()).toContain('This file cannot be shown here.')
		expect(wrapper.text()).not.toContain('download it')
		expect(wrapper.find('a[download]').exists()).toBe(false)
	})

	it('shows a learner nothing once their batch has ended', async () => {
		const wrapper = await mountReview(false, { files: [], closed: true })
		expect(wrapper.find('[data-testid="submission-closed"]').exists()).toBe(
			true,
		)
		expect(wrapper.find('[data-testid="pdf"]').exists()).toBe(false)
	})

	it('folds the file tree away and back', async () => {
		const wrapper = await mountReview()
		const nav = () => wrapper.get('nav').element as HTMLElement
		await wrapper.get('[data-testid="toggle-tree"]').trigger('click')
		expect(nav().style.display).toBe('none')
		expect(
			wrapper.get('[data-testid="archive-review"]').classes(),
		).not.toContain('@2xl:grid-cols-[minmax(0,1fr)_minmax(0,3fr)]')
		await wrapper.get('[data-testid="toggle-tree"]').trigger('click')
		expect(nav().style.display).toBe('')
	})

	it('says why an archive could not be unpacked', async () => {
		state.archive = {
			files: [],
			error: 'x.zip is not a zip, tar or zst archive.',
		}
		const wrapper = mount(ArchiveReview, {
			props: {
				submission: 'SUB-1',
				assignment: {},
				resource: null,
				canGrade: true,
				gradingOpen: true,
			},
			global,
		})
		await flushPromises()
		expect(wrapper.get('[role="alert"]').text()).toContain(
			'is not a zip, tar or zst archive',
		)
	})
})

describe('Assignment with an Assignment Kit submission', () => {
	const mountAssignment = async (
		embedded: boolean,
		attachment: string | null,
		type = 'Assignment Kit',
	) => {
		state.assignment = { title: 'Work', type, question: '<p>Q</p>' }
		state.doc = {
			name: 'SUB-1',
			owner: 'learner@example.com',
			assignment_attachment: attachment,
		}
		state.archive = { files: [], error: '' }
		const wrapper = mount(Assignment, {
			props: { assignmentID: 'ASG-1', submissionName: 'SUB-1', embedded },
			global,
		})
		await flushPromises()
		return wrapper
	}

	it('reviews the saved archive file by file on its own page', async () => {
		const wrapper = await mountAssignment(false, '/private/files/work.zip')
		expect(wrapper.find('[data-testid="archive-review"]').exists()).toBe(true)
	})

	it('folds the grading column away and back', async () => {
		const wrapper = await mountAssignment(false, '/private/files/work.zip')
		const column = () =>
			wrapper.get('[data-testid="submission-column"]').element as HTMLElement
		await wrapper.get('[data-testid="toggle-grading"]').trigger('click')
		expect(column().style.display).toBe('none')
		await wrapper.get('[data-testid="toggle-grading"]').trigger('click')
		expect(column().style.display).toBe('')
	})

	it('keeps the usual layout inside a lesson, or before a file is saved', async () => {
		for (const [embedded, attachment] of [
			[true, '/private/files/work.zip'],
			[false, null],
		] as const) {
			const wrapper = await mountAssignment(embedded, attachment)
			expect(wrapper.find('[data-testid="archive-review"]').exists()).toBe(
				false,
			)
		}
	})

	it("closes a learner's submitted file, of any type, once their batch has ended", async () => {
		// The page copies the file from the doc as it loads.
		const mountWithFile = async () => {
			const wrapper = await mountAssignment(true, null, 'PDF')
			// A load swaps the doc; the page doesn't watch for edits inside it.
			state.docResource.doc = {
				...state.docResource.doc,
				assignment_attachment: '/private/files/answer.pdf',
			}
			await flushPromises()
			return wrapper
		}
		state.closed = true
		const closed = await mountWithFile()
		state.closed = false
		expect(closed.find('[data-testid="submission-closed"]').exists()).toBe(true)
		expect(closed.find('[data-testid="assignment-attachment"]').exists()).toBe(
			false,
		)
		expect(closed.find('[data-testid="pdf"]').exists()).toBe(false)

		const open = await mountWithFile()
		expect(open.find('[data-testid="assignment-attachment"]').exists()).toBe(
			true,
		)
		expect(open.find('[data-testid="pdf"]').exists()).toBe(true)
	})
})
