// fork: a learner with an assessment in several batches is asked which one it is for before
// anything loads (lms/lms/submission_batch.py refuses work that doesn't say).
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { ask } = vi.hoisted(() => ({ ask: vi.fn() }))
vi.mock('@/data', () => ({
	useFrappe: () => ({
		call: {
			get: async (...args: unknown[]) => ({ message: await ask(...args) }),
		},
	}),
}))
vi.mock('frappe-ui', () => ({
	Button: {
		props: ['label'],
		emits: ['click'],
		template: `<button @click="$emit('click')">{{ label }}</button>`,
	},
}))

import AskBatch from '@/components/Assessment/AskBatch.vue'

const two = [
	{ name: 'b-new', title: 'New term' },
	{ name: 'b-old', title: 'Old term' },
]
const assign = vi.fn()

const open = async (search = '', name = 'quiz-a') => {
	vi.stubGlobal('location', {
		href: `https://lms.test/lms/quiz/quiz-a${search}`,
		search,
		assign,
	})
	const wrapper = mount(AskBatch, {
		props: { doctype: 'LMS Quiz', name },
		slots: { default: '<p data-testid="work">Work</p>' },
		global: { mocks: { __: (message: string) => message } },
	})
	await flushPromises()
	return wrapper
}
const shown = (wrapper: Awaited<ReturnType<typeof open>>) =>
	wrapper.find('[data-testid="work"]').exists()

beforeEach(() => {
	ask.mockReset()
	assign.mockReset()
})

describe('AskBatch', () => {
	it('asks first, then opens the page again for the batch chosen', async () => {
		ask.mockResolvedValue(two)
		const wrapper = await open('?fromLesson=1')
		expect(shown(wrapper)).toBe(false)
		expect(wrapper.findAll('button').map((b) => b.text())).toEqual([
			'New term',
			'Old term',
		])
		await wrapper.findAll('button')[1].trigger('click')
		expect(assign).toHaveBeenCalledWith(
			'https://lms.test/lms/quiz/quiz-a?fromLesson=1&batch=b-old'
		)
	})

	it('asks again when the page names a batch that is not one of them', async () => {
		ask.mockResolvedValue(two)
		expect(shown(await open('?batch=b-old'))).toBe(true)
		expect(shown(await open('?batch=b-other'))).toBe(false)
	})

	it('opens the work when there is nothing to choose', async () => {
		ask.mockResolvedValue([])
		expect(shown(await open())).toBe(true)
		ask.mockRejectedValue(new Error('offline'))
		expect(shown(await open())).toBe(true)
	})

	it('does not ask about work handed in already', async () => {
		expect(shown(await open('', ''))).toBe(true)
		expect(ask).not.toHaveBeenCalled()
	})
})
