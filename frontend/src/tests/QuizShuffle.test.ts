// Shuffle-path coverage for Quiz.vue. Separate file so the existing suite in
// Quiz.test.ts can keep its unshuffled fixture; the two share the frappe-ui
// mock, which is already hoisted globally.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import Quiz from '@/components/Quiz.vue'

const resourceState = vi.hoisted(() => ({
	cache: new Map<string, any>(),
	submits: [] as string[],
	submitParams: {} as Record<string, any>,
	response: null as any,
	startAttempt: null as any,
}))

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')

	const createResource = (options: any) => {
		const key = options.cache ? JSON.stringify(options.cache) : null
		const cached = key ? resourceState.cache.get(key) : null
		if (cached) {
			if (cached.auto) void cached.reload()
			return cached
		}

		let resource: any
		const reload = vi.fn(async () => {
			resource.loading = true
			if (options.url === 'lms.lms.utils.get_quiz_with_questions') {
				await Promise.resolve()
				const raw = structuredClone(resourceState.response)
				const transformed = options.transform?.(raw)
				resource.data = transformed == null ? raw : transformed
				options.onSuccess?.(raw)
			}
			resource.loading = false
			return resource.data
		})

		resource = reactive({
			auto: options.auto,
			data: null,
			error: null,
			loading: false,
			reload,
			fetch: reload,
			submit: vi.fn(async (params?: unknown, submitOptions?: any) => {
				resourceState.submits.push(options.url)
				const callParams = options.makeParams?.(params) ?? params
				resourceState.submitParams[options.url] = callParams
				if (
					options.url ===
						'lms.lms.quiz_shuffle.start_quiz_attempt' &&
					resourceState.startAttempt
				) {
					resource.data = resourceState.startAttempt
					options.onSuccess?.(resourceState.startAttempt)
				}
				if (
					options.url === 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'
				) {
					// frappe-ui keeps the response as the resource's data.
					resource.data = { submission: 'SUB-1' }
					submitOptions?.onSuccess?.({ submission: 'SUB-1' })
				}
			}),
			reset: vi.fn(() => {
				resource.data = null
			}),
		})

		if (key) resourceState.cache.set(key, resource)
		if (options.auto) void reload()
		return resource
	}

	const empty = { template: '<div><slot /></div>' }
	return {
		createResource,
		call: vi.fn(),
		toast: { warning: vi.fn(), error: vi.fn() },
		Button: {
			props: { disabled: { type: Boolean, default: false } },
			emits: ['click'],
			template: `<button type="button" :disabled="disabled" @click="$emit('click')"><slot /></button>`,
		},
		Badge: empty,
		Checkbox: {
			props: ['modelValue'],
			template: '<div><slot name="label" /><slot /></div>',
		},
		RadioGroup: {
			props: ['modelValue', 'name'],
			emits: ['update:modelValue'],
			provide(this: any) {
				return {
					pickRadio: (value: unknown) =>
						this.$emit('update:modelValue', value),
				}
			},
			template: '<div><slot /></div>',
		},
		Radio: {
			props: ['value'],
			inject: ['pickRadio'],
			template:
				'<button type="button" class="radio-option" @click="pickRadio(value)"><slot name="label" /></button>',
		},
		Dialog: {
			props: ['open'],
			template: '<div v-if="open"><slot /></div>',
		},
		FormControl: empty,
		LoadingIndicator: empty,
		Progress: empty,
		Skeleton: empty,
	}
})

vi.mock('frappe-ui/experimental', () => ({
	ListView: { template: '<div><slot /></div>' },
}))

vi.mock('@/components/ProgressBar.vue', () => ({
	default: { template: '<div />' },
}))

vi.mock('@/utils/sanitizeRichHTML', () => ({
	sanitizeRichHTML: (value: string) => value,
}))

vi.mock('@/utils/format', () => ({ timeAgo: (v: string) => v }))

vi.stubGlobal('__', (v: string) => v)

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_match: string, index: number) =>
		String(args[index])
	)
}

const buildResponse = () => ({
	quiz: {
		name: 'QUIZ-1',
		title: 'Shuffle',
		duration: 0,
		passing_percentage: 70,
		shuffle_questions: 1,
		show_answers: 0,
		show_submission_history: 0,
		questions: [
			{ question: 'Q1', marks: 1 },
			{ question: 'Q2', marks: 1 },
			{ question: 'Q3', marks: 1 },
		],
	},
	questions_by_name: {
		Q1: {
			name: 'Q1',
			question: 'Q1 body',
			type: 'Choices',
			multiple: 0,
			option_1: 'A',
			is_correct_1: 1,
			option_2: 'B',
			option_3: 'C',
		},
		Q2: {
			name: 'Q2',
			question: 'Q2 body',
			type: 'Choices',
			multiple: 0,
			option_1: 'D',
			is_correct_1: 1,
			option_2: 'E',
		},
		Q3: {
			name: 'Q3',
			question: 'Q3 body',
			type: 'Choices',
			multiple: 0,
			option_1: 'F',
			is_correct_1: 1,
			option_2: 'G',
		},
	},
})

