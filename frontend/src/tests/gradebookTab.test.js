import { expect, it } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'
import BatchGradebook from '@/pages/Batches/components/gradebook/BatchGradebook.vue'
import GradeScalePanel from '@/pages/Batches/components/gradebook/GradeScalePanel.vue'
import StudentFinalGrade from '@/pages/Batches/components/gradebook/StudentFinalGrade.vue'

const graded = (obtained) => ({
	state: 'graded',
	obtained,
	maximum: 10,
	passed: true,
})
const assessments = [
	{
		row: 'r1',
		type: 'LMS Assignment',
		name: 'a1',
		title: 'Essay',
		group: 'Work',
		max_marks: 10,
		pass_fail: false,
		in_play: true,
	},
]
const groups = [{ name: 'Work', weight: 100, best_of: 0 }]
const grades = [
	{ grade: 'A', grade_point: 10, is_fail: false, min_marks: 50 },
	{ grade: 'F', grade_point: 0, is_fail: true, min_marks: 0 },
]
const open = async (component, answer, props) => {
	const { frappe, requests } = installFrappe(() => message(answer))
	const wrapper = shallowMount(component, {
		props,
		global: {
			plugins: [[FrappeVue, frappe]],
			mocks: { __: globalThis.__ },
		},
	})
	await flushPromises()
	return { wrapper, requests }
}

it('works out each final, counting missed work as 0, and its grade', async () => {
	const { wrapper } = await open(
		BatchGradebook,
		{
			title: 'Batch',
			students: [
				{ student: 'e1', full_name: 'Asha', roll: '1' },
				{ student: 'e2', full_name: 'Bilal', roll: '2' },
			],
			grading: {
				saved: true,
				finalized: true,
				grades,
				scale_method: 'Custom',
				external: [],
			},
			groups,
			assessments,
			marks: { r1: { e1: graded(8) } },
		},
		{ batch: { data: { name: 'b1' } } }
	)
	const rows = wrapper.findAll('tbody tr').map((row) => row.text())
	expect(rows[0]).toMatch(/Asha.*8 \/ 10.*80 \/ 100.*A/)
	expect(rows[1]).toMatch(/Bilal.*Not submitted.*0 \/ 100.*F/)
	expect(wrapper.findComponent(GradeScalePanel).props('finals')).toEqual([
		80, 0,
	])
})

it('sends the scale being edited, and asks for a fresh copy', async () => {
	const { wrapper, requests } = await open(
		GradeScalePanel,
		{},
		{
			batch: 'b1',
			grading: {
				saved: true,
				finalized: false,
				grades,
				scale_method: '',
				external: [],
			},
			finals: [80, 0],
			incomplete: 0,
			buildWorkbook: () => null,
		}
	)
	wrapper.vm.editor[0].min_marks = 70
	wrapper.vm.saveScale(wrapper.vm.editor, wrapper.vm.editorMethod, true)
	await flushPromises()
	const sent = JSON.parse(
		requests.find((each) => methodOf(each).endsWith('save_grading')).data
	)
	expect([
		sent.grades[0].min_marks,
		sent.scale_method,
		sent.finalize,
	]).toEqual([70, 'Custom', true])
	expect(wrapper.emitted('saved')).toHaveLength(1)
})

it('shows a learner their final so far', async () => {
	const { wrapper } = await open(
		StudentFinalGrade,
		{ groups, assessments, marks: { r1: { me: graded(7) } } },
		{ batch: 'b1' }
	)
	expect(wrapper.text()).toContain('70 / 100')
})
