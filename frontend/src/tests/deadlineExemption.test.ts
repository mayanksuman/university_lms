// The student sheet's "Reopen 30 min" (lms/lms/deadline_exemption.py).
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ fetch: vi.fn(), call: vi.fn() }))

vi.mock('frappe-ui', async () => {
	const { reactive, defineComponent, h } = await import('vue')
	return {
		createResource: (options: {
			url: string
			params?: Record<string, unknown>
		}) => {
			const resource = reactive({
				data: null as unknown,
				loading: false,
				reload: async () => {
					resource.data = await api.fetch(options.url, options.params)
				},
			})
			return resource
		},
		call: api.call,
		toast: { success: vi.fn(), error: vi.fn() },
		Button: defineComponent({
			emits: ['click'],
			setup:
				(_props, { emit, attrs, slots }) =>
				() =>
					h(
						'button',
						{ ...attrs, onClick: (e: Event) => emit('click', e) },
						slots.default?.(),
					),
		}),
	}
})

import DeadlineExemptionAction from '@/components/DeadlineExemptionAction.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}
;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s
const global = { mocks: { __: (s: string) => s } }

const mountRow = (batch: string, rowKey: string) =>
	mount(DeadlineExemptionAction, {
		props: { batch, member: 'sam@example.com', rowKey },
		global,
	})

describe('DeadlineExemptionAction', () => {
	it('reopens a missed assessment for the student', async () => {
		api.fetch.mockResolvedValue({
			'quiz:quiz-2': { open_until: null, can_grant: true },
		})
		api.call.mockResolvedValue({
			'quiz:quiz-2': { open_until: '2026-12-10 14:35:00', can_grant: false },
		})
		const row = mountRow('B-1', 'quiz:quiz-2')
		await flushPromises()
		await row.get('[data-testid="deadline-exemption-grant"]').trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.deadline_exemption.grant_deadline_exemption',
			{
				batch: 'B-1',
				member: 'sam@example.com',
				assessment_type: 'LMS Quiz',
				assessment_name: 'quiz-2',
			},
		)
		expect(row.get('[data-testid="deadline-exemption-open"]').text()).toBe(
			'Open until 2:35 pm',
		)
	})

	it('offers nothing where the server allows nothing', async () => {
		api.fetch.mockResolvedValue({
			'assignment:a-1': { open_until: null, can_grant: false },
		})
		const row = mountRow('B-2', 'assignment:a-1')
		await flushPromises()
		expect(row.html()).not.toContain('button')
	})
})