let mountedQuizzes = 0
const mountQuiz = () =>
	mount(Quiz, {
		props: { quizName: 'QUIZ-1' },
		global: {
			config: { idPrefix: `shuffle-${++mountedQuizzes}` },
			provide: { $user: { data: { name: 'learner@example.com' } } },
			mocks: { __: (v: string) => v },
		},
	})

beforeEach(() => {
	resourceState.cache.clear()
	resourceState.submits.length = 0
	resourceState.submitParams = {}
	resourceState.response = buildResponse()
	resourceState.startAttempt = null
	localStorage.clear()
})

describe('Quiz with shuffle on', () => {
	it('renders questions and MCQ options in the server-supplied order', async () => {
		resourceState.startAttempt = {
			seed: 7,
			question_order: ['Q3', 'Q1', 'Q2'],
			option_orders: { Q1: [3, 1, 2], Q2: [2, 1], Q3: [2, 1] },
		}
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()

		const questions = (wrapper.vm as any).questions
		expect(questions.map((row: any) => row.question)).toEqual([
			'Q3',
			'Q1',
			'Q2',
		])

		;(wrapper.vm as any).activeQuestion = 2
		await wrapper.vm.$nextTick()
		// Q1's options A, B, C render in the recorded slot order 3, 1, 2, each
		// after its key: the keys run A, B, C down the screen, as shown.
		expect(wrapper.text()).toContain('Q1 bodyACBACB')
		wrapper.unmount()
	})

	it('caches the order and leaves it to the server at submit', async () => {
		resourceState.startAttempt = {
			seed: 11,
			question_order: ['Q2', 'Q3', 'Q1'],
			option_orders: { Q2: [2, 1] },
		}
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()

		const stored = localStorage.getItem(
			'lms:quiz-attempt-order:learner@example.com:QUIZ-1'
		)
		expect(stored).toBeTruthy()
		expect(JSON.parse(stored!).question_order).toEqual(['Q2', 'Q3', 'Q1'])

		// The server kept the order it drew; the browser never sends one back.
		;(wrapper.vm as any).quizSubmission.submit({ violation_count: 0 })
		const payload = resourceState.submitParams[
			'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'
		]
		expect(payload).not.toHaveProperty('attempt_order')
		wrapper.unmount()
	})

	it('drops the cached order once the submission succeeds', async () => {
		resourceState.startAttempt = {
			seed: 21,
			question_order: ['Q2', 'Q1', 'Q3'],
			option_orders: {},
		}
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()

		const key = 'lms:quiz-attempt-order:learner@example.com:QUIZ-1'
		expect(localStorage.getItem(key)).toBeTruthy()

		await (wrapper.vm as any).createSubmission('manual')
		await flushPromises()

		expect(localStorage.getItem(key)).toBeNull()
		wrapper.unmount()
	})

	it('replays the cached order on a remount instead of asking the server again', async () => {
		localStorage.setItem(
			'lms:quiz-attempt-order:learner@example.com:QUIZ-1',
			JSON.stringify({
				seed: 99,
				question_order: ['Q1', 'Q3', 'Q2'],
				option_orders: {},
			})
		)
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()

		const questions = (wrapper.vm as any).questions
		expect(questions.map((row: any) => row.question)).toEqual([
			'Q1',
			'Q3',
			'Q2',
		])
		expect(resourceState.submits).not.toContain(
			'lms.lms.quiz_shuffle.start_quiz_attempt'
		)
		wrapper.unmount()
	})

	it('draws a fresh order on retake', async () => {
		resourceState.startAttempt = {
			seed: 31,
			question_order: ['Q3', 'Q2', 'Q1'],
			option_orders: {},
		}
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()
		await (wrapper.vm as any).createSubmission('manual')
		await flushPromises()

		resourceState.submits.length = 0
		resourceState.startAttempt = {
			seed: 32,
			question_order: ['Q1', 'Q2', 'Q3'],
			option_orders: {},
		}
		;(wrapper.vm as any).resetQuiz()
		await flushPromises()

		expect(resourceState.submits).toContain(
			'lms.lms.quiz_shuffle.start_quiz_attempt'
		)
		expect(
			(wrapper.vm as any).questions.map((row: any) => row.question)
		).toEqual(['Q1', 'Q2', 'Q3'])
		wrapper.unmount()
	})

	it('keeps the order when the quiz resets without a submission', async () => {
		resourceState.startAttempt = {
			seed: 41,
			question_order: ['Q2', 'Q1', 'Q3'],
			option_orders: {},
		}
		const wrapper = mountQuiz()
		await flushPromises()
		await flushPromises()
		resourceState.submits.length = 0

		// Quiz.vue resets on load when the quiz limits attempts.
		;(wrapper.vm as any).resetQuiz()
		await flushPromises()

		expect(resourceState.submits).not.toContain(
			'lms.lms.quiz_shuffle.start_quiz_attempt'
		)
		expect(
			localStorage.getItem('lms:quiz-attempt-order:learner@example.com:QUIZ-1')
		).toBeTruthy()
		wrapper.unmount()
	})
})
