// An Assignment Kit in the UI: the form's kit section, the learner's panel, the grader's
// notes, and the assignment page around them.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { answers, posted } from './helpers/fakeApi'

const push = vi.hoisted(() => vi.fn())
vi.mock('@/data', () => import('./helpers/fakeApi'))
vi.mock('@/router', () => ({
	default: { push, currentRoute: { value: { query: {} } } },
}))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: { template: '<div data-testid="editor" />' },
}))
vi.mock('@/components/AssignmentPdfReview.vue', () => ({
	default: { template: '<div data-testid="pdf" />' },
}))

import Assignment from '@/components/Assignment.vue'
import AssignmentKitPanel from '@/components/AssignmentKitPanel.vue'
import AssignmentKitReviewNotes from '@/components/AssignmentKitReviewNotes.vue'
import AssignmentKitSettings from '@/components/AssignmentKitSettings.vue'
import AssignmentMarksInput from '@/components/AssignmentMarksInput.vue'
import NextUngradedButton from '@/components/NextUngradedButton.vue'
import { forManualPart, gradedPart } from '@/utils/assignmentKit'

const KIT = 'lms.lms.assignment_kit'
const SUBMISSION =
	'lms.lms.doctype.lms_assignment_submission.lms_assignment_submission'
const global = {
	mocks: { __: globalThis.__ },
	directives: { safeHtml: {}, external: {} },
}

beforeEach(() => {
	for (const method of Object.keys(answers)) delete answers[method]
	posted.length = 0
	push.mockClear()
	window.history.replaceState({}, '', '/')
})

const clickOn = (wrapper: any, text: string) =>
	wrapper
		.findAll('button')
		.find((b: any) => b.text() === text)
		.trigger('click')

describe("the assignment form's kit section", () => {
	const mountSettings = async (doc: Record<string, unknown> = {}) => {
		answers['frappe.client.get'] = {
			kit_source: '/private/files/base.zip',
			kit: '/private/files/kit.zip',
			kit_instruction_file: 'instructions.ipynb',
			additional_submission_files:
				'[{"path": "output/results.csv", "expected_to_match": true, "generated": true}, {"path": "notes.md"}]',
			grading_method: 'Manual',
			...doc,
		}
		answers['frappe.client.set_value'] = answers['frappe.client.get']
		answers[`${KIT}.kit.get_kit_files`] = {
			files: [
				{ path: 'instructions.ipynb', size: 2048 },
				{ path: 'answer_key.txt', size: 12 },
			],
			choices: ['instructions.ipynb'],
			answer_like: ['answer_key.txt'],
		}
		const wrapper = mount(AssignmentKitSettings, {
			props: { assignmentID: 'ASG 1' },
			global,
		})
		await flushPromises()
		return wrapper
	}

	it("shows the kit's files, its answer-like names and the paths always submitted", async () => {
		const wrapper = await mountSettings()
		const contents = wrapper.get('[data-testid="kit-contents"]').text()
		expect(contents).toContain('What students will get (2 files)')
		expect(contents).toContain('2.0 KB')
		expect(contents).toContain('These names look like answers: answer_key.txt')
		expect(wrapper.text()).toContain('instructions.pdf')
	})

	it('asks for a test kit only when tests grade, and for their marks when both do', async () => {
		expect((await mountSettings()).text()).not.toContain('Upload the test kit')
		const automatic = await mountSettings({ grading_method: 'Automatic' })
		expect(automatic.text()).toContain('Upload the test kit')
		expect(automatic.text()).toContain('Made by the notebook')
		expect(automatic.text()).not.toContain('Automatic part marks')
		const mixed = await mountSettings({
			grading_method: 'Manual + Automatic',
			test_marks: 4,
		})
		expect(mixed.text()).toContain('Automatic part marks')
		// The form's rubric adds up to the rest.
		expect(mixed.emitted('update:testMarks')?.at(-1)).toEqual([4])
	})

	it('saves every kit field together', async () => {
		const wrapper = await mountSettings({
			grading_method: 'Manual + Automatic',
			test_marks: 4,
			test_kit: '/private/files/t.zip',
		})
		await clickOn(wrapper, 'Save kit')
		const { params } = posted.find(
			(p) => p.method === 'frappe.client.set_value'
		)!
		expect(params.name).toBe('ASG 1')
		expect(params.fieldname).toMatchObject({
			kit_source: '/private/files/base.zip',
			kit_instruction_file: 'instructions.ipynb',
			grading_method: 'Manual + Automatic',
			test_marks: 4,
			test_kit: '/private/files/t.zip',
		})
		expect(JSON.parse(params.fieldname.additional_submission_files)).toEqual([
			{ path: 'output/results.csv', expected_to_match: true, generated: true },
			{ path: 'notes.md', expected_to_match: false, generated: false },
		])
	})
})

