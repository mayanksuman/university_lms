// The annotation autosave shares the submission with the grading form.
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const call = vi.hoisted(() => vi.fn())
const error = vi.hoisted(() => vi.fn())
vi.mock('frappe-ui', () => ({ call, toast: { error } }))

import { hasUnsavedAnnotations, saveAnnotations } from '@/utils/annotationSaver'

const resource = () => {
	const doc = { name: 'S-1', status: 'Not Graded', obtained_marks: 0, modified: '1' }
	return { doc: { ...doc } as any, originalDoc: { ...doc } as any }
}
const sent = () => call.mock.calls.map((c) => c[1].fieldname.evaluator_annotations)

describe('saveAnnotations', () => {
	beforeEach(() => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
		call.mockReset()
		error.mockReset()
	})
	afterEach(() => vi.useRealTimers())

	it('keeps marks typed but not saved, and takes the rest from the server', async () => {
		const res = resource()
		const doc = res.doc
		doc.obtained_marks = 7
		call.mockResolvedValue({ obtained_marks: 0, status: 'Pass', modified: '2' })
		saveAnnotations(res, 'a')
		await flushPromises()
		expect(res.doc).toBe(doc) // swapped, the page would reload the form
		expect(doc).toMatchObject({ obtained_marks: 7, status: 'Pass', modified: '2' })
	})

	it('leaves a field alone when the server sends the same value', async () => {
		const res = resource()
		const scores = [{ criterion: 'c1', level: 'high' }]
		res.doc.rubric_scores = scores
		res.originalDoc.rubric_scores = [...scores]
		call.mockResolvedValue({ rubric_scores: [...scores], comments: null })
		saveAnnotations(res, 'a')
		await flushPromises()
		expect(res.doc.rubric_scores).toBe(scores) // the rubric form watches these
		expect('comments' in res.doc).toBe(false)
	})

	it('sends one save at a time, then the newest', async () => {
		let done = (_: unknown) => {}
		call.mockImplementationOnce(() => new Promise((r) => (done = r)))
		call.mockResolvedValue({})
		const res = resource()
		for (const value of ['a', 'b', 'c']) saveAnnotations(res, value)
		expect(sent()).toEqual(['a'])
		expect(hasUnsavedAnnotations(res)).toBe(true)
		done({})
		await flushPromises()
		expect(sent()).toEqual(['a', 'c'])
		expect(hasUnsavedAnnotations(res)).toBe(false)
	})

	it('tries again when the network fails, and says so once', async () => {
		const log = vi.spyOn(console, 'error').mockImplementation(() => {})
		call.mockRejectedValueOnce(new TypeError('Failed to fetch'))
		call.mockRejectedValueOnce(new TypeError('Failed to fetch'))
		call.mockResolvedValue({})
		const res = resource()
		saveAnnotations(res, 'a')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(5000)
		await vi.advanceTimersByTimeAsync(5000)
		expect(sent()).toEqual(['a', 'a', 'a'])
		expect(error).toHaveBeenCalledTimes(1)
		expect(hasUnsavedAnnotations(res)).toBe(false)
		log.mockRestore()
	})

	it('does not repeat a save the server refused', async () => {
		const log = vi.spyOn(console, 'error').mockImplementation(() => {})
		call.mockRejectedValue({ messages: ['Graded by someone else'] })
		saveAnnotations(resource(), 'a')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(20000)
		expect(sent()).toEqual(['a'])
		expect(error).toHaveBeenCalledWith('Graded by someone else')
		log.mockRestore()
	})
})
