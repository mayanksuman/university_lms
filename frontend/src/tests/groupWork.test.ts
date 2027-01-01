// Group work (lms/lms/group_work): the captain hands in with everybody's contribution, the
// others read, and a grader marks the group as a whole.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { answers, posted } from './helpers/fakeApi'

const replace = vi.hoisted(() => vi.fn())
const downloaded = vi.hoisted(() => vi.fn())
vi.mock('@/data', () => import('./helpers/fakeApi'))
vi.mock('@/router', () => ({
	default: { replace, push: vi.fn(), currentRoute: { value: { query: {} } } },
}))
vi.mock('@/utils/markLessonProgress', () => ({ markLessonProgress: vi.fn() }))
vi.mock('@/utils/dashboard/export', () => ({ downloadCsv: downloaded }))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: { template: '<div data-testid="editor" />' },
}))
vi.mock('@/components/AssignmentPdfReview.vue', () => ({
	default: { template: '<div />' },
}))

import Assignment from '@/components/Assignment.vue'
import GroupGrading from '@/components/GroupGrading.vue'
import GroupsCsv from '@/components/GroupsCsv.vue'
import GroupWorkFields from '@/components/GroupWorkFields.vue'

const WORK = 'lms.lms.group_work'
const SUBMISSION =
	'lms.lms.doctype.lms_assignment_submission.lms_assignment_submission'
const global = {
	mocks: { __: globalThis.__ },
	directives: { safeHtml: {}, external: {} },
}

beforeEach(() => {
	for (const method of Object.keys(answers)) delete answers[method]
	posted.length = 0
	replace.mockClear()
	downloaded.mockClear()
})

const myGroup = (isCaptain: boolean, values = {}) => ({
	group: 'Team A',
	is_captain: isCaptain,
	captain_name: 'Sam',
	members: [
		{ key: 'r1', member_name: 'Sam', roll_number: '101', captain: true },
		{ key: 'r2', member_name: 'Sia', roll_number: '102', captain: false },
	].map((member) => ({ ...member, contribution: '' })),
	submitted_by: null,
	submitted_on: null,
	result: null,
	...values,
})

describe('the assignment page of a learner', () => {
	const mountPage = async (
		group: unknown,
		{ type = 'URL', submission = null as Record<string, unknown> | null } = {}
	) => {
		answers['lms.lms.doctype.lms_assignment.lms_assignment.get_assignment'] = {
			title: 'W',
			type,
			question: '<p>Q</p>',
			group_work: 1,
		}
		answers[`${WORK}.work.get_my_group`] = group
		answers[`${SUBMISSION}.get_submission`] = submission && {
			name: 'SUB-1',
			username: 'learner',
			status: 'Not Graded',
			...submission,
		}
		const wrapper = mount(Assignment, {
			props: {
				assignmentID: 'ASG 1',
				submissionName: submission ? 'SUB-1' : 'new',
				embedded: true,
			},
			global: {
				...global,
				provide: { $user: { data: { username: 'learner' } } },
			},
		})
		await flushPromises()
		await vi.dynamicImportSettled()
		await flushPromises()
		return wrapper
	}
	const button = (wrapper: any, text: string) =>
		wrapper.findAll('button').find((each: any) => each.text() === text)

	it("sends the captain's work with what each member did", async () => {
		const page = await mountPage(myGroup(true))
		answers[`${WORK}.work.submit_group_work`] = 'SUB-1'
		answers[`${SUBMISSION}.get_submission`] = {
			name: 'SUB-1',
			username: 'learner',
			status: 'Not Graded',
		}
		answers[`${WORK}.work.get_my_group`] = myGroup(true, {
			submitted_by: 'Sam',
			submitted_on: '2026-12-10 10:00:00',
		})
		const [sam, sia] = page.findAll('textarea')
		await sam.setValue('Wrote it')
		await sia.setValue('Tested it')
		await page.get('input').setValue('https://example.org/ours')
		await button(page, 'Submit').trigger('click')
		await flushPromises()
		expect(posted).toContainEqual({
			method: `${WORK}.work.submit_group_work`,
			params: {
				assignment: 'ASG 1',
				answer: 'https://example.org/ours',
				contributions: { r1: 'Wrote it', r2: 'Tested it' },
			},
		})
		expect(page.text()).toContain('Last handed in by Sam') // read again
		expect(posted.map((each) => each.method)).not.toContain(
			`${SUBMISSION}.save_own_submission`
		)
	})

	it('shows a group-mate the work and the captain, with nothing to submit', async () => {
		const page = await mountPage(myGroup(false), {
			submission: { answer: 'https://example.org/ours' },
		})
		expect(page.text()).toContain(
			'Captain: Sam. Only they can submit the work.'
		)
		expect(button(page, 'Save')).toBeUndefined()
		expect(page.findAll('textarea')).toHaveLength(0)
		const input = page.get('input').element as HTMLInputElement
		expect([input.value, input.disabled]).toEqual([
			'https://example.org/ours',
			true,
		])
	})

	it('offers the kit to the captain only', async () => {
		const kit = async (isCaptain: boolean) =>
			(await mountPage(myGroup(isCaptain), { type: 'Assignment Kit' })).text()
		expect(await kit(true)).toContain('Download kit')
		expect(await kit(false)).not.toContain('Download kit')
	})

	it('says so when they have no group', async () => {
		const page = await mountPage(null)
		expect(page.text()).toContain("You haven't been put in a group yet")
		expect(button(page, 'Submit')).toBeUndefined()
	})

	it("shows the group's marks beside the learner's own", async () => {
		const result = {
			group_marks: 6,
			max_group_marks: 8,
			individual_marks: 2,
			max_individual_marks: 2,
			group_comments: null,
		}
		const page = await mountPage(myGroup(false, { result }), {
			submission: { status: 'Pass', obtained_marks: 8, max_marks: 10 },
		})
		const shown = page.get('[data-testid="group-result"]').text()
		expect(shown).toContain('Group marks: 6 of 8')
		expect(shown).toContain('Your own: 2 of 2')
	})
})

