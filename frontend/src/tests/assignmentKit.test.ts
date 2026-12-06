// An Assignment Kit in the UI (ASSIGNMENT_KIT_SPEC.md §2, §4): the form's kit
// section, the learner's panel, and the assignment page around them.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const state = vi.hoisted(() => ({
	data: {} as Record<string, unknown>, // a resource's data, by its url
	doc: null as Record<string, unknown> | null,
	submitted: [] as { url: string; params: unknown }[],
}))

const plain = vi.hoisted(() => (tag: string) => {
	const { defineComponent, h } = require('vue')
	return defineComponent({
		setup:
			(_p: unknown, { slots }: any) =>
			() =>
				h(tag, slots.default?.()),
	})
})

// Renders its props as data attributes, so a test reads what it was given.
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
							`data-${k.toLowerCase()}`,
							String((p as any)[k]),
						]),
					),
				}),
		}),
	}
})

vi.mock('frappe-ui', () => ({
	Alert: defineComponent({
		props: ['title', 'description'],
		setup: (p) => () => h('div', { role: 'alert' }, [p.title, p.description]),
	}),
	Badge: plain('span'),
	KeyboardShortcut: plain('span'),
	Button: plain('button'),
	ErrorMessage: plain('span'),
	FormControl: defineComponent({
		props: ['label', 'modelValue', 'type', 'options'],
		setup: (p) => () =>
			h(
				'div',
				{ 'data-testid': 'field', 'data-value': String(p.modelValue) },
				p.label,
			),
	}),
	FileUploader: defineComponent({
		props: ['uploadEndpoint'],
		setup:
			(p, { slots }) =>
			() =>
				h(
					'div',
					{
						'data-testid': 'uploader',
						'data-endpoint': p.uploadEndpoint ?? 'upload_file',
					},
					slots.default?.({
						uploading: false,
						progress: 0,
						openFileSelector: () => {},
						error: null,
					}),
				),
	}),
	Skeleton: plain('div'),
	Tooltip: plain('div'),
	call: vi.fn(),
	toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
	createResource: (options: any) => {
		const resource = reactive({
			data: state.data[options.url] ?? null,
			loading: false,
			error: null,
			reload: vi.fn(() => {
				// What the server answers now, as a request would.
				if (options.url in state.data) resource.data = state.data[options.url]
				if (resource.data)
					queueMicrotask(() => options.onSuccess?.(resource.data))
			}),
			submit: vi.fn(() =>
				state.submitted.push({
					url: options.url,
					params: options.makeParams?.(),
				}),
			),
		})
		// Answered after setup, as a request would be.
		if (options.auto && resource.data)
			queueMicrotask(() => options.onSuccess?.(resource.data))
		return resource
	},
	createDocumentResource: () =>
		reactive({
			doc: state.doc,
			reload: vi.fn(),
			setValue: { submit: vi.fn() },
		}),
}))
vi.mock('@/router', () => ({
	default: { push: vi.fn(), currentRoute: { value: { query: {} } } },
}))
vi.mock('@/utils', () => ({
	validateFile: vi.fn(),
	assignmentVideoExtensions: ['mp4', 'mov'],
}))
vi.mock('@/composables/useGradingLock', () => ({
	useGradingLock: () => ({ locked: false, graderName: null, opensOn: null }),
}))
vi.mock('@/components/RubricPreview.vue', () => probe('rubric-preview', []))
vi.mock('@/components/RichTextEditor.vue', () => probe('editor', []))
vi.mock('@/components/AssignmentKitReviewNotes.vue', () =>
	probe('kit-review-notes', ['submission']),
)

import AssignmentKitPanel from '@/components/AssignmentKitPanel.vue'
import AssignmentKitSettings from '@/components/AssignmentKitSettings.vue'
import RubricGrading from '@/components/RubricGrading.vue'

const translate = (message: string) => (globalThis as any).__(message)
const hourAgo = () => new Date(Date.now() - 3600_000).toISOString()
const tomorrow = () => new Date(Date.now() + 86400_000).toISOString()

afterEach(() => {
	state.data = {}
	state.doc = null
	state.submitted = []
})

const buttons = (wrapper: any) =>
	wrapper.findAll('button').map((b: any) => b.text())

// Download kit goes to the endpoint by setting the location, as the submissions page does.
const stubLocation = () => {
	const location = { href: '' }
	vi.stubGlobal('location', location)
	return location
}

