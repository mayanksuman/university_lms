import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const seeds = vi.hoisted(() => ({} as Record<string, unknown>))
const marks = vi.hoisted(() => ({} as Record<string, unknown[]>))

vi.mock('frappe-ui', async (importOriginal) => {
	const { reactive } = await import('vue')
	const resource = (config: any) => {
		const r: any = reactive({
			data: null,
			loading: false,
			reload: vi.fn(),
			fetch: vi.fn(),
		})
		const data = seeds[config?.url]
		if (data) {
			r.data = data
			queueMicrotask(() => config.onSuccess?.(data))
		}
		return r
	}
	return {
		...(await importOriginal<Record<string, unknown>>()),
		createResource: resource,
		call: vi.fn((method: string, params: { row: string }) =>
			Promise.resolve(
				method.endsWith('get_assessment_marks') ? marks[params.row] : {}
			)
		),
		toast: { success: vi.fn(), error: vi.fn() },
	}
})
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	useRouter: () => ({ push: vi.fn() }),
}))

import BatchGradebook from '@/pages/Batches/components/BatchGradebook.vue'
import StudentFinalGrade from '@/pages/Batches/components/StudentFinalGrade.vue'

const mocks = { __: (s: string) => (globalThis as any).__(s) }
const g = (obtained: number) => ({
	state: 'graded',
	obtained,
	maximum: 10,
	passed: null,
})
const NG = { state: 'not_graded', obtained: null, maximum: 10, passed: null }
const NONE = { state: 'none', obtained: null, maximum: 10, passed: null }
const groups = [
	{ name: 'Quizzes', weight: 40, best_of: 3 },
	{ name: 'Assignments', weight: 60, best_of: 0 },
]
const item = (row: string, type: string, group: string) => ({
	row,
	type,
	name: row,
	title: row,
	group,
	pass_fail: false,
})
const assessments = [
	...['Q1', 'Q2', 'Q3', 'Q4'].map((r) => item(r, 'LMS Quiz', 'Quizzes')),
	...['A1', 'A2', 'A3'].map((r) => item(r, 'LMS Assignment', 'Assignments')),
]
const mid: Record<string, unknown> = {
	Q1: g(8),
	Q2: g(6),
	Q3: NONE,
	Q4: NONE,
	A1: g(7),
	A2: NG,
	A3: NONE,
}

function seedStaff(isInstructor: boolean) {
	seeds['lms.lms.gradebook.get_gradebook_setup'] = {
		title: 'Batch',
		groups,
		assessments,
		students: [{ student: 'e1', full_name: 'Asha Rao', roll: '21CS042' }],
		can_edit: isInstructor,
		is_instructor: isInstructor,
		frozen: false,
	}
	seeds['lms.lms.gradebook.get_grading'] = {
		saved: true,
		finalized: true,
		frozen: false,
		scale_method: 'Absolute',
		grades: [
			{ grade: 'A', grade_point: 10, is_fail: false, min_marks: 30 },
			{ grade: 'F', grade_point: 0, is_fail: true, min_marks: 0 },
		],
	}
	for (const [row, mark] of Object.entries(mid))
		marks[row] = [{ student: 'e1', ...(mark as object) }]
}

const mountTab = () =>
	mount(BatchGradebook, {
		props: { batch: { data: { name: 'b1' } } },
		global: { mocks, stubs: { Dropdown: true, Dialog: true } },
	})

describe('BatchGradebook', () => {
	it('shows marks so far, NG and the rules', async () => {
		seedStaff(true)
		const wrapper = mountTab()
		await flushPromises()
		await flushPromises()
		const text = wrapper.text()
		expect(text).toContain(
			'Quizzes: 40% of the final grade, from the best 3 of 4 quizzes.'
		)
		expect(text).toContain('18.67 / 26.67')
		expect(text).toContain('32.7 / 46.67')
		expect(text).toContain('Incomplete')
		expect(text).toContain('NG')
		expect(text).toContain('Mean')
		expect(text).toContain('Scale finalized')
	})

	it("counts missed work as 0 in an item's statistics, and leaves NG out", async () => {
		seedStaff(false)
		const setup = seeds['lms.lms.gradebook.get_gradebook_setup'] as any
		seeds['lms.lms.gradebook.get_gradebook_setup'] = {
			...setup,
			groups: [],
			assessments: [item('Q1', 'LMS Quiz', '')],
			students: ['e1', 'e2', 'e3'].map((s) => ({
				student: s,
				full_name: s,
				roll: s,
			})),
		}
		marks.Q1 = [
			{ student: 'e1', ...g(8) },
			{ student: 'e2', ...NONE }, // missed, after e1 was graded
			{ student: 'e3', ...NG },
		]
		const wrapper = mountTab()
		await flushPromises()
		await flushPromises()
		const row = (label: string) =>
			wrapper
				.findAll('tfoot tr')
				.find((tr) => tr.find('th').text() === label)!
				.find('td')
				.text()
		expect(row('n')).toBe('2')
		expect(row('Mean')).toBe('4')
	})

	it('a TA sees no grades', async () => {
		seedStaff(false)
		const wrapper = mountTab()
		await flushPromises()
		await flushPromises()
		expect(wrapper.text()).toContain('32.7 / 46.67')
		expect(wrapper.text()).not.toContain('Grade point')
		expect(wrapper.text()).not.toContain('Scale finalized')
		expect(wrapper.text()).not.toContain('Groups & weights')
	})
})

describe('StudentFinalGrade', () => {
	it('shows the provisional marks so far, and each group', async () => {
		seeds['lms.lms.gradebook.get_my_marks'] = {
			groups,
			assessments: assessments.map((a) => ({
				...a,
				in_play: !['Q3', 'Q4', 'A3'].includes(a.row),
			})),
			marks: mid,
		}
		const wrapper = mount(StudentFinalGrade, {
			props: { batch: 'b1' },
			global: { mocks },
		})
		await flushPromises()
		expect(wrapper.text()).toContain('32.7 / 46.67')
		expect(wrapper.text()).toContain(
			'Incomplete: marks out of the 46.67 graded so far, 53.33 still to come.'
		)
		expect(wrapper.text()).toContain('Provisional Marks')
		// Each group's marks so far, with its full weight while some is to come.
		const rows = wrapper
			.findAll('[data-testid="group-marks"] tr')
			.map((tr) =>
				tr.findAll('th, td').map((cell) => cell.text().replace(/\s+/g, ' '))
			)
		expect(rows).toEqual([
			['Quizzes', '18.67 / 26.67 (of 40)'],
			['Assignments', '14 / 20 (of 60)'],
		])
	})
})
