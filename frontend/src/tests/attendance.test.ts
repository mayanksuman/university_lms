import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import dayjs from '@/utils/dayjs'

const { call, phone } = vi.hoisted(() => ({
	call: vi.fn(),
	phone: { installed: true, code: 'C1.1.MAC' },
}))
vi.mock('@/utils/attendanceCall', () => ({ attendanceCall: call }))
vi.mock('@/utils/attendanceDevice', () => ({
	isInstalledApp: () => phone.installed,
	loadDevice: async () => ({
		keyId: 'k1',
		sign: async (items: string[]) => ({ message: JSON.stringify(items) }),
	}),
	registerDevice: vi.fn(),
}))
vi.mock('@/utils/attendanceScan', () => ({
	prepareReader: vi.fn(),
	readCode: async () => phone.code,
}))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ isLoggedIn: true }),
}))
vi.mock('vue-router', async (real) => ({
	...(await real<object>()),
	useRouter: () => ({ push: vi.fn() }),
}))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import MarkAttendance from '@/pages/Attendance/MarkAttendance.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import MarkAttendanceBanner from '@/components/Attendance/MarkAttendanceBanner.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import OfflineAttendanceButton from '@/components/Attendance/OfflineAttendanceButton.vue'

const open = (component: unknown, props = {}) =>
	mount(component as any, {
		props,
		attachTo: document.body,
		global: {
			provide: { $user: { data: { name: 's@x' } }, $dayjs: dayjs },
			mocks: { __: globalThis.__ },
			stubs: { RouterLink: { template: '<a><slot /></a>' } },
		},
	})
const answer = (map: Record<string, unknown>) =>
	call.mockImplementation(
		async (method: string) => map[method.split('.').pop()!]
	)
const sentTo = (name: string) =>
	call.mock.calls.filter(([method]) => method.endsWith(name)).map(([, p]) => p)

beforeEach(() => {
	call.mockReset()
	phone.installed = true
})
afterEach(() => {
	vi.useRealTimers()
	document.body.innerHTML = ''
})

it('shows install steps in a browser tab', async () => {
	phone.installed = false
	const wrapper = open(MarkAttendance)
	await flushPromises()
	expect(wrapper.find('[data-testid="install-steps"]').exists()).toBe(true)
	expect(call).not.toHaveBeenCalled()
})

it('shows a waiting phone its code', async () => {
	answer({
		device_mine: { enrolled: true, status: 'Pending', code: '7KQ2-M9XD' },
	})
	const wrapper = open(MarkAttendance)
	await flushPromises()
	expect(wrapper.get('[data-testid="pending"]').text()).toContain('7KQ2-M9XD')
})

it('scans, trims an answer to 128 words, and signs the paper', async () => {
	answer({
		device_mine: { enrolled: true, status: 'Active' },
		attendance_my_open: [{ live_class: 'C1', present: false }],
		paper_begin: {
			nonce: 'n',
			live_class: 'C1',
			title: 'Lab',
			minute_paper: true,
		},
		paper_submit: {
			title: 'Lab',
			date: '2026-12-04',
			at: '2026-12-04 10:52:00',
		},
	})
	const wrapper = open(MarkAttendance)
	await flushPromises()
	const input = wrapper.get('input[type="file"]')
	Object.defineProperty(input.element, 'files', { value: [new Blob(['x'])] })
	await input.trigger('change')
	await flushPromises()
	const [clearest, muddiest] = wrapper.findAll('textarea')
	await clearest!.setValue(
		Array.from({ length: 130 }, (_, i) => `w${i}`).join(' ')
	)
	await muddiest!.setValue('Induction')
	expect(wrapper.text()).toContain('Trimmed to 128 words')
	await wrapper.get('form').trigger('submit')
	await flushPromises()
	const signed = JSON.parse(sentTo('paper_submit')[0].message)
	expect(signed.slice(1, 4)).toEqual(['C1', 's@x', 'n'])
	expect(signed[4].split(' ')).toHaveLength(128)
	expect(wrapper.get('[data-testid="confirmation"]').text()).toBe(
		'Attendance marked: Lab, 04 Dec 2026, 10:52.'
	)
})

it('shows an open class at home until its attendance closes', async () => {
	vi.useFakeTimers()
	answer({
		attendance_my_open: [
			{ live_class: 'C1', title: 'Lab', present: false, closes_in: 5 },
		],
		device_mine: { enrolled: true, status: 'Active' },
	})
	const wrapper = open(MarkAttendanceBanner)
	await flushPromises()
	expect(wrapper.text()).toContain('Lab')
	await vi.advanceTimersByTimeAsync(6000)
	expect(wrapper.text()).not.toContain('Lab')
	wrapper.unmount()
})

const sheet = (over = {}) => ({
	students: [
		{
			enrollment: 'E1',
			member_name: 'Ana',
			roll_number: 'R1',
			present: true,
			source: 'QR',
			clearest: 'x',
		},
		{
			enrollment: 'E2',
			member_name: 'Ben',
			roll_number: 'R2',
			present: false,
			source: null,
			clearest: null,
		},
	],
	open: false,
	closes_in: 0,
	minute_paper: true,
	ticks_locked: false,
	unlocks_in: 0,
	status: '',
	phones: { approved: 1, pending: 0 },
	batch: 'B',
	today: true,
	...over,
})

it('ticks one student at a time, by enrollment', async () => {
	answer({
		get_offline_attendance: sheet(),
		save_offline_attendance: { attended: 2 },
	})
	const wrapper = open(OfflineAttendanceButton, {
		liveClass: 'C1',
		title: 'Lab',
	})
	await wrapper.get('button').trigger('click')
	await flushPromises()
	expect(document.body.textContent).toContain('QR, with paper')
	document.querySelector<HTMLElement>('[aria-label="Ben present"]')!.click()
	await flushPromises()
	expect(sentTo('save_offline_attendance')).toEqual([
		{ live_class: 'C1', enrollments: ['E2'], present: true, note: undefined },
	])
	wrapper.unmount()
})

it('projects the code, and Esc closes attendance', async () => {
	answer({
		get_offline_attendance: sheet({
			open: true,
			closes_in: 500,
			ticks_locked: true,
			unlocks_in: 800,
			status: 'Attendance open',
		}),
		attendance_qr: {
			modules: ['10', '01'],
			next_in: 20,
			closes_in: 500,
			present: 1,
			enrolled: 2,
		},
	})
	const wrapper = open(OfflineAttendanceButton, {
		liveClass: 'C1',
		title: 'Lab',
	})
	await wrapper.get('button').trigger('click')
	await flushPromises()
	;[...document.querySelectorAll('button')]
		.find((button) => button.textContent?.includes('Show code'))!
		.click()
	await flushPromises()
	expect(
		document.querySelector('[data-testid="projector"] path')!.getAttribute('d')
	).toBe('M0 0h1v1h-1zM1 1h1v1h-1z')
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
	await flushPromises()
	expect(sentTo('attendance_close')).toHaveLength(1)
	wrapper.unmount()
})