describe("the assignment form's kit section", () => {
	const mountSettings = async (doc: Record<string, unknown>) => {
		state.data['frappe.client.get'] = {
			kit_source: '/private/files/base.zip',
			kit: '/private/files/kit.zip',
			kit_instruction_file: 'instructions.ipynb',
			additional_submission_files:
				'[{"path": "output/results.csv", "expected_to_match": true, "generated": true}, {"path": "notes.md"}]',
			grading_method: 'Manual',
			...doc,
		}
		state.data['lms.lms.assignment_kit.kit.get_kit_files'] = {
			files: [
				{ path: 'instructions.ipynb', size: 2048 },
				{ path: 'answer_key.txt', size: 12 },
			],
			choices: ['instructions.ipynb'],
			answer_like: ['answer_key.txt'],
		}
		const wrapper = mount(AssignmentKitSettings, {
			props: { assignmentID: 'ASG 1' },
			global: { mocks: { __: translate } },
		})
		await flushPromises()
		return wrapper
	}

	it("shows the kit's files, its answer-like names and the paths always submitted", async () => {
		const wrapper = await mountSettings({})
		const contents = wrapper.get('[data-testid="kit-contents"]')
		expect(contents.text()).toContain('What students will get (2 files)')
		expect(contents.text()).toContain('2.0 KB')
		expect(contents.get('[role="alert"]').text()).toContain('answer_key.txt')
		const text = wrapper.text()
		expect(text).toContain('instructions.ipynb')
		expect(text).toContain('instructions.pdf')
		expect(buttons(wrapper)).toContain('Replace the base kit')
		expect(
			wrapper.get('[data-testid="uploader"]').attributes('data-endpoint'),
		).toBe(
			'/api/method/lms.lms.assignment_kit.kit.upload_base_kit?assignment=ASG%201',
		)
	})

	it('asks for a test kit and limits only for Automatic grading', async () => {
		expect(buttons(await mountSettings({}))).not.toContain(
			'Upload the test kit',
		)
		const automatic = await mountSettings({ grading_method: 'Automatic' })
		expect(buttons(automatic)).toContain('Upload the test kit')
		expect(automatic.text()).toContain('Time limit, minutes')
		expect(automatic.text()).toContain('environment.yml')
		const madeByNotebook = (w: any) =>
			w
				.findAll('[data-testid="field"]')
				.filter((f: any) => f.text().includes('Made by the notebook'))
		expect(madeByNotebook(automatic)).toHaveLength(2)
		expect(madeByNotebook(automatic)[0].attributes('data-value')).toBe('true')
		expect(madeByNotebook(await mountSettings({}))).toHaveLength(0)
		expect(automatic.text()).not.toContain('Automatic part marks')
		const mixed = await mountSettings({ grading_method: 'Manual + Automatic' })
		expect(buttons(mixed)).toContain('Upload the test kit')
		expect(madeByNotebook(mixed)).toHaveLength(2)
		expect(mixed.text()).toContain('Automatic part marks')
	})

	it('saves every kit field together', async () => {
		const wrapper = await mountSettings({
			grading_method: 'Manual + Automatic',
			test_marks: 4,
			test_kit: '/private/files/t.zip',
		})
		await wrapper
			.findAll('button')
			.find((b) => b.text() === 'Save kit')!
			.trigger('click')
		const saved = state.submitted.find(
			(s) => s.url === 'frappe.client.set_value',
		)!.params as any
		expect(saved.name).toBe('ASG 1')
		expect(saved.fieldname).toMatchObject({
			kit_source: '/private/files/base.zip',
			kit_instruction_file: 'instructions.ipynb',
			grading_method: 'Manual + Automatic',
			test_marks: 4,
			test_kit: '/private/files/t.zip',
		})
		expect(JSON.parse(saved.fieldname.additional_submission_files)).toEqual([
			{ path: 'output/results.csv', expected_to_match: true, generated: true },
			{ path: 'notes.md', expected_to_match: false, generated: false },
		])
	})

	it('downloads the built kit', async () => {
		const location = stubLocation()
		const wrapper = await mountSettings({})
		await wrapper
			.findAll('button')
			.find((b) => b.text() === 'Download kit')!
			.trigger('click')
		expect(location.href).toBe(
			'/api/method/lms.lms.assignment_kit.kit.download_kit?assignment=ASG%201',
		)
	})
})

