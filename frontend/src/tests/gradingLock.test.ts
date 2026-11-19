// The grading panel's lock (spec-grading-lock.md): the server says whether the
// session user may change the evaluation; the panel shows who graded it.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'

const api = vi.hoisted(() => ({ fetch: vi.fn() }))

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	return {
		createResource: (options: {
			url: string
			makeParams: () => Record<string, unknown>
		}) => {
			const resource = reactive({
				data: null as unknown,
				reload: async () => {
					resource.data = await api.fetch(options.url, options.makeParams())
				},
			})
			return resource
		},
	}
})

import { useGradingLock } from '@/composables/useGradingLock'
import GradingLockNotice from '@/components/GradingLockNotice.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

afterEach(() => api.fetch.mockReset())

describe('useGradingLock', () => {
	it('asks the server, and asks again when the status or grader changes', async () => {
		api.fetch.mockResolvedValue({
			locked: true,
			grader_name: 'Asha Assistant',
		})
		const doc = reactive({
			name: 'SUB-1',
			status: 'Pass',
			evaluator: 'a@example.com',
		})
		const lock = useGradingLock(
			() => doc,
			() => true
		)
		await flushPromises()
		expect(api.fetch).toHaveBeenCalledWith(
			'lms.lms.grading_lock.get_grading_lock',
			{
				submission: 'SUB-1',
			}
		)
		expect(lock.locked).toBe(true)
		expect(lock.graderName).toBe('Asha Assistant')
		expect(lock.opensOn).toBeNull()

		api.fetch.mockResolvedValue({
			locked: false,
			grader_name: null,
		})
		doc.status = 'Not Graded'
		doc.evaluator = null as unknown as string
		await flushPromises()
		expect(api.fetch).toHaveBeenCalledTimes(2)
		expect(lock.locked).toBe(false)
		expect(lock.graderName).toBeNull()
	})

	it('asks nothing for a non-grader or a new submission', async () => {
		const enabled = ref(false)
		const doc = reactive({ name: 'SUB-1', status: 'Pass' })
		const lock = useGradingLock(
			() => doc,
			() => enabled.value
		)
		doc.name = 'new'
		enabled.value = true
		await nextTick()
		await flushPromises()
		expect(api.fetch).not.toHaveBeenCalled()
		expect(lock.locked).toBe(false)
	})
})

describe('GradingLockNotice', () => {
	const mountWith = (graderName: string | null) =>
		mount(GradingLockNotice, {
			props: { graderName },
			global: { mocks: { __: (s: string) => s } },
		})

	it('names the grader', () => {
		expect(mountWith('Asha Assistant').text()).toBe('Graded by Asha Assistant')
	})

	it('shows nothing when nobody else graded it', () => {
		expect(
			mountWith(null).find('[data-testid="grading-lock-notice"]').exists()
		).toBe(false)
	})
})