describe("the learner's kit panel", () => {
	const mountPanel = async (props: Record<string, unknown> = {}) => {
		const wrapper = mount(AssignmentKitPanel, {
			props: { assignment: 'ASG 1', submission: 'new', ...props },
			global,
		})
		await flushPromises()
		return wrapper
	}

	it('downloads the kit for the batch the page was opened from', async () => {
		const url = `/api/method/${KIT}.kit.download_kit?assignment=ASG+1`
		expect((await mountPanel()).get('a').attributes('href')).toBe(url)
		window.history.replaceState({}, '', '/?batch=b%261')
		expect((await mountPanel()).get('a').attributes('href')).toBe(
			`${url}&batch=b%261`
		)
	})

	it('still offers the kit, but not submitting, once closed', async () => {
		expect((await mountPanel()).text()).toContain('python submit.py')
		const closed = await mountPanel({ closed: true })
		expect(closed.text()).toContain('Download kit')
		expect(closed.text()).not.toContain('submit.py')
	})

	it("shows the learner's test outcomes once there are any", async () => {
		const results = async () =>
			(await mountPanel({ submission: 'SUB 1' })).find(
				'[data-testid="kit-test-results"]'
			)
		expect((await results()).exists()).toBe(false)
		answers[`${KIT}.grading.get_test_results`] = {
			score: 7.5,
			max_marks: 10,
			stopped: '',
			tests: [
				{ name: 'test_a', outcome: 'passed' },
				{ name: 'test_b', outcome: 'failed' },
			],
		}
		const shown = await results()
		expect(shown.text()).toContain('Automatic tests: 7.5 of 10')
		expect(
			shown.findAll('li [role="img"]').map((i) => i.attributes('aria-label'))
		).toEqual(['Passed', 'Failed'])
	})
})

describe('Manual + Automatic, for graders', () => {
	const REVIEW = `${KIT}.review.get_kit_review`
	const review = async (data: Record<string, unknown>) => {
		answers[REVIEW] = {
			automatic: true,
			mixed: true,
			status: 'Not Graded',
			auto_status: 'Done',
			auto_score: 2,
			tests_max: 4,
			max_marks: 10,
			graded_by: 'Person',
			waiting_for: '',
			...data,
		}
		const wrapper = mount(AssignmentKitReviewNotes, {
			props: { submission: { name: 'SUB 1' } },
			global,
		})
		await flushPromises()
		return wrapper
	}

	it('says what the grade waits for, and reads it again after a save', async () => {
		const wrapper = await review({ waiting_for: 'manual' })
		expect(wrapper.text()).toContain('— 2 / 4')
		const waiting = () => wrapper.find('[data-testid="kit-waiting"]')
		expect(waiting().text()).toContain('Grade the manual part')
		answers[REVIEW] = {
			...(answers[REVIEW] as object),
			waiting_for: '',
			status: 'Pass',
			obtained_marks: 8,
		}
		await wrapper.setProps({ submission: { name: 'SUB 1' } })
		await flushPromises()
		expect(waiting().exists()).toBe(false)
		expect(wrapper.text()).toContain('Both parts: 8 of 10, Pass')
	})

	it('has the grader edit the manual part, never the total', () => {
		const stored = { name: 'S', status: 'Not Graded', obtained_marks: 0 }
		const given = { ...stored, manual_part: { max: 6, marks: 3 } }
		// Waiting for the tests: saved again as it is, it must not read as cleared.
		expect(forManualPart(given)).toMatchObject({
			status: 'Pass',
			obtained_marks: 3,
		})
		expect(
			forManualPart({ ...stored, manual_part: { max: 6, marks: null } }).status
		).toBe('Not Graded')
		expect(forManualPart(stored)).toEqual(stored)

		const field = mount(AssignmentMarksInput, {
			props: {
				submission: forManualPart(given),
				assignment: gradedPart({ max_marks: 10 }, given.manual_part),
			},
			global,
		})
		expect(field.text()).toContain('Manual part, marks out of 6')
		expect(field.get('input').element.value).toBe('3')
	})
})

