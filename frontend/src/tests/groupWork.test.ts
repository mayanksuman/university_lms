// Group work for a learner (lms/lms/group_work.py): only the captain submits, with
// every member's contribution; the others read.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ fetch: vi.fn(), call: vi.fn() }))

vi.mock('@/utils/markLessonProgress', () => ({ markLessonProgress: vi.fn() }))
vi.mock('vue-router', async (actual) => ({
	...(await actual<typeof import('vue-router')>()),
	useRoute: () => ({ params: {} }),
}))
vi.mock('frappe-ui', async () => {
	const { reactive, defineComponent, h } = await import('vue')
	const passthrough = (tag: string) =>
		defineComponent({
			setup:
				(_p, { slots, attrs }) =>
				() =>
					h(tag, attrs, slots.default?.()),
		})
	return {
		createResource: (options: { url: string; makeParams?: () => unknown }) => {
			const resource = reactive({
				data: null as unknown,
				reload: async () => {
					resource.data = await api.fetch(options.url, options.makeParams?.())
				},
			})
			resource.reload()
			return resource
		},
		call: api.call,
		toast: { success: vi.fn(), error: vi.fn() },
		Alert: passthrough('div'),
		ErrorMessage: passthrough('div'),
		FileUploader: passthrough('div'),
		Button: defineComponent({
			props: { disabled: Boolean },
			emits: ['click'],
			setup:
				(props, { emit, attrs, slots }) =>
				() =>
					h(
						'button',
						{
							...attrs,
							disabled: props.disabled,
							onClick: () => emit('click'),
						},
						slots.default?.(),
					),
		}),
		FormControl: defineComponent({
			props: { modelValue: { type: String, default: '' } },
			emits: ['update:modelValue'],
			setup:
				(props, { emit, attrs }) =>
				() =>
					h('textarea', {
						...attrs,
						value: props.modelValue,
						onInput: (e: Event) =>
							emit(
								'update:modelValue',
								(e.target as HTMLTextAreaElement).value,
							),
					}),
		}),
	}
})

import GroupWork from '@/components/GroupWork.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}
;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s

const group = (isCaptain: boolean) => ({
	group: 'Team A',
	is_captain: isCaptain,
	captain_name: 'Sam',
	members: [
		{
			member: 'sam@x',
			member_name: 'Sam',
			roll_number: '101',
			captain: true,
			contribution: '',
		},
		{
			member: 'sia@x',
			member_name: 'Sia',
			roll_number: '102',
			captain: false,
			contribution: '',
		},
	],
	submitted_by: null,
	submitted_on: null,
	answer: null,
	attachment: null,
	evaluator_annotations: null,
	submission: null,
	graded: false,
	max_individual_marks: 2,
	result: null,
})

const mountWork = () =>
	mount(GroupWork, {
		props: {
			assignmentID: 'essay',
			assignment: { type: 'URL', enable_scheduling: 0 },
		},
		global: {
			mocks: { __: (s: string) => s },
			stubs: {
				RichTextEditor: true,
				AssignmentPdfReview: true,
				ResultHeldNotice: true,
			},
		},
	})

describe('GroupWork', () => {
	it('lets the captain submit once every member has a contribution', async () => {
		api.fetch.mockResolvedValue(group(true))
		api.call.mockResolvedValue('ASG-SUB-1')
		const work = mountWork()
		await flushPromises()
		const submit = work.get('[data-testid="group-submit"]')
		expect(submit.attributes('disabled')).toBeDefined()
		const [url, sam, sia] = work.findAll('textarea')
		await url.setValue('https://example.org/ours')
		await sam.setValue('Wrote it')
		expect(submit.attributes('disabled')).toBeDefined()
		await sia.setValue('Tested it')
		expect(submit.attributes('disabled')).toBeUndefined()
		await submit.trigger('click')
		await flushPromises()
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.group_work.submit_group_work',
			{
				assignment: 'essay',
				contributions: { 'sam@x': 'Wrote it', 'sia@x': 'Tested it' },
				answer: 'https://example.org/ours',
				attachment: null,
			},
		)
	})

	it('shows a group-mate the captain and nothing to submit', async () => {
		api.fetch.mockResolvedValue(group(false))
		const work = mountWork()
		await flushPromises()
		expect(work.text()).toContain(
			'Captain: Sam. Only they can submit the work.',
		)
		expect(work.find('[data-testid="group-submit"]').exists()).toBe(false)
	})
})
