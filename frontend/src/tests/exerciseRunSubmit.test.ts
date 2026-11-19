// fork: Run tries the code on the visible test cases in the browser and saves
// nothing; Submit is graded on the server on the hidden cases (exercise_grading.py).
// The page's mocks are those of embeddedExerciseSubmission.test.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, reactive } from 'vue'

const {
	call,
	routerPush,
	collectOutputs,
	runner,
	documentCache,
	saved,
	toast,
	markLessonProgress,
} = vi.hoisted(() => ({
	markLessonProgress: vi.fn(),
	documentCache: new Map<string, { reload: () => void }>(),
	// The rows the server's own run stored, which reload() hands back.
	saved: {
		rows: [] as Record<string, unknown>[],
		doc: {} as Record<string, unknown>,
	},
	toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
	runner: { url: '' },
	call: vi.fn(),
	routerPush: vi.fn(),
	collectOutputs: vi.fn(async () => ({ outputs: ['5'], elapsed: [0.1] })),
}))

vi.mock('frappe-ui', () => ({
	Badge: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('span', slots.default?.()),
	}),
	Button: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('button', slots.default?.()),
	}),
	call: (...args: unknown[]) => call(...args),
	// reload() lands the saved row, owned by the learner, as the server would.
	// Cached by name, as frappe-ui's documentResource.js does.
	createDocumentResource: (options: { name: string }) => {
		if (documentCache.has(options.name)) return documentCache.get(options.name)
		const resource = reactive({
			doc: null as Record<string, unknown> | null,
			name: options.name,
			reload: () => {},
		})
		resource.reload = () => {
			resource.doc = {
				name: resource.name,
				owner: 'learner@example.com',
				status: 'Passed',
				code: 'print(1)',
				test_cases: saved.rows,
				...saved.doc,
			}
		}
		documentCache.set(options.name, resource)
		return resource
	},
	Skeleton: defineComponent({ render: () => h('div') }),
	toast,
	usePageMeta: vi.fn(),
}))

vi.mock('@/router', () => ({
	default: {
		push: routerPush,
		currentRoute: { value: { query: {} } },
	},
}))
vi.mock('@/components/ProgrammingExercises/ExerciseWorkspace.vue', () => ({
	default: defineComponent({
		inheritAttrs: false,
		props: { results: Array, canSubmit: Boolean },
		emits: ['run', 'run-only', 'reset'],
		setup: (props, { emit, slots }) => {
			return () => [
				h('button', { 'data-testid': 'run', onClick: () => emit('run-only') }),
				h('button', { 'data-testid': 'submit', onClick: () => emit('run') }),
				h('span', { 'data-testid': 'can-submit' }, String(props.canSubmit)),
				h(
					'span',
					{ 'data-testid': 'results' },
					(props.results as { idx: number; status: string }[] | undefined)
						?.map((row) => `${row.idx}:${row.status}`)
						.join(','),
				),
				slots.editor?.(),
			]
		},
	}),
}))
vi.mock('@/components/ProgrammingExercises/ExerciseCodeEditor.vue', () => ({
	default: defineComponent({
		props: ['modelValue', 'readonly'],
		setup: (props) => () =>
			h(
				'pre',
				{ 'data-testid': 'code', 'data-readonly': String(!!props.readonly) },
				props.modelValue,
			),
	}),
}))
vi.mock('@/components/Layouts/pages/PageHeader.vue', () => ({
	default: defineComponent({
		render: () => h('div', { 'data-testid': 'page-header' }),
	}),
}))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ brand: { favicon: '' } }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({
		settings: {
			data: { livecode_url: runner.url },
			promise: Promise.resolve(),
		},
	}),
}))
vi.mock('@/utils', () => ({ openSettings: vi.fn() }))
vi.mock('@/utils/dialogs', () => ({
	createDialog: vi.fn(),
	isDialogOpen: () => false,
}))
vi.mock('@/utils/basePath', () => ({ getLmsRoute: (p: string) => `/lms/${p}` }))
vi.mock('@/utils/markLessonProgress', () => ({ markLessonProgress }))
vi.mock(
	'@/pages/ProgrammingExercises/exerciseRunFlow',
	async (importOriginal) => ({
		...(await importOriginal<object>()),
		collectOutputs,
		// These tests are about a run, so they run with the pause off.
		RUNS_PAUSED: false,
	}),
)

import ProgrammingExerciseSubmission from '@/pages/ProgrammingExercises/ProgrammingExerciseSubmission.vue'

const exercise = {
	name: 'EX-1',
	title: 'Two sum',
	language: 'Python',
	problem_statement: '<p>Add two integers.</p>',
	starter_code: null,
	test_cases: [
		{ idx: 1, input: '2 3', hidden: 0, expected_output: '5' },
		{ idx: 2, input: '4 4', hidden: 1, expected_output: null },
	],
}

const CREATE = 'lms.lms.api.create_programming_exercise_submission'

let wrappers: VueWrapper[] = []
let block: HTMLDivElement

const mountEmbedded = async (
	user: unknown = { data: { name: 'learner@example.com' } },
	embedded = true,
	submissionID = 'new',
) => {
	const host = document.createElement('div')
	block.append(host)
	const wrapper = mount(ProgrammingExerciseSubmission, {
		props: { exerciseID: 'EX-1', submissionID, embedded },
		attachTo: host,
		global: {
			provide: { $user: user },
			mocks: { __: (value: string) => value },
		},
	})
	wrappers.push(wrapper)
	await flushPromises()
	document.head
		.querySelectorAll('script[src$="livecode.js"]')
		.forEach((script) => script.dispatchEvent(new Event('load')))
	await flushPromises()
	return wrapper
}

