import { expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import dayjs from '@/utils/dayjs'
import { isLowAttendance } from '@/utils/dashboard/batchStudent'
import { installFrappe, message, methodOf } from './helpers/frappe'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import StudentMessageButton from '@/components/StudentMessageButton.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import StudentPhoneDialog from '@/components/Attendance/StudentPhoneDialog.vue'

const open = (component: unknown, props: object) => {
	const { frappe, requests } = installFrappe(() =>
		message({ sent_to: 'Sia', status: 'Active' })
	)
	mount(component as any, {
		props,
		attachTo: document.body,
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $dayjs: dayjs },
			mocks: { __: globalThis.__ },
		},
	})
	return () =>
		requests
			.filter((each) => each.data)
			.map((each) => [methodOf(each), JSON.parse(each.data as string)])
}
const button = (label: string) =>
	[...document.querySelectorAll('button')].find(
		(each) => each.textContent?.trim() === label
	)!
// A dialog looks for what to focus one frame after it opens.
const frame = () => new Promise((done) => requestAnimationFrame(done))
const press = async (label: string) => {
	button(label).click()
	await flushPromises()
	await frame()
}
const fill = async (selector: string, value: string) => {
	const field = document.querySelector<HTMLInputElement>(selector)!
	field.value = value
	field.dispatchEvent(new Event('input', { bubbles: true }))
	await flushPromises()
}

it('sends a student a message once both parts are written', async () => {
	const sent = open(StudentMessageButton, {
		batch: 'b1',
		enrollment: 'e1',
		name: 'Sia',
	})
	await press('Send message')
	await fill('[role="dialog"] input', 'Hello')
	expect(button('Send').disabled).toBe(true)
	await fill('[role="dialog"] textarea', 'See you')
	await press('Send')
	expect(sent()).toEqual([
		[
			'lms.lms.student_message.send_student_message',
			{ batch: 'b1', enrollment: 'e1', subject: 'Hello', message: 'See you' },
		],
	])
})

const phone = { status: 'Active', pending: null, pending_since: null }

it('approves a waiting phone with the code it shows', async () => {
	const sent = open(StudentPhoneDialog, {
		open: true,
		name: 'Sia',
		phone: {
			status: 'Pending',
			pending: 'd2',
			pending_since: '2027-01-02 09:00:00',
			active: 'd1',
		},
	})
	await flushPromises()
	await frame()
	await fill('[role="dialog"] input', '7KQ2-M9XD')
	await press('Approve')
	expect(sent()).toEqual([
		[
			'lms.lms.minute_paper.device_approve',
			{ device: 'd2', code: '7KQ2-M9XD' },
		],
	])
})

it('revokes an approved phone', async () => {
	const sent = open(StudentPhoneDialog, {
		open: true,
		name: 'Sia',
		phone: { ...phone, active: 'd1' },
	})
	await flushPromises()
	await frame()
	expect(button('Approve')).toBeUndefined()
	await press('Revoke phone')
	expect(sent()).toEqual([
		['lms.lms.minute_paper.device_revoke', { device: 'd1' }],
	])
})

it("marks attendance below the batch's own minimum", () => {
	expect(isLowAttendance(10, 15, 50)).toBe(false)
	expect(isLowAttendance(10, 15, 75)).toBe(true)
	expect(isLowAttendance(3, 4, 75)).toBe(false) // at the minimum
	expect(isLowAttendance(0, 15, 0)).toBe(false)
	expect(isLowAttendance(0, 0, 75)).toBe(false) // no class held yet
})
