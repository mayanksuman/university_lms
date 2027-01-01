import { expect, it } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'
import BatchAssessmentSetting from '@/pages/Batches/components/overview/BatchAssessmentSetting.vue'

const row = {
	assessment_type: 'LMS Assignment',
	assessment_name: 'a1',
	title: 'Essay',
}
const setting = {
	...row,
	needs_evaluator: true,
	evaluators: ['tara'],
	evaluator_names: ['Tara Assist'],
	schedule_start: null,
	schedule_end: null,
	opens: '2026-01-01 09:00:00',
	closes: '2026-01-10 18:30:00',
	can_edit: true,
	can_edit_all: true,
}

it('shows the dates in force, and saves the batch’s own', async () => {
	const { frappe, requests } = installFrappe(() =>
		message({
			assessments: [setting],
			graders: [{ value: 'ravi', label: 'Ravi' }],
		})
	)
	const { vm } = shallowMount(BatchAssessmentSetting, {
		props: { batchName: 'b1', row },
		global: {
			plugins: [[FrappeVue, frappe]],
			mocks: { __: globalThis.__ },
		},
	})
	await flushPromises()
	expect(vm.summary).toBe('Tara Assist · Closes 10 Jan, 18:30')
	// Tara no longer grades, yet stays listed.
	expect(vm.evaluatorOptions.map((each) => each.label)).toEqual([
		'Ravi',
		'Tara Assist',
	])
	vm.edit()
	vm.form.schedule_end = '2026-01-12 18:30:00'
	vm.save()
	await flushPromises()
	const saved = requests.find((request) =>
		methodOf(request).endsWith('save_batch_assessment_setting')
	)
	expect(JSON.parse(saved.data)).toEqual({
		batch: 'b1',
		assessment_type: 'LMS Assignment',
		assessment_name: 'a1',
		evaluators: ['tara'],
		schedule_start: null,
		schedule_end: '2026-01-12 18:30:00',
	})
})
