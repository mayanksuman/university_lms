import { describe, expect, it } from 'vitest'
import {
	fileView,
	folderEntries,
	packageFileUrl,
	parseFragment,
	parsePackageUrl,
} from '@/utils/packageLinks'
import {
	bookmarkPlan,
	groupChapters,
	importPayload,
	isBackMatter,
	outlineDepth,
	tickChapter,
} from '@/utils/courseComponents'
import type {
	ComponentGrouping,
	CourseComponent,
	OutlineNode,
} from '@/utils/courseComponents'
import { readNotebook } from '@/utils/notebook'

const FILES = [
	'main.pdf',
	'practice/practice.pdf',
	'code/A.py',
	'code/output/plot.html',
	'data/lab1/roads.gpkg',
	'Indian Cities Database.csv',
]

describe('package links', () => {
	it('reads package URLs, with or without a version', () => {
		expect(
			parsePackageUrl('/course-package/abc/v3/code/slant%20range.py'),
		).toEqual({
			component: 'abc',
			path: 'code/slant range.py',
		})
		expect(parsePackageUrl('https://site/course-package/abc/main.pdf')).toEqual(
			{
				component: 'abc',
				path: 'main.pdf',
			},
		)
		expect(parsePackageUrl('/private/files/x.pdf')).toBeNull()
		expect(parsePackageUrl('/course-package/abc/')).toBeNull()
		expect(packageFileUrl('abc', 'Indian Cities Database.csv')).toBe(
			'/course-package/abc/Indian%20Cities%20Database.csv',
		)
	})

	it('parses fragments', () => {
		expect(parseFragment('page=12')).toEqual({ page: 12 })
		expect(parseFragment('nameddest=topic-2.3')).toEqual({ named: 'topic-2.3' })
		expect(parseFragment('topic-2.3')).toEqual({ named: 'topic-2.3' })
		expect(parseFragment('')).toBeNull()
	})

	it('picks a view by file type', () => {
		expect(fileView('a/b.PDF')).toBe('pdf')
		expect(fileView('v.ogv')).toBe('video')
		expect(fileView('x.ipynb')).toBe('notebook')
		expect(fileView('data/ReadMe')).toBe('text')
		expect(fileView('big.csv', 3 * 1024 * 1024)).toBe('other')
		expect(fileView('roads.gpkg')).toBe('other')
		expect(fileView('plot.html')).toBe('html')
	})

	it('lists a folder', () => {
		const files = FILES.map((path) => ({ path, size: 1, openable: true }))
		const root = folderEntries('', files)
		expect(root.folders).toEqual(['code', 'data', 'practice'])
		expect(root.files.map((f) => f.path)).toEqual([
			'main.pdf',
			'Indian Cities Database.csv',
		])
		expect(folderEntries('code', files).folders).toEqual(['code/output'])
	})
})

const component = (name: string): CourseComponent => ({
	name,
	title: name,
	version: 1,
	can_open: true,
	can_download: true,
})

describe('outline grouping', () => {
	const chapters = [
		{ name: 'c1' },
		{ name: 'c2' },
		{ name: 'c3' },
		{ name: 'c4' },
	]

	it('keeps a course without components as one list', () => {
		const groups = groupChapters(chapters, {
			components: [],
			chapters: {},
			can_edit: false,
		})
		expect(groups).toEqual([{ component: null, chapters, start: 0 }])
	})

	it('groups chapters by component, in order, with the rest last', () => {
		const grouping: ComponentGrouping = {
			components: [component('theory'), component('lab'), component('empty')],
			chapters: { c1: 'theory', c2: 'theory', c3: 'lab' },
			can_edit: false,
		}
		const groups = groupChapters(chapters, grouping)
		expect(
			groups.map((g) => [
				g.component?.name ?? null,
				g.chapters.map((c) => c.name),
				g.start,
			]),
		).toEqual([
			['theory', ['c1', 'c2'], 0],
			['lab', ['c3'], 2],
			[null, ['c4'], 3],
		])
		// Authors also see empty components, to drag chapters into.
		const forAuthors = groupChapters(chapters, { ...grouping, can_edit: true })
		expect(forAuthors.map((g) => g.component?.name ?? null)).toEqual([
			'theory',
			'lab',
			'empty',
			null,
		])
		// Every chapter in a component: no "Other", even for authors.
		const allIn = groupChapters(chapters, {
			...grouping,
			chapters: { c1: 'theory', c2: 'theory', c3: 'lab', c4: 'lab' },
			can_edit: true,
		})
		expect(allIn.map((g) => g.component?.name ?? null)).toEqual([
			'theory',
			'lab',
			'empty',
		])
	})

	it('shows no "Other" heading while no chapter has a component', () => {
		const grouping: ComponentGrouping = {
			components: [component('theory'), component('lab')],
			chapters: {},
			can_edit: false,
		}
		expect(groupChapters(chapters, grouping)).toEqual([
			{ component: null, chapters, start: 0, plain: true },
		])
		// Authors get the empty components after the list, to drag chapters into.
		const forAuthors = groupChapters(chapters, { ...grouping, can_edit: true })
		expect(
			forAuthors.map((g) => [
				g.component?.name ?? null,
				g.chapters.length,
				g.start,
				!!g.plain,
			]),
		).toEqual([
			[null, 4, 0, true],
			['theory', 0, 4, false],
			['lab', 0, 4, false],
		])
	})
})

