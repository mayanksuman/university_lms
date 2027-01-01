// An Assignment Kit submission is read file by file: a tree of its files, and the open file
// in the viewer its type takes.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { answers } from './helpers/fakeApi'

// Renders its props as data attributes, so a test reads what it was given.
const probe = vi.hoisted(() => async (testid: string, props: string[]) => {
	const { defineComponent, h } = await import('vue')
	return {
		default: defineComponent({
			props,
			setup: (given: Record<string, unknown>) => () =>
				h('div', {
					'data-testid': testid,
					...Object.fromEntries(
						props.map((k) => [`data-${k.toLowerCase()}`, String(given[k])])
					),
				}),
		}),
	}
})
vi.mock('@/data', () => import('./helpers/fakeApi'))
vi.mock('@/components/AssignmentPdfReview.vue', () =>
	probe('pdf', ['file', 'path', 'canGrade', 'downloadable'])
)
vi.mock('@/components/AudioBlock.vue', () => probe('audio', ['file']))
vi.mock('@/components/CoursePackage/TextFileView.vue', () =>
	probe('text', ['url', 'notebook'])
)
vi.mock('@/components/RubricPreview.vue', () => probe('rubric', []))

import ArchiveReview from '@/components/ArchiveReview.vue'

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
	answers['lms.lms.archive_review.get_archive_files'] = {
		files: FILES,
		error: '',
		can_download: canGrade,
		closed: false,
		...archive,
	}
	const wrapper = mount(ArchiveReview, {
		props: {
			submission: { name: 'SUB 1' },
			assignment: { question: '<p>Q</p>' },
			canGrade,
			gradingOpen: true,
		},
		global: {
			mocks: { __: globalThis.__ },
			directives: { safeHtml: {} },
		},
	})
	await flushPromises()
	return wrapper
}
type Review = Awaited<ReturnType<typeof mountReview>>
const open = (wrapper: Review, name: string) =>
	wrapper
		.findAll('nav button')
		.find((b) => b.text() === name)!
		.trigger('click')

describe('ArchiveReview', () => {
	it('opens a PDF at the root, which a grader annotates under its path', async () => {
		const pdf = (await mountReview()).get('[data-testid="pdf"]')
		expect(pdf.attributes()).toMatchObject({
			'data-path': 'report.pdf',
			'data-file': '/assignment-archive/SUB%201/report.pdf',
			'data-cangrade': 'true',
			'data-downloadable': 'true',
		})
		const files = ['s/analysis.py', 's/report.pdf'].map((path) => ({
			path,
			size: 10,
			openable: true,
		}))
		const nested = await mountReview(true, { files })
		expect(nested.get('[aria-current="true"]').text()).toBe('analysis.py')
	})

	it('shows each file in the viewer its type takes, or offers a download', async () => {
		const wrapper = await mountReview()
		const notebook = () =>
			wrapper.get('[data-testid="text"]').attributes('data-notebook')
		await open(wrapper, 'main.py')
		expect(notebook()).toBe('false')
		await open(wrapper, 'run.ipynb')
		expect(notebook()).toBe('true')
		await open(wrapper, 'talk.mp3')
		expect(wrapper.find('[data-testid="audio"]').exists()).toBe(true)
		await open(wrapper, 'clip.mp4')
		expect(wrapper.find('video').exists()).toBe(true)
		await open(wrapper, 'plot.png')
		expect(wrapper.get('img').attributes('src')).toBe(
			'/assignment-archive/SUB%201/media/plot.png'
		)
		await open(wrapper, 'data.bin')
		expect(wrapper.text()).toContain('download it to open it')
		expect(wrapper.get('a[download]').attributes('href')).toBe(
			'/assignment-archive/SUB%201/data.bin'
		)
	})

	it('lets a learner view, and download nothing', async () => {
		const files = FILES.map((f) => ({ ...f, openable: f.path !== 'data.bin' }))
		const wrapper = await mountReview(false, { files })
		expect(wrapper.get('[data-testid="pdf"]').attributes()).toMatchObject({
			'data-cangrade': 'false',
			'data-downloadable': 'false',
		})
		await open(wrapper, 'data.bin')
		expect(wrapper.text()).toContain('This file cannot be shown here.')
		expect(wrapper.find('a[download]').exists()).toBe(false)
	})

	it('shows nothing once the batch has ended, and says so', async () => {
		const wrapper = await mountReview(false, { files: [], closed: true })
		expect(wrapper.find('[data-testid="submission-closed"]').exists()).toBe(
			true
		)
		expect(wrapper.find('[data-testid="pdf"]').exists()).toBe(false)
	})

	it('folds the file tree, and asks for the grading column to fold', async () => {
		const wrapper = await mountReview()
		await wrapper.get('[data-testid="toggle-tree"]').trigger('click')
		expect((wrapper.get('nav').element as HTMLElement).style.display).toBe(
			'none'
		)
		await wrapper.get('[data-testid="toggle-grading"]').trigger('click')
		expect(wrapper.emitted('update:gradingOpen')).toEqual([[false]])
	})

	it('says why an archive could not be unpacked', async () => {
		const error = 'x.zip is not a zip, tar or zst archive.'
		const wrapper = await mountReview(true, { files: [], error })
		expect(wrapper.text()).toContain(error)
	})
})