describe('NextUngradedButton', () => {
	const mountNext = async (next: string | null) => {
		answers['lms.lms.grading_lock.next_ungraded_submission'] = next
		const submission = reactive({
			name: 'SUB-1',
			status: 'Not Graded',
			obtained_marks: 0,
		})
		const wrapper = mount(NextUngradedButton, {
			props: { assignmentID: 'ASG 1', submission, dirty: false },
			global,
		})
		await flushPromises()
		return { wrapper, submission }
	}

	it('opens the next ungraded submission, and is not there when none waits', async () => {
		await (await mountNext('SUB-7')).wrapper.get('button').trigger('click')
		expect(push).toHaveBeenCalledWith({
			name: 'AssignmentSubmission',
			params: { assignmentID: 'ASG 1', submissionName: 'SUB-7' },
		})
		expect((await mountNext(null)).wrapper.find('button').exists()).toBe(false)
	})

	it('waits for unsaved comments or marks to be saved', async () => {
		const { wrapper, submission } = await mountNext('SUB-7')
		const disabled = () => wrapper.get('button').attributes('disabled')
		expect(disabled()).toBeUndefined()
		await wrapper.setProps({ dirty: true })
		expect(disabled()).toBeDefined()
		await wrapper.setProps({ dirty: false })
		submission.obtained_marks = 5
		await wrapper.vm.$nextTick()
		expect(disabled()).toBeDefined()
		await wrapper.setProps({ submission: { ...submission } }) // saved
		expect(disabled()).toBeUndefined()
	})
})

describe('the assignment page', () => {
	const mountPage = async (
		type: string,
		{
			attachment = null as string | null,
			grader = false,
			embedded = false,
		} = {}
	) => {
		answers['lms.lms.doctype.lms_assignment.lms_assignment.get_assignment'] = {
			title: 'W',
			type,
			question: '<p>Q</p>',
		}
		answers[`${SUBMISSION}.get_submission`] = {
			name: 'SUB-1',
			username: 'learner',
			status: 'Not Graded',
			assignment_attachment: attachment,
		}
		answers['lms.lms.archive_review.get_archive_files'] = {
			files: [],
			error: '',
		}
		const wrapper = mount(Assignment, {
			props: {
				assignmentID: 'ASG 1',
				submissionName: attachment || grader ? 'SUB-1' : 'new',
				embedded,
			},
			global: {
				...global,
				provide: {
					$user: {
						data: {
							username: grader ? 'grader' : 'learner',
							can_grade_assignments: grader,
						},
					},
				},
			},
		})
		await flushPromises()
		await vi.dynamicImportSettled()
		await flushPromises()
		return wrapper
	}
	const has = (wrapper: any, id: string) =>
		wrapper.find(`[data-testid="${id}"]`).exists()
	const buttons = (wrapper: any) =>
		wrapper.findAll('button').map((b: any) => b.text())

	it('has no answer box or Submit button for a kit: submit.py hands it in', async () => {
		const text = await mountPage('Text')
		expect(has(text, 'editor')).toBe(true)
		expect(buttons(text)).toContain('Submit')
		const kit = await mountPage('Assignment Kit')
		expect(has(kit, 'editor')).toBe(false)
		expect(buttons(kit)).not.toContain('Submit')
		expect(has(kit, 'assignment-kit-panel')).toBe(true)
	})

	it('gives a grader the files and no kit panel', async () => {
		const attachment = '/private/files/w.zip'
		const page = await mountPage('Assignment Kit', { attachment, grader: true })
		expect(has(page, 'archive-review')).toBe(true)
		expect(has(page, 'assignment-kit-panel')).toBe(false)
		expect(buttons(page)).toContain('Save')
		const column = page.get('[data-testid="submission-column"]')
			.element as HTMLElement
		await page.get('[data-testid="toggle-grading"]').trigger('click')
		expect(column.style.display).toBe('none')
	})

	it('keeps the usual layout inside a lesson', async () => {
		const attachment = '/private/files/w.zip'
		const page = await mountPage('Assignment Kit', {
			attachment,
			embedded: true,
		})
		expect(has(page, 'archive-review')).toBe(false)
	})

	it("closes a learner's file, of any type, once their batch has ended", async () => {
		const attachment = '/private/files/answer.pdf'
		const open = await mountPage('PDF', { attachment })
		expect(has(open, 'assignment-attachment')).toBe(true)
		expect(has(open, 'pdf')).toBe(true)
		answers['lms.lms.submission_access.get_file_access'] = { closed: true }
		const closed = await mountPage('PDF', { attachment })
		expect(has(closed, 'submission-closed')).toBe(true)
		expect(has(closed, 'assignment-attachment')).toBe(false)
		expect(has(closed, 'pdf')).toBe(false)
	})
})
