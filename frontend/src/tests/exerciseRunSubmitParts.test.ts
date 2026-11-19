// fork: the parts of Run and Submit outside the exercise page: the workspace's two
// buttons, the graded-tests count, and the window notice that shuts Submit.
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const resource = vi.hoisted(() => ({
	data: null as Record<string, unknown> | null,
}))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<object>()),
	createResource: () => {
		const r = reactive({
			data: null as Record<string, unknown> | null,
			reload: () => {},
		})
		r.reload = () => {
			r.data = resource.data
		}
		return r
	},
}))

import ExerciseWorkspace from '@/components/ProgrammingExercises/ExerciseWorkspace.vue'
import GradedTestsCount from '@/components/ProgrammingExercises/GradedTestsCount.vue'
import AssessmentWindowNotice from '@/components/AssessmentWindowNotice.vue'

// As exerciseWorkspace.test.ts: the string, or a { format } object when it has a {0}.
const translate = (message: string) => {
	if (!/{\d+}/.test(message)) return message
	return {
		format: (...args: unknown[]) =>
			message.replace(/{(\d+)}/g, (_m, i) => String(args[Number(i)])),
	}
}

const mountWorkspace = (
	extra: Record<string, unknown> = {},
	__: (m: string) => unknown = (m: string) => m,
) =>
	mount(ExerciseWorkspace, {
		props: {
			title: 'Coding exercise',
			language: 'Python',
			problemStatement: '<p>Add two integers.</p>',
			results: [],
			consoleLines: [],
			duration: null,
			running: false,
			canRun: true,
			saved: false,
			...extra,
		},
		global: { mocks: { __ } },
	})

describe('the exercise workspace (fork)', () => {
	it('emits run-only from Run and run from Submit', async () => {
		const wrapper = mountWorkspace()

		await wrapper.get('[data-testid="run-only"]').trigger('click')
		await wrapper.get('[data-testid="run-code"]').trigger('click')

		expect(wrapper.emitted('run-only')).toHaveLength(1)
		expect(wrapper.emitted('run')).toHaveLength(1)
		expect(wrapper.get('[data-testid="run-code"]').text()).toBe('Submit')
		expect(wrapper.get('[data-testid="run-only"]').text()).toBe('Run and Test')
	})

	const ran = [
		{
			idx: 1,
			status: 'Passed',
			hidden: 0,
			input: '2 3',
			output: '5',
			expected_output: '5',
			elapsed: 0.1,
		},
		{
			idx: 2,
			status: 'Failed',
			hidden: 0,
			input: '1 1',
			output: '3',
			expected_output: '2',
			elapsed: 0.1,
		},
	]

	it("tells the learner a test run isn't their submission", () => {
		const wrapper = mountWorkspace({ results: ran, runNotice: true }, translate)
		const notice = wrapper.get('[data-testid="run-tests-notice"]')

		expect(notice.get('[data-testid="run-tests-count"]').text()).toBe(
			'Visible tests: 1 of 2 passed.',
		)
		expect(notice.text()).toContain('Press Submit to hand in your code')
	})

	it('calls a test run practice once submitting is shut', () => {
		const wrapper = mountWorkspace(
			{ results: ran, runNotice: true, canSubmit: false },
			translate,
		)

		expect(wrapper.get('[data-testid="run-tests-notice"]').text()).toContain(
			'practice only',
		)
	})

	it('shows no notice before a run, nor over graded cases shown to staff', () => {
		expect(
			mountWorkspace({ runNotice: true }, translate)
				.find('[data-testid="run-tests-notice"]')
				.exists(),
		).toBe(false)
		expect(
			mountWorkspace({ results: ran }, translate)
				.find('[data-testid="run-tests-notice"]')
				.exists(),
		).toBe(false)
	})

	it('keeps Run while Submit is shut', async () => {
		const wrapper = mountWorkspace({ canSubmit: false })

		expect(
			wrapper.get('[data-testid="run-code"]').attributes('disabled'),
		).toBeDefined()
		expect(
			wrapper.get('[data-testid="run-only"]').attributes('disabled'),
		).toBeUndefined()
	})
})

describe('the graded-tests count (fork)', () => {
	it('says how many graded cases passed, not which', () => {
		const wrapper = mount(GradedTestsCount, {
			props: {
				submission: {
					test_cases: [
						{ status: 'Passed' },
						{ status: 'Failed' },
						{ status: 'Passed' },
					],
				},
			},
			global: { mocks: { __: translate } },
		})

		expect(wrapper.text()).toBe('Graded tests: 2 of 3 passed')
	})

	it('shows nothing before a submission', () => {
		const wrapper = mount(GradedTestsCount, {
			props: { submission: null },
			global: { mocks: { __: translate } },
		})

		expect(wrapper.find('[data-testid="graded-tests-count"]').exists()).toBe(
			false,
		)
	})
})

describe('the window notice telling the page Submit is shut (fork)', () => {
	const notice = async (data: Record<string, unknown>) => {
		resource.data = data
		const wrapper = mount(AssessmentWindowNotice, {
			props: { doctype: 'LMS Programming Exercise', name: 'EX-1' },
			global: { mocks: { __: translate } },
		})
		await flushPromises()
		return wrapper.emitted('closed')?.at(-1)
	}

	it('says closed once the window has ended', async () => {
		expect(
			await notice({
				enable_scheduling: 1,
				schedule_block_reason: 'ended',
				schedule_end_iso: '2027-01-28T23:59:00+05:30',
			}),
		).toEqual([true])
	})

	it('says open inside the window and with no window at all', async () => {
		expect(
			await notice({
				enable_scheduling: 1,
				schedule_block_reason: null,
				schedule_end_iso: '2099-01-28T23:59:00+05:30',
			}),
		).toEqual([false])
		expect(
			await notice({ enable_scheduling: 0, schedule_block_reason: null }),
		).toEqual([false])
	})
})