describe("the learner's kit panel", () => {
	const mountPanel = (props: Record<string, unknown>) =>
		mount(AssignmentKitPanel, {
			props: { assignment: 'ASG 1', submission: 'new', ...props },
			global: { mocks: { __: translate } },
		})

	it('downloads the kit and says how to submit while open', async () => {
		const location = stubLocation()
		const wrapper = mountPanel({})
		expect(wrapper.text()).toContain('python submit.py')
		await wrapper.get('button').trigger('click')
		expect(location.href).toBe(
			'/api/method/lms.lms.assignment_kit.kit.download_kit?assignment=ASG%201',
		)
	})

	it('says when submission closed, and still offers the kit, after the deadline', () => {
		const wrapper = mountPanel({
			closed: true,
			schedule: {
				enable_scheduling: 1,
				schedule_start: hourAgo(),
				schedule_end: hourAgo(),
			},
		})
		expect(wrapper.get('[data-testid="kit-closed"]').text()).toMatch(
			/^Submission closed on .+ at .+\.$/,
		)
		expect(wrapper.get('button').text()).toContain('Download kit')
		expect(wrapper.text()).not.toContain('submit.py')
	})

	it("shows the learner's test outcomes once there are any", () => {
		state.data['lms.lms.assignment_kit.grading.get_test_results'] = {
			score: 7.5,
			max_marks: 10,
			tests: [
				{ name: 'test_a', outcome: 'passed' },
				{ name: 'test_b', outcome: 'failed' },
			],
		}
		const results = mountPanel({ submission: 'SUB 1' }).get(
			'[data-testid="kit-test-results"]',
		)
		expect(results.text()).toContain('Automatic tests: 7.5 of 10')
		expect(results.findAll('li').map((li) => li.text())).toEqual([
			'test_a',
			'test_b',
		])
	})

	it('keeps them back while the batch is still being graded', () => {
		state.data['lms.lms.assignment_kit.grading.get_test_results'] = {
			score: 7.5,
			max_marks: 10,
			tests: [{ name: 'test_a', outcome: 'passed' }],
		}
		const wrapper = mountPanel({ submission: 'SUB 1', resultsHeld: true })
		expect(wrapper.find('[data-testid="kit-test-results"]').exists()).toBe(
			false,
		)
	})
})

describe('the assignment page for a kit', () => {
	const mountPage = async (
		assignment: Record<string, unknown>,
		{ submission = 'new', user = {} as Record<string, unknown> } = {},
	) => {
		vi.doMock('@/components/AssignmentKitPanel.vue', () =>
			probe('kit-panel', ['closed']),
		)
		vi.resetModules()
		const { default: Assignment } = await import('@/components/Assignment.vue')
		state.data = { 'lms.lms.utils.get_assignment': assignment }
		const wrapper = mount(Assignment, {
			props: { assignmentID: 'ASG 1', submissionName: submission },
			global: {
				provide: { $user: { data: { name: 'learner@example.com', ...user } } },
				mocks: { __: translate },
			},
		})
		await flushPromises()
		return wrapper
	}

	it('has no answer box or Submit button: submit.py hands it in', async () => {
		const text = await mountPage({
			title: 'W',
			type: 'Text',
			question: '<p>Q</p>',
		})
		expect(text.find('[data-testid="editor"]').exists()).toBe(true)
		expect(buttons(text)).toContain('Submit')
		const kit = await mountPage({
			title: 'W',
			type: 'Assignment Kit',
			question: '<p>Q</p>',
		})
		expect(kit.find('[data-testid="editor"]').exists()).toBe(false)
		expect(buttons(kit)).not.toContain('Submit')
		expect(kit.get('[data-testid="kit-panel"]').attributes('data-closed')).toBe(
			'false',
		)
	})

	it("closes the learner's panel after the deadline, in place of the page's notice", async () => {
		const wrapper = await mountPage({
			title: 'W',
			type: 'Assignment Kit',
			question: '<p>Q</p>',
			enable_scheduling: 1,
			schedule_start: hourAgo(),
			schedule_end: hourAgo(),
		})
		expect(
			wrapper.get('[data-testid="kit-panel"]').attributes('data-closed'),
		).toBe('true')
		expect(wrapper.find('[role="alert"]').exists()).toBe(false)
	})

	it('gives a grader no kit panel', async () => {
		state.doc = {
			owner: 'learner@example.com',
			status: 'Not Graded',
			member_name: 'L',
		}
		const wrapper = await mountPage(
			{
				title: 'W',
				type: 'Assignment Kit',
				question: '<p>Q</p>',
				schedule_end: tomorrow(),
			},
			{ submission: 'SUB 1', user: { is_moderator: true } },
		)
		expect(wrapper.find('[data-testid="kit-panel"]').exists()).toBe(false)
	})
})

