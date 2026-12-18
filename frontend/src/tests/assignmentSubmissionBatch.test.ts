// fork: a learner in two batches that share an assignment hands it in for the batch they
// opened it from (lms/lms/submission_batch.py). Without it, the second batch's is refused.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const { call, resources, routerPush, currentRoute } = vi.hoisted(() => ({
	call: vi.fn(),
	resources: [] as { url: string; params?: Record<string, unknown> }[],
	routerPush: vi.fn(),
	currentRoute: {
		value: {
			name: 'AssignmentSubmission',
			query: {} as Record<string, unknown>,
		},
	},
}))

vi.mock('frappe-ui', () => {
	const passthrough = (tag: string) =>
		defineComponent({
			setup:
				(_p, { slots }) =>
				() =>
					h(tag, slots.default?.()),
		})
	return {
		Alert: passthrough('div'),
		Badge: passthrough('span'),
		Button: defineComponent({
			emits: ['click'],
			setup:
				(_p, { slots, emit }) =>
				() =>
					h('button', { onClick: () => emit('click') }, [
						slots.icon?.(),
						slots.default?.(),
					]),
		}),
		FileUploader: passthrough('div'),
		FormControl: defineComponent({
			props: ['modelValue', 'label'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit }) =>
				() =>
					h('input', {
						'data-testid': 'control',
						'data-label': props.label,
						value: props.modelValue,
						onInput: (e: Event) =>
							emit('update:modelValue', (e.target as HTMLInputElement).value),
					}),
		}),
		Skeleton: passthrough('div'),
		Tooltip: passthrough('div'),
		KeyboardShortcut: passthrough('span'),
		call: (...args: unknown[]) => call(...args),
		toast: { error: vi.fn(), success: vi.fn() },
		createResource: (options: (typeof resources)[number]) => {
			resources.push(options)
			return reactive({
				data: { title: 'Portfolio', type: 'URL', question: '<p>Link.</p>' },
				loading: false,
				reload: vi.fn(),
			})
		},
		createDocumentResource: () =>
			reactive({ doc: null, reload: vi.fn(), setValue: { submit: vi.fn() } }),
	}
})

vi.mock('frappe-ui/experimental', () => ({
	InputLabel: defineComponent({ render: () => h('label') }),
}))
vi.mock('@/router', () => ({
	default: { push: routerPush, currentRoute },
}))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))
vi.mock('@/utils', () => ({ validateFile: vi.fn() }))

import Assignment from '@/components/Assignment.vue'

const handIn = async () => {
	const wrapper = mount(Assignment, {
		props: { assignmentID: 'ASG-1', showTitle: false },
		global: {
			provide: { $user: { data: { name: 'learner@example.com' } } },
			mocks: { __: (message: string) => message },
		},
	})
	await flushPromises()
	await wrapper.get('[data-testid="control"]').setValue('https://a.dev')
	await wrapper
		.findAll('button')
		.find((b) => b.text() === 'Submit')!
		.trigger('click')
	await flushPromises()
}

beforeEach(() => {
	resources.length = 0
	call.mockReset()
	call.mockResolvedValue({ name: 'SUB-1' })
	routerPush.mockReset()
})

describe('an assignment opened from a batch', () => {
	it('asks for its window, hands in and stays in that batch', async () => {
		currentRoute.value.query = { batch: 'aiml-c' }
		await handIn()

		const loaded = resources.find((r) => r.url.endsWith('get_assignment'))
		expect(loaded?.params?.batch).toBe('aiml-c')
		expect(call).toHaveBeenCalledWith(
			'frappe.client.insert',
			expect.objectContaining({ batch: 'aiml-c' })
		)
		expect(routerPush.mock.calls[0][0].query.batch).toBe('aiml-c')
	})

	it('leaves the batch to the server when opened from elsewhere', async () => {
		currentRoute.value.query = {}
		await handIn()

		expect(call.mock.calls[0][1].batch).toBeUndefined()
	})
})
