import { describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'

const calls: unknown[] = []
const state = ref<{ held: boolean } | null>(null)
vi.mock('frappe-ui', () => ({
	createResource: (options: { makeParams: () => unknown }) => ({
		get data() {
			return state.value
		},
		reload: () => calls.push(options.makeParams()),
	}),
}))

const { useResultHold, isStaff } = await import('@/composables/useResultHold')

const hold = (viewer: object, member = 'ana@example.com') =>
	useResultHold({
		type: 'LMS Assignment',
		name: () => 'ASG-1',
		member: () => member,
		viewer: () => viewer,
	})

describe('marks held until the batch is graded', () => {
	it('asks the server for a learner looking at their own submission', async () => {
		calls.length = 0
		state.value = null
		const { held } = hold({ name: 'ana@example.com' })
		await nextTick()
		expect(calls).toEqual([
			{ assessment_type: 'LMS Assignment', assessment_name: 'ASG-1' },
		])
		// Hidden while the answer loads.
		expect(held.value).toBe(true)
		state.value = { held: false }
		expect(held.value).toBe(false)
		state.value = { held: true }
		expect(held.value).toBe(true)
	})

	it('never holds marks from staff', async () => {
		calls.length = 0
		state.value = { held: true }
		for (const flag of ['is_instructor', 'is_evaluator', 'is_moderator']) {
			const { held } = hold({ name: 'ana@example.com', [flag]: true })
			await nextTick()
			expect(held.value).toBe(false)
		}
		expect(calls).toEqual([])
		expect(isStaff({ is_evaluator: true })).toBe(true)
	})

	it('asks nothing while there are no marks to hide', async () => {
		calls.length = 0
		state.value = null
		const { held } = useResultHold({
			type: 'LMS Quiz',
			name: () => 'QZ-1',
			member: () => 'ana@example.com',
			viewer: () => ({ name: 'ana@example.com' }),
			when: () => false,
		})
		await nextTick()
		expect(held.value).toBe(false)
		expect(calls).toEqual([])
	})

	it("holds nothing on a submission that isn't the viewer's", async () => {
		calls.length = 0
		state.value = { held: true }
		const { held } = hold({ name: 'ben@example.com' })
		await nextTick()
		expect(held.value).toBe(false)
		expect(calls).toEqual([])
	})
})
