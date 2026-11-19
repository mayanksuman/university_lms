import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const call = vi.hoisted(() => vi.fn())
const error = vi.hoisted(() => vi.fn())
vi.mock('frappe-ui', () => ({ toast: { error } }))
vi.mock('@/data', () => ({ useFrappe: () => ({ call: { post: call } }) }))

import { hasUnsavedAnnotations, saveAnnotations } from '@/utils/annotationSaver'

let n = 0
const submission = () => ({ name: `S-${++n}` })
const sent = () => call.mock.calls.map((c) => c[1].annotations)

describe('saveAnnotations', () => {
	beforeEach(() => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
		call.mockReset()
		error.mockReset()
	})
	afterEach(() => vi.useRealTimers())

	it('sends one save at a time, then the newest', async () => {
		let done = (_: unknown) => {}
		call.mockImplementationOnce(() => new Promise((r) => (done = r)))
		call.mockResolvedValue({})
		const sub = submission()
		for (const value of ['a', 'b', 'c']) saveAnnotations(sub, value)
		expect(sent()).toEqual(['a'])
		expect(hasUnsavedAnnotations(sub.name)).toBe(true)
		done({})
		await flushPromises()
		expect(sent()).toEqual(['a', 'c'])
		expect(hasUnsavedAnnotations(sub.name)).toBe(false)
	})

	it('tries again when the network fails, and says so once', async () => {
		const log = vi.spyOn(console, 'error').mockImplementation(() => {})
		call.mockRejectedValueOnce({ httpStatus: 0, message: 'Failed to fetch' })
		call.mockRejectedValueOnce({ httpStatus: 0, message: 'Failed to fetch' })
		call.mockResolvedValue({})
		const sub = submission()
		saveAnnotations(sub, 'a')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(5000)
		await vi.advanceTimersByTimeAsync(5000)
		expect(sent()).toEqual(['a', 'a', 'a'])
		expect(error).toHaveBeenCalledTimes(1)
		expect(hasUnsavedAnnotations(sub.name)).toBe(false)
		log.mockRestore()
	})

	it('does not repeat a save the server refused', async () => {
		const log = vi.spyOn(console, 'error').mockImplementation(() => {})
		call.mockRejectedValue({ messages: ['Graded by someone else'] })
		saveAnnotations(submission(), 'a')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(20000)
		expect(sent()).toEqual(['a'])
		expect(error).toHaveBeenCalledWith('Graded by someone else')
		log.mockRestore()
	})
})