describe('GroupGrading', () => {
	const grading = (values = {}) => ({
		group_name: 'Team A',
		submission: 'SUB-1',
		group_marks: null,
		group_total: null,
		group_rubric_scores: null,
		group_comments: '',
		max_group_marks: 8,
		manual_max: 8,
		is_mixed: false,
		max_individual_marks: 2,
		members: [
			{
				key: 'r1',
				member_name: 'Sam',
				captain: true,
				contribution: 'Wrote it',
				individual_marks: null,
				comments: '',
				status: 'Not Graded',
			},
		],
		...values,
	})
	const mountGrading = async (values = {}, props = {}) => {
		answers[`${WORK}.marks.get_group_grading`] = grading(values)
		const wrapper = mount(GroupGrading, {
			props: {
				assignmentID: 'ASG 1',
				submission: { name: 'SUB-1', status: 'Not Graded' },
				rubric: null,
				locked: false,
				waiting: false,
				...props,
			},
			global,
		})
		await flushPromises()
		return wrapper
	}

	it("saves the group's marks with each member's", async () => {
		const wrapper = await mountGrading()
		expect(wrapper.text()).toContain('Wrote it')
		const [group, sam] = wrapper.findAll('input')
		await group.setValue('6')
		await sam.setValue('1.5')
		answers[`${WORK}.marks.grade_group`] = grading({ group_marks: 6 })
		await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
		const { params } = posted.find((p) => p.method.endsWith('grade_group'))!
		expect(params.submission).toBe('SUB-1')
		expect(Number(params.group_marks)).toBe(6)
		expect(params.members[0].key).toBe('r1')
		expect(Number(params.members[0].individual_marks)).toBe(1.5)
	})

	it("opens the submission that holds the group's work", async () => {
		await mountGrading({ submission: 'SUB-9' })
		expect(replace).toHaveBeenCalledWith({
			name: 'AssignmentSubmission',
			params: { assignmentID: 'ASG 1', submissionName: 'SUB-9' },
		})
	})

	it('sends nothing for marks that were emptied', async () => {
		const wrapper = await mountGrading({ group_marks: 6 })
		await wrapper.get('input').setValue('')
		answers[`${WORK}.marks.grade_group`] = grading()
		await (wrapper.vm as unknown as { save: () => Promise<void> }).save()
		expect(posted.at(-1)!.params.group_marks).toBeNull()
	})

	it('takes comments but no marks until submissions close', async () => {
		const wrapper = await mountGrading({}, { waiting: true })
		const disabled = (selector: string) =>
			wrapper
				.findAll(selector)
				.map((each) => (each.element as HTMLInputElement).disabled)
		expect(disabled('input')).toEqual([true, true])
		expect(disabled('textarea')).toEqual([false])
	})
})

describe('making the groups', () => {
	it('adds up max marks from both parts', async () => {
		const doc = reactive({ group_work: 1, max_marks: 0 })
		const wrapper = mount(GroupWorkFields, { props: { doc }, global })
		const [group, individual] = wrapper.findAll('input[type="number"]')
		await group.setValue('8')
		await individual.setValue('2')
		expect(doc.max_marks).toBe(10)
	})

	it('downloads the learners and uploads the filled file', async () => {
		const rows = [['roll_number', 'name', 'group', 'captain']]
		answers[`${WORK}.roster.get_groups`] = rows
		const wrapper = mount(GroupsCsv, {
			props: {
				batch: 'B',
				assignment: 'ASG 1',
				title: 'Essay',
				ungrouped: ['Sam', 'Sia'],
			},
			global,
		})
		expect(wrapper.get('[data-testid="ungrouped"]').text()).toContain(
			'2 learners have no group'
		)
		await wrapper.get('button').trigger('click')
		await flushPromises()
		expect(downloaded).toHaveBeenCalledWith('Essay groups.csv', rows)
		const input = wrapper.get('input[type="file"]')
		Object.defineProperty(input.element, 'files', {
			value: [
				{ text: async () => 'roll_number,name,group,captain\n101,Sam,A,yes' },
			],
		})
		answers[`${WORK}.roster.save_groups`] = 1
		await input.trigger('change')
		await flushPromises()
		expect(posted.at(-1)!.params.rows[1]).toEqual(['101', 'Sam', 'A', 'yes'])
		expect(wrapper.emitted('saved')).toHaveLength(1)
	})
})