const scoredRun = [{ idx: 1, status: 'Passed', output: '5' }]

const runCode = async (wrapper: VueWrapper) => {
	await wrapper.get('[data-testid="workspace"]').trigger('click')
	await flushPromises()
}

beforeEach(() => {
	documentCache.clear()
	saved.rows = []
	saved.doc = {}
	toast.success.mockClear()
	toast.warning.mockClear()
	call.mockReset()
	call.mockImplementation((method: string) => {
		if (method === 'lms.lms.api.get_programming_exercise')
			return Promise.resolve(exercise)
		if (method === CREATE) return Promise.resolve('SUB-1')
		if (method === 'lms.lms.api.evaluate_programming_exercise')
			return Promise.resolve(scoredRun)
		return Promise.resolve()
	})
	routerPush.mockReset()
	markLessonProgress.mockReset()
	collectOutputs.mockClear()
	localStorage.clear()
	document.head
		.querySelectorAll('script[src$="livecode.js"]')
		.forEach((script) => script.remove())
	block = document.createElement('div')
	block.setAttribute('data-assessment-block', '')
	document.body.append(block)
})

afterEach(() => {
	for (const wrapper of wrappers) wrapper.unmount()
	wrappers = []
	document.body.replaceChildren()
})

const EVALUATE = 'lms.lms.api.evaluate_programming_exercise'
const methods = () => call.mock.calls.map(([method]) => method)
const press = async (wrapper: VueWrapper, id: string) => {
	await wrapper.get(`[data-testid="${id}"]`).trigger('click')
	await flushPromises()
}

describe('Run and Submit on a programming exercise (fork)', () => {
	it('runs the visible cases only, scores them here and saves nothing', async () => {
		const wrapper = await mountEmbedded()

		await press(wrapper, 'run')
		await press(wrapper, 'run')

		expect(collectOutputs).toHaveBeenCalledTimes(2)
		const cases = collectOutputs.mock.calls[0][0].cases
		expect(cases.map((row: { idx: number }) => row.idx)).toEqual([1])
		expect(wrapper.get('[data-testid="results"]').text()).toBe('1:Passed')
		expect(methods()).not.toContain(CREATE)
		expect(methods()).not.toContain(EVALUATE)
	})

	it('marks a visible case failed when its output differs', async () => {
		collectOutputs.mockResolvedValueOnce({ outputs: ['6'], elapsed: [0.1] })
		const wrapper = await mountEmbedded()

		await press(wrapper, 'run')

		expect(wrapper.get('[data-testid="results"]').text()).toBe('1:Failed')
	})

	it('sends Submit to the server without a run here', async () => {
		const wrapper = await mountEmbedded()

		await press(wrapper, 'submit')

		expect(collectOutputs).not.toHaveBeenCalled()
		expect(methods()).toContain(CREATE)
		expect(toast.success).toHaveBeenCalled()
	})

	it('keeps the graded rows out of the Run panel after a submit', async () => {
		saved.rows = [
			{
				idx: 2,
				input: '4 4',
				output: '8',
				expected_output: null,
				status: 'Passed',
			},
		]
		const wrapper = await mountEmbedded()

		await press(wrapper, 'run')
		await press(wrapper, 'submit')

		expect(wrapper.get('[data-testid="results"]').text()).toBe('1:Passed')
	})

	it('runs on Mod+Enter without submitting', async () => {
		await mountEmbedded()
		block.querySelector('[data-testid="run"]')!.dispatchEvent(
			new KeyboardEvent('keydown', {
				key: 'Enter',
				ctrlKey: true,
				bubbles: true,
			}),
		)
		await flushPromises()

		expect(collectOutputs).toHaveBeenCalledTimes(1)
		expect(methods()).not.toContain(CREATE)
	})

	it("shows staff each graded case of someone else's submission", async () => {
		const graded = [
			{
				idx: 2,
				hidden: 1,
				input: '4 4',
				expected_output: '8',
				output: '9',
				status: 'Failed',
			},
		]
		const base = call.getMockImplementation()!
		call.mockImplementation((method: string, args: unknown) =>
			method === 'lms.lms.exercise_grading.get_graded_cases'
				? Promise.resolve(graded)
				: base(method, args),
		)
		const wrapper = await mountEmbedded(
			{ data: { name: 'staff@example.com' } },
			false,
			'SUB-9',
		)

		expect(methods()).toContain('lms.lms.exercise_grading.get_graded_cases')
		expect(wrapper.get('[data-testid="results"]').text()).toBe('2:Failed')
	})

	it('never asks for the graded cases on the learner’s own submission', async () => {
		await mountEmbedded(
			{ data: { name: 'learner@example.com' } },
			false,
			'SUB-9',
		)

		expect(methods()).not.toContain('lms.lms.exercise_grading.get_graded_cases')
	})

	it('offers no Submit in an author preview', async () => {
		const host = document.createElement('div')
		block.append(host)
		const wrapper = mount(ProgrammingExerciseSubmission, {
			props: { exerciseID: 'EX-1', submissionID: 'new', preview: true },
			attachTo: host,
			global: {
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (value: string) => value },
			},
		})
		wrappers.push(wrapper)
		await flushPromises()

		expect(wrapper.get('[data-testid="can-submit"]').text()).toBe('false')
	})
})
