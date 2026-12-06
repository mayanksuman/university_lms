// A PDF-type assignment submission: the evaluator's annotations load into the
// viewer and save back onto the submission; a learner only reads them.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'

const save = vi.hoisted(() => vi.fn(async (..._args: unknown[]): Promise<unknown> => ({})))
const viewer = vi.hoisted(() => ({ props: null as any, emit: null as any }))

vi.mock('frappe-ui', () => ({ call: save, toast: { error: vi.fn() } }))
const saved = (n: number) =>
	JSON.parse((save.mock.calls[n][1] as any).fieldname.evaluator_annotations)
beforeEach(() => save.mockClear())
vi.mock('@/components/PdfViewer.vue', () => ({
	default: defineComponent({
		props: ['file', 'editable', 'annotationPersistence', 'initialAnnotations'],
		emits: ['change'],
		setup(props, { emit }) {
			viewer.props = props
			viewer.emit = emit
			return () => h('div', { 'data-testid': 'pdf' })
		},
	}),
}))

import AssignmentPdfReview from '@/components/AssignmentPdfReview.vue'

const resource = (annotations: string | null = null) => ({
	doc: { name: 'SUB-1', evaluator_annotations: annotations },
})

describe('AssignmentPdfReview', () => {
	it('lets an evaluator annotate with autosave and stores the annotations', async () => {
		const res = resource('{"a": {"pageIndex": 0}}')
		mount(AssignmentPdfReview, {
			props: { file: '/files/answer.pdf', resource: res, canGrade: true },
		})
		await flushPromises()
		expect(viewer.props.editable).toBe(true)
		expect(viewer.props.annotationPersistence).toBe('forced')
		expect(viewer.props.initialAnnotations).toEqual({ a: { pageIndex: 0 } })

		viewer.emit('change', { b: { pageIndex: 1 } })
		expect(saved(0)).toEqual({ b: { pageIndex: 1 } })
	})

	it('shows a learner the annotations read-only and never saves', async () => {
		const res = resource('{"a": {}}')
		mount(AssignmentPdfReview, {
			props: { file: '/files/answer.pdf', resource: res, canGrade: false },
		})
		await flushPromises()
		expect(viewer.props.editable).toBe(false)
		expect(viewer.props.annotationPersistence).toBe('disabled')
		viewer.emit('change', { b: {} })
		expect(save).not.toHaveBeenCalled()
	})

	it("keeps an archive's PDFs' annotations apart, under each file's path", async () => {
		const res = resource('{"a.pdf": {"x": 1}, "b/c.pdf": {"y": 2}}')
		mount(AssignmentPdfReview, {
			props: {
				file: '/x/b/c.pdf',
				path: 'b/c.pdf',
				resource: res,
				canGrade: true,
			},
		})
		await flushPromises()
		expect(viewer.props.initialAnnotations).toEqual({ y: 2 })

		viewer.emit('change', { z: 3 })
		expect(
			saved(0),
		).toEqual({
			'a.pdf': { x: 1 },
			'b/c.pdf': { z: 3 },
		})
	})

	it("keeps one PDF's annotations when another is saved before the first returns", async () => {
		const res = resource('{}')
		const wrapper = mount(AssignmentPdfReview, {
			props: { file: '/x/a.pdf', path: 'a.pdf', resource: res, canGrade: true },
		})
		await flushPromises()
		viewer.emit('change', { x: 1 })
		await wrapper.setProps({ file: '/x/b.pdf', path: 'b.pdf' })
		viewer.emit('change', { y: 2 })
		await flushPromises()
		expect(
			saved(1),
		).toEqual({ 'a.pdf': { x: 1 }, 'b.pdf': { y: 2 } })
	})

	it('ignores unreadable stored annotations', async () => {
		const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
		mount(AssignmentPdfReview, {
			props: {
				file: '/files/answer.pdf',
				resource: resource('not json'),
				canGrade: true,
			},
		})
		await flushPromises()
		expect(viewer.props.initialAnnotations).toBeNull()
		warn.mockRestore()
	})
})
