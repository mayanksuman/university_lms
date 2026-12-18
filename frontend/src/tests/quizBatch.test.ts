// fork: a quiz in a lesson names its batch when it loads and when its tab is closed, and a
// learner in several of its batches is asked before it loads (lms/lms/submission_batch.py).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'

const QUIZ_URL = 'lms.lms.utils.get_quiz_with_questions'
const { loads, choices, currentRoute } = vi.hoisted(() => ({
	loads: [] as Record<string, unknown>[],
	choices: { value: [] as { name: string; title: string }[] },
	currentRoute: { value: { query: {} as Record<string, unknown> } },
}))

const quizFixture = {
	quiz: {
		name: 'quiz-a',
		title: 'Quiz A',
		duration: 1,
		show_answers: 0,
		max_attempts: 0,
		passing_percentage: 70,
		questions: [{ question: 'q1' }],
	},
	questions_by_name: {
		q1: {
			name: 'q1',
			question: 'Pick a',
			type: 'Choices',
			multiple: 0,
			option_1: 'a',
			option_2: 'b',
		},
	},
}

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	const createResource = (options: any) => {
		const resource: any = reactive({
			data: null,
			loading: false,
			reload: async () => {
				if (options.url !== QUIZ_URL) return resource.data
				loads.push(options.makeParams())
				await Promise.resolve()
				const raw = structuredClone(quizFixture)
				const transformed = options.transform?.(raw)
				resource.data = transformed === undefined ? raw : transformed
				options.onSuccess?.(raw)
				return resource.data
			},
			submit: vi.fn(),
			abort: vi.fn(),
			reset: () => {
				resource.data = null
			},
		})
		resource.fetch = resource.reload
		if (options.auto) void resource.reload()
		return resource
	}
	const passthrough = { template: '<div><slot /></div>' }
	return {
		createResource,
		call: () => Promise.resolve(choices.value),
		toast: { warning: vi.fn(), error: vi.fn(), success: vi.fn() },
		Button: {
			emits: ['click'],
			template: `<button @click="$emit('click')"><slot /></button>`,
		},
		Badge: passthrough,
		Checkbox: passthrough,
		Dialog: { props: ['open'], template: '<div v-if="open"><slot /></div>' },
		FormControl: passthrough,
		LoadingIndicator: passthrough,
		Progress: passthrough,
		Skeleton: passthrough,
	}
})

vi.mock('@/stores/user', () => ({
	usersStore: () => ({
		userResource: { data: { name: 'student@example.com' } },
	}),
}))
// Quiz.vue guards navigation away from a proctored attempt on the app router.
vi.mock('@/router', () => ({
	default: { push: vi.fn(), beforeEach: () => () => {}, currentRoute },
}))
vi.mock('@/components/AssessmentPlugin.vue', () => ({ default: {} }))
vi.mock('@/components/ProgressBar.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/ResponsiveListView.vue', () => ({
	default: { template: '<div><slot /></div>' },
}))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/utils/format', () => ({ timeAgo: (v: string) => v }))

import { Quiz } from '@/utils/quiz'

const sendBeacon = vi.fn(() => true)
let tools: Quiz[] = []

const renderQuizBlock = async (): Promise<Quiz> => {
	const tool = new Quiz({ data: { quiz: 'quiz-a' }, readOnly: true })
	document.body.append(tool.render())
	tools.push(tool)
	await flushPromises()
	return tool
}

const startButton = (tool: Quiz) =>
	Array.from(tool.wrapper.querySelectorAll('button')).find(
		(button) => button.textContent?.trim() === 'Start Quiz'
	)

const CSRF_TOKEN = 'test-csrf-token'

const beaconOnPageHide = async (): Promise<URLSearchParams> => {
	const tool = await renderQuizBlock()
	startButton(tool)!.click()
	await flushPromises()

	window.dispatchEvent(new Event('pagehide'))

	expect(sendBeacon).toHaveBeenCalledTimes(1)
	return (sendBeacon.mock.calls[0] as unknown as [string, URLSearchParams])[1]
}

beforeEach(() => {
	loads.length = 0
	choices.value = []
	currentRoute.value.query = {}
	window.history.replaceState({}, '', '/')
	sendBeacon.mockClear()
	Object.assign(navigator, { sendBeacon })
	Object.assign(window, { translatedMessages: {}, csrf_token: CSRF_TOKEN })
	localStorage.clear()
	vi.useFakeTimers()
})

afterEach(() => {
	for (const tool of tools) tool.destroy()
	tools = []
	document.body.replaceChildren()
	delete window.csrf_token
	vi.useRealTimers()
})

describe('the batch of a quiz in a lesson', () => {
	it('is named when the quiz loads and when its tab is closed', async () => {
		currentRoute.value.query = { batch: 'aiml-c' }
		window.history.replaceState({}, '', '/?batch=aiml-c')
		choices.value = [
			{ name: 'aiml-c', title: 'Section C' },
			{ name: 'aiml-d', title: 'Section D' },
		]
		const body = await beaconOnPageHide()

		expect(loads[0].batch).toBe('aiml-c')
		expect(body.get('batch')).toBe('aiml-c')
	})

	it('is asked for before the quiz loads', async () => {
		choices.value = [
			{ name: 'aiml-c', title: 'Section C' },
			{ name: 'aiml-d', title: 'Section D' },
		]
		const tool = await renderQuizBlock()

		expect(tool.wrapper.querySelector('[data-testid="ask-batch"]')).toBeTruthy()
		expect(loads).toEqual([])
	})

	it('is left out of the beacon when there is none', async () => {
		expect((await beaconOnPageHide()).has('batch')).toBe(false)
	})
})
