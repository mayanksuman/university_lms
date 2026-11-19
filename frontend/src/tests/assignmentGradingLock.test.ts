// The grading panel passes the lock (spec-grading-lock.md) to all four controls.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const state = vi.hoisted(() => ({
	assignment: null as Record<string, unknown> | null,
	submission: null as { doc: Record<string, unknown> | null } | null,
	lock: {
		locked: false,
		graderName: null as string | null,
		opensOn: null as string | null,
	},
}))

// Renders its props as data attributes, so the test reads what the panel passed.
const probe = vi.hoisted(() => async (testid: string, props: string[]) => {
	const { defineComponent, h } = await import('vue')
	return {
		default: defineComponent({
			props,
			setup: (p) => () =>
				h('div', {
					'data-testid': testid,
					...Object.fromEntries(
						props.map((k) => [
							`data-${k}`,
							String((p as Record<string, unknown>)[k]),
						])
					),
				}),
		}),
	}
})

vi.mock('frappe-ui', () => ({
	Badge: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('span', slots.default?.()),
	}),
	KeyboardShortcut: defineComponent({ render: () => h('span') }),
	Button: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('button', slots.default?.()),
	}),
	FormControl: defineComponent({
		props: ['label', 'disabled'],
		setup: (p) => () =>
			h('input', { 'data-label': p.label, disabled: p.disabled }),
	}),
	Skeleton: defineComponent({ render: () => h('div') }),
	Tooltip: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('div', slots.default?.()),
	}),
	call: vi.fn(),
	toast: { error: vi.fn(), success: vi.fn() },
	createResource: () => reactive({ data: state.assignment, reload: vi.fn() }),
	createDocumentResource: () => {
		const resource = reactive({
			doc: null,
			reload: vi.fn(),
			setValue: { submit: vi.fn() },
		})
		state.submission = resource
		return resource
	},
}))
vi.mock('@/router', () => ({
	default: { push: vi.fn(), currentRoute: { value: { query: {} } } },
}))
vi.mock('@/utils', () => ({ validateFile: vi.fn() }))
vi.mock('@/composables/useGradingLock', () => ({
	useGradingLock: () => state.lock,
}))
vi.mock('@/components/RichTextEditor.vue', () =>
	probe('comments', ['editable', 'ariaLabelledby'])
)
vi.mock('@/components/AssignmentObtainedMarks.vue', () =>
	probe('marks', ['locked'])
)
vi.mock('@/components/AssignmentPdfReview.vue', () =>
	probe('pdf', ['canGrade'])
)
vi.mock('@/components/AssignedEvaluatorLabel.vue', () => probe('assigned', []))
vi.mock('@/components/SubmissionMarks.vue', () => probe('learner-marks', []))

// Upstream's Assignment.vue uploads through ChunkedFileUploader, not frappe-ui's FileUploader.
vi.mock('@/components/Controls/ChunkedFileUploader.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))

import Assignment from '@/components/Assignment.vue'

const translate = (message: string) =>
	/{\d+}/.test(message)
		? {
				format: (...a: unknown[]) =>
					message.replace(/{(\d+)}/g, (_m, i) => String(a[Number(i)])),
		  }
		: message

const mountPanel = async (
	locked: boolean,
	maxMarks: number,
	opensOn: string | null = null,
	user: Record<string, unknown> = { name: 'b@example.com', is_evaluator: true },
	status = 'Pass'
) => {
	state.lock = { locked, graderName: locked ? 'Asha Assistant' : null, opensOn }
	state.assignment = {
		title: 'Report',
		type: 'PDF',
		question: '<p>Q</p>',
		max_marks: maxMarks,
	}
	const wrapper = mount(Assignment, {
		props: { assignmentID: 'ASG-1', submissionName: 'SUB-1' },
		global: {
			provide: { $user: { data: user } },
			mocks: { __: translate },
		},
	})
	state.submission!.doc = {
		name: 'SUB-1',
		owner: 'learner@example.com',
		status,
		assignment_attachment: '/private/files/report.pdf',
	}
	await flushPromises()
	return wrapper
}

// The comments editor is the one the panel labels; the learner's answer editor isn't.
const comments = (wrapper: any) =>
	wrapper
		.findAll('[data-testid="comments"]')
		.find((c: any) => c.attributes('data-arialabelledby') !== 'undefined')

describe('the grading panel and the lock', () => {
	for (const locked of [true, false]) {
		it(`passes locked=${locked} to the comments, PDF and marks`, async () => {
			const wrapper = await mountPanel(locked, 20)
			expect(comments(wrapper).attributes('data-editable')).toBe(
				String(!locked)
			)
			expect(
				wrapper.get('[data-testid="pdf"]').attributes('data-cangrade')
			).toBe(String(!locked))
			expect(
				wrapper.get('[data-testid="marks"]').attributes('data-locked')
			).toBe(String(locked))
			expect(wrapper.text().includes('Graded by Asha Assistant')).toBe(locked)
		})
	}

	it('disables the status dropdown on an assignment without marks', async () => {
		const status = (w: any) =>
			w.get('[data-label="Grade"]').attributes('disabled')
		expect(status(await mountPanel(true, 0))).toBeDefined()
		expect(status(await mountPanel(false, 0))).toBeUndefined()
	})

	it('allows comments but no grade or marks before submissions close', async () => {
		const wrapper = await mountPanel(false, 20, '25-11-2026 18:00')
		expect(wrapper.get('[data-testid="marks"]').attributes('data-locked')).toBe(
			'true'
		)
		expect(comments(wrapper).attributes('data-editable')).toBe('true')
		expect(wrapper.text()).toContain(
			'Grading opens when submissions close on 25-11-2026 18:00.'
		)
		const status = (await mountPanel(false, 0, '25-11-2026 18:00')).get(
			'[data-label="Grade"]'
		)
		expect(status.attributes('disabled')).toBeDefined()
	})

	it("hides a learner's remove and upload once graded: the graded file stays", async () => {
		const learner = { name: 'learner@example.com' }
		const remove = '[aria-label="Remove submission"]'
		expect(
			(await mountPanel(false, 20, null, learner, 'Not Graded'))
				.find(remove)
				.exists()
		).toBe(true)
		expect(
			(await mountPanel(false, 20, null, learner, 'Pass')).find(remove).exists()
		).toBe(false)
	})
})