// The slides' and the lab manual's bookmark trees, cut down.
const node = (
	title: string,
	page: number,
	children: OutlineNode[] = [],
): OutlineNode => ({
	title,
	page,
	unique: true,
	children,
})
const SLIDES = [
	node('Surveying and GPS', 1, [
		node('Surveying Fundamentals', 4),
		node('GNSS', 106),
	]),
	node('Remote Sensing', 136, [node('Introduction', 136)]),
	{ ...node('References', 500), unique: false },
	{ ...node('References', 502), unique: false },
]
const LAB = [
	node('Title Page', 1),
	node('Basics of GIS', 15, [
		node('Setting up GIS tools', 17, [
			node('QGIS setup', 17),
			node('Python', 20),
		]),
		node('Map Projections', 29, [node('Map and its type', 30)]),
	]),
	node('Applications of GIS', 127, [
		node('Watershed Delineation', 145, [node('Intro', 145)]),
	]),
]

describe('chapters from bookmarks', () => {
	it('plans the slides: modules as chapters, topics as lessons', () => {
		const plan = bookmarkPlan(SLIDES, 1, 2)
		expect(plan.map((c) => [c.title, c.lessons.map((l) => l.title)])).toEqual([
			['Surveying and GPS', ['Surveying Fundamentals', 'GNSS']],
			['Remote Sensing', ['Introduction']],
			['References', ['References']],
			['References', ['References']],
		])
		expect(plan[0].lessons[1]).toMatchObject({
			page: 106,
			path: ['Surveying and GPS', 'GNSS'],
			key: JSON.stringify(['Surveying and GPS', 'GNSS']),
		})
		// Two bookmarks with one path of titles: the lesson goes by its page.
		expect(plan[3].lessons[0].key).toBe('page:502')
	})

	it('plans the lab manual: labs as chapters, under its parts', () => {
		expect(outlineDepth(LAB)).toBe(3)
		const plan = bookmarkPlan(LAB, 2, 3)
		expect(plan.map((c) => [c.title, c.lessons.length])).toEqual([
			['Setting up GIS tools', 2],
			['Map Projections', 1],
			['Watershed Delineation', 1],
		])
	})

	it('leaves out what a lesson already opens and what is unticked', () => {
		const plan = bookmarkPlan(SLIDES, 1, 2, [
			JSON.stringify(['Remote Sensing', 'Introduction']),
		])
		expect(plan[1]).toMatchObject({ include: false })
		expect(plan[1].lessons[0]).toMatchObject({ exists: true, include: false })
		// Back matter starts unticked; the author may still tick it.
		expect(plan[3]).toMatchObject({ include: false })
		plan[3].include = true
		plan[3].lessons[0].include = true
		plan[0].lessons[0].include = false
		plan[0].title = ' Module 1 '
		expect(importPayload(plan)).toEqual([
			{
				title: 'Module 1',
				lessons: [
					{
						title: 'GNSS',
						page: 106,
						path: ['Surveying and GPS', 'GNSS'],
						unique: true,
					},
				],
			},
			{
				title: 'References',
				lessons: [
					{
						title: 'References',
						page: 502,
						path: ['References'],
						unique: false,
					},
				],
			},
		])
	})
})

describe('back matter in the bookmarks', () => {
	const node = (title: string, page: number, children: OutlineNode[] = []) =>
		({ title, page, children }) as OutlineNode

	it.each([
		'References',
		'Reference',
		'Refrence',
		'Refrences',
		'Bibliography',
		'Additional Resources',
		'Appendix',
		'Appendix A: Tables',
		'Appendices',
		'7. References',
		'IV. Appendices',
		'  bibliography ',
	])('recognises %s', (title) => {
		expect(isBackMatter(title)).toBe(true)
	})

	it.each(['Referencing Systems', 'Introduction', 'Resources', 'GNSS'])(
		'leaves %s alone',
		(title) => {
			expect(isBackMatter(title)).toBe(false)
		},
	)

	it('leaves back matter unticked, and everything under a back-matter chapter', () => {
		const plan = bookmarkPlan(
			[
				node('Surveying', 1, [node('GNSS', 2), node('References', 9)]),
				node('Appendices', 10, [node('Appendix A', 10), node('Tables', 12)]),
				node('Bibliography', 20),
			],
			1,
			2,
		)
		expect(
			plan.map((c) => [c.include, c.lessons.map((l) => [l.title, l.include])]),
		).toEqual([
			[
				true,
				[
					['GNSS', true],
					['References', false],
				],
			],
			[
				false,
				[
					['Appendix A', false],
					['Tables', false],
				],
			],
			[false, [['Bibliography', false]]],
		])
		// Ticking the chapter ticks its new lessons, so it is not created empty.
		tickChapter(plan[1])
		expect(importPayload(plan)[1].lessons.map((l) => l.title)).toEqual([
			'Appendix A',
			'Tables',
		])
	})
})

describe('notebooks', () => {
	it('reads cells and their text and image outputs, never HTML', () => {
		const cells = readNotebook(
			JSON.stringify({
				cells: [
					{ cell_type: 'markdown', source: ['# Title\n', 'text'] },
					{
						cell_type: 'code',
						source: 'print(1)',
						outputs: [
							{ output_type: 'stream', text: ['1\n'] },
							{ output_type: 'display_data', data: { 'image/png': 'iVBOR\n' } },
							{
								output_type: 'display_data',
								data: { 'text/html': '<script>x</script>' },
							},
						],
					},
				],
			}),
		)
		expect(cells[0]).toEqual({
			type: 'markdown',
			source: '# Title\ntext',
			outputs: [],
		})
		expect(cells[1].outputs).toEqual([
			{ text: '1\n' },
			{ image: 'data:image/png;base64,iVBOR' },
		])
	})
})