describe('Manual + Automatic, for graders', () => {
	const review = async (data: Record<string, unknown>) => {
		// The real one: the page tests above stand it in.
		const { default: AssignmentKitReviewNotes } = await vi.importActual<any>(
			'@/components/AssignmentKitReviewNotes.vue',
		)
		state.data['lms.lms.assignment_kit.review.get_kit_review'] = {
			automatic: true,
			mixed: true,
			auto_status: 'Done',
			auto_score: 2,
			tests_max: 4,
			max_marks: 10,
			graded_by: 'Person',
			...data,
		}
		const wrapper = mount(AssignmentKitReviewNotes, {
			props: { submission: 'SUB 1' },
			global: { mocks: { __: translate } },
		})
		await flushPromises()
		return wrapper
	}

	it('shows a Grade made in the panel at once', async () => {
		const wrapper = await review({ waiting_for: '', auto_status: '' })
		expect(wrapper.find('[data-testid="kit-waiting"]').exists()).toBe(false)
		state.data['lms.lms.assignment_kit.review.get_kit_review'] = {
			...state.data['lms.lms.assignment_kit.review.get_kit_review'],
			waiting_for: 'tests',
		}
		await wrapper.setProps({ modified: '2026-12-08 21:03:00' }) // the Grade saved the submission
		await flushPromises()
		expect(wrapper.get('[data-testid="kit-waiting"]').text()).toContain(
			'once the tests have run',
		)
	})

	it('scores the tests out of their own part, and says what the grade waits for', async () => {
		const manualFirst = await review({ waiting_for: 'tests', auto_status: '' })
		expect(manualFirst.get('[data-testid="kit-waiting"]').text()).toContain(
			'once the tests have run',
		)
		const testsFirst = await review({ waiting_for: 'manual' })
		expect(testsFirst.text()).toContain('— 2 / 4')
		expect(testsFirst.get('[data-testid="kit-waiting"]').text()).toContain(
			'Grade the manual part',
		)
		expect(testsFirst.text()).not.toContain('marks kept at') // nothing is kept over the tests
		expect(
			(await review({ waiting_for: '' }))
				.find('[data-testid="kit-waiting"]')
				.exists(),
		).toBe(false)
	})

	it('grades the manual part by marks, out of its own max', async () => {
		const { call, toast } = await import('frappe-ui')
		vi.mocked(call).mockResolvedValueOnce({ status: 'Not Graded' }) // waits for the tests
		const { default: AssignmentObtainedMarks } =
			await import('@/components/AssignmentObtainedMarks.vue')
		const wrapper = mount(AssignmentObtainedMarks, {
			props: {
				assignment: {
					max_marks: 10,
					grading_method: 'Manual + Automatic',
					test_marks: 4,
				},
				submission: reactive({
					name: 'SUB 1',
					status: 'Not Graded',
					obtained_marks: 2, // the tests' part so far
					manual_marks: 3,
				}),
				resource: { reload: vi.fn() },
			},
			global: { mocks: { __: translate } },
		})
		const field = wrapper.get('[data-testid="assignment-obtained-marks"]')
		expect(field.text()).toBe('Manual part (out of 6)')
		expect(field.attributes('data-value')).toBe('3')
		await wrapper.get('[data-testid="assignment-grade"]').trigger('click')
		expect(call).toHaveBeenCalledWith('lms.lms.grading.grade_submission', {
			submission: 'SUB 1',
			obtained_marks: 3,
		})
		await flushPromises()
		expect(toast.success).toHaveBeenLastCalledWith(
			'Manual part graded. The grade is complete once the tests have run.',
		)
	})

	it("shows the rubric's marks out of the rubric's own total", () => {
		const level = (key: string, marks: number) => ({
			key,
			label: key,
			description: key,
			marks,
		})
		const wrapper = mount(RubricGrading, {
			props: {
				assignment: {
					use_rubric: 1,
					max_marks: 10,
					rubric: {
						criteria: [
							{
								key: 'c1',
								question: 'Q1',
								levels: [level('a', 0), level('b', 4)],
							},
							{
								key: 'c2',
								question: 'Q2',
								levels: [level('c', 0), level('d', 2)],
							},
						],
					},
				},
				submission: reactive({ name: 'SUB 1', status: 'Not Graded' }),
			},
			global: { mocks: { __: translate } },
		})
		expect(wrapper.get('[data-testid="rubric-marks"]').text()).toBe(
			'Marks: 0 / 6',
		)
	})
})
