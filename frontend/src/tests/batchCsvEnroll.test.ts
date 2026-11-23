// A batch's learners from a CSV: the template, reading it back, the footer panel
// that fills the Enroll Students list, and the new members made on Enroll.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'

const api = vi.hoisted(() => ({
	call: vi.fn(),
	toast: { error: vi.fn(), warning: vi.fn() },
}))
vi.mock('frappe-ui', () => ({
	call: api.call,
	toast: api.toast,
	Button: defineComponent({
		props: ['label'],
		emits: ['click'],
		setup:
			(props, { emit, attrs }) =>
			() =>
				h('button', { ...attrs, onClick: () => emit('click') }, props.label),
	}),
}))

import { csvTemplate, readCsvLearners } from '@/utils/csvEnrollment'
import { useNewMembers } from '@/composables/useNewMembers'
import BatchCsvEnroll from '@/components/Enrollment/BatchCsvEnroll.vue'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}
;(globalThis as { __?: (s: string) => string }).__ = (s: string) => s

const CSV =
	'Name,Roll Number,Email\r\nOld One,1,old@x.com\r\nNew One,2,New@X.com\r\n'

describe('the CSV template and reading it back', () => {
	it('has the table order, Name, Roll Number and Email, and reads by header', () => {
		expect(csvTemplate()).toBe('﻿Name,Roll Number,Email\r\n')
		const { learners, error } = readCsvLearners(
			'﻿Email,roll number,Name\r\na@x.com,24CS1,"Rao, Asha"\r\n,,\r\n',
		)
		expect(error).toBeNull()
		expect(learners).toEqual([
			{
				line: 2,
				roll_number: '24CS1',
				full_name: 'Rao, Asha',
				email: 'a@x.com',
			},
		])
		expect(readCsvLearners('Roll,Student\r\n1,A\r\n').error).toContain(
			'Name, Roll Number, Email',
		)
	})
})

describe('BatchCsvEnroll', () => {
	it('fills the list with the uploaded rows', async () => {
		const add = vi.fn(() => 0)
		const wrapper = mount(BatchCsvEnroll, {
			props: { add },
			global: { mocks: { __: (s: string) => s } },
		})
		const input = wrapper.get('input[type="file"]')
		Object.defineProperty(input.element, 'files', {
			value: [new File([CSV], 'learners.csv')],
		})
		await input.trigger('change')
		await flushPromises()
		expect(add).toHaveBeenCalledWith([
			{ line: 2, roll_number: '1', full_name: 'Old One', email: 'old@x.com' },
			{ line: 3, roll_number: '2', full_name: 'New One', email: 'New@X.com' },
		])
		expect(api.call).not.toHaveBeenCalled() // nothing is enrolled on upload
	})
})

describe('useNewMembers', () => {
	it('learns who is new, shows their CSV name and roll, and makes them members one by one', async () => {
		api.call.mockReset()
		const made: string[] = []
		const rolls: any[] = []
		api.call.mockImplementation(async (method: string, args: any) => {
			if (method.endsWith('set_roll_number')) {
				rolls.push(args)
				return args.roll_number
			}
			if (method.endsWith('get_members'))
				return {
					'old@x.com': {
						name: 'u-old',
						full_name: 'Old Account',
						roll_number: '9',
					},
				}
			made.push(args.email)
			if (args.email === 'bad@x.com') throw { messages: ['No email account.'] }
			return 'u-' + args.email.split('@')[0] // a User's name is a hash, not its email
		})
		const members = ref<string[]>([])
		const nm = useNewMembers(
			members,
			() =>
				({
					doctype: 'LMS Batch',
					name: 'B-1',
				}) as any,
		)
		nm.add(readCsvLearners(CSV + 'Bad,3,bad@x.com\r\n').learners)
		expect(members.value).toEqual(['old@x.com', 'new@x.com', 'bad@x.com'])
		await vi.waitFor(() => expect(nm.isNew('new@x.com')).toBe(true))
		expect(nm.isNew('old@x.com')).toBe(false)
		// An account keeps its own name, but the CSV's roll number wins (the batch's
		// list is the official one), and the change shows before Enroll.
		expect([nm.nameOf('old@x.com'), nm.rollOf('old@x.com')]).toEqual([
			'Old Account',
			'1',
		])
		expect(nm.rollChange('old@x.com')).toEqual({ from: '9', to: '1' })
		expect(nm.rollChange('new@x.com')).toBeNull()
		expect([nm.nameOf('new@x.com'), nm.rollOf('new@x.com')]).toEqual([
			'New One',
			'2',
		])

		const failed = await nm.create()
		expect(made).toEqual(['new@x.com', 'bad@x.com'])
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.batch_csv_enrollment.create_member',
			{
				batch: 'B-1',
				email: 'new@x.com',
				full_name: 'New One',
				roll_number: '2',
			},
		)
		expect(failed).toEqual([
			{ member: 'bad@x.com', message: 'No email account.' },
		])
		// The existing account gets the CSV's roll number, by its own name.
		expect(rolls).toEqual([{ batch: 'B-1', member: 'u-old', roll_number: '1' }])
		expect(nm.rollChange('old@x.com')).toBeNull()
		expect(nm.isNew('new@x.com')).toBe(false)
		// Each is enrolled by their account's name; one not made keeps its email.
		expect(['old@x.com', 'new@x.com', 'bad@x.com'].map(nm.idOf)).toEqual([
			'u-old',
			'u-new',
			'bad@x.com',
		])
	})
})
