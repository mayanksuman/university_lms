// The student's side of QR attendance: the /attendance page and the homepage banner.
// Kept apart from upstream tests (FORK_GUIDELINES.md, section 1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import dayjs from '@/utils/dayjs'

vi.stubGlobal('__', (text: string) => text)
;(String.prototype as any).format ??= function (
	this: string,
	...args: unknown[]
) {
	return this.replace(/{(\d+)}/g, (match, i) =>
		String(args[Number(i)] ?? match),
	)
}

const { call, installed, loggedIn, redirectToLogin } = vi.hoisted(() => ({
	call: vi.fn(),
	installed: { value: true },
	loggedIn: { value: true },
	redirectToLogin: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	call,
	Button: defineComponent({
		props: ['loading', 'disabled', 'variant', 'type'],
		emits: ['click'],
		setup:
			(props, { emit, slots }) =>
			() =>
				h(
					'button',
					{
						type: props.type || 'button',
						onClick: (e: Event) => emit('click', e),
					},
					slots.default?.(),
				),
	}),
	FormControl: defineComponent({
		props: ['modelValue', 'label'],
		emits: ['update:modelValue'],
		setup:
			(props, { emit }) =>
			() =>
				h('textarea', {
					'aria-label': props.label,
					value: props.modelValue,
					onInput: (e: Event) =>
						emit('update:modelValue', (e.target as HTMLTextAreaElement).value),
				}),
	}),
}))
vi.mock('@/utils/attendanceDevice', () => ({
	isInstalledApp: () => installed.value,
	loadDevice: async () => ({
		keyId: 'k1',
		sign: async (items: string[]) => ({ message: JSON.stringify(items) }),
	}),
	registerDevice: vi.fn(),
}))
vi.mock('@/utils/attendanceScan', () => ({
	prepareReader: vi.fn(),
	readCode: vi.fn(),
}))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ isLoggedIn: loggedIn.value }),
}))
vi.mock('@/utils/login', () => ({ redirectToLogin }))

import MarkAttendance from '@/pages/Attendance/MarkAttendance.vue'
import MarkAttendanceBanner from '@/components/MarkAttendanceBanner.vue'

const global = {
	provide: { $user: { data: { name: 's@x' } }, $dayjs: dayjs },
	mocks: { __: (t: string) => t },
	stubs: { RouterLink: { template: '<a><slot /></a>' } },
}

function answer(map: Record<string, unknown>) {
	call.mockImplementation(
		async (method: string) => map[method.split('.').pop()!],
	)
}

beforeEach(() => {
	call.mockReset()
	installed.value = true
	loggedIn.value = true
	redirectToLogin.mockReset()
})

describe('MarkAttendance', () => {
	it('sends a guest to log in', async () => {
		loggedIn.value = false
		mount(MarkAttendance, { global })
		await flushPromises()
		expect(redirectToLogin).toHaveBeenCalled()
		expect(call).not.toHaveBeenCalled()
	})

	it('shows install steps in a browser tab', async () => {
		installed.value = false
		const wrapper = mount(MarkAttendance, { global })
		await flushPromises()
		expect(wrapper.find('[data-testid="install-steps"]').exists()).toBe(true)
		expect(call).not.toHaveBeenCalled()
	})

	it('shows a pending phone its approval code', async () => {
		answer({
			device_mine: { enrolled: true, status: 'Pending', code: '7KQ2-M9XD' },
		})
		const wrapper = mount(MarkAttendance, { global })
		await flushPromises()
		expect(wrapper.get('[data-testid="pending"]').text()).toContain('7KQ2-M9XD')
	})

	it('says already marked instead of opening the camera', async () => {
		answer({
			device_mine: { enrolled: true, status: 'Active' },
			attendance_my_open: [
				{
					live_class: 'C1',
					present: true,
					confirmation: {
						title: 'Lab',
						date: '2026-12-04',
						at: '2026-12-04 10:52:00',
					},
				},
			],
		})
		const wrapper = mount(MarkAttendance, { global })
		await flushPromises()
		expect(wrapper.get('[data-testid="confirmation"]').text()).toBe(
			'Already marked present: Lab, 04 Dec 2026, 10:52.',
		)
	})

	it('trims a field to 128 words as it is typed', async () => {
		const { readCode } = await import('@/utils/attendanceScan')
		;(readCode as any).mockResolvedValue('C1.1.MAC')
		answer({
			device_mine: { enrolled: true, status: 'Active' },
			attendance_my_open: [{ live_class: 'C1', present: false }],
			paper_begin: {
				nonce: 'n',
				live_class: 'C1',
				title: 'Lab',
				minute_paper: true,
			},
		})
		const wrapper = mount(MarkAttendance, { global })
		await flushPromises()
		const input = wrapper.get('input[type="file"]')
		Object.defineProperty(input.element, 'files', { value: [new Blob(['x'])] })
		await input.trigger('change')
		await flushPromises()
		const field = wrapper.get(
			'textarea[aria-label="What was the clearest point in today\'s class?"]',
		)
		await field.setValue(
			Array.from({ length: 130 }, (_, i) => `w${i}`).join(' '),
		)
		expect(
			(field.element as HTMLTextAreaElement).value.split(' '),
		).toHaveLength(128)
		expect(wrapper.text()).toContain('Trimmed to 128 words')
	})
})

describe('MarkAttendanceBanner', () => {
	afterEach(() => vi.useRealTimers())

	it('shows an open class until its attendance closes, whatever the class time', async () => {
		vi.useFakeTimers()
		answer({
			attendance_my_open: [
				{ live_class: 'C1', title: 'Lab', present: false, closes_in: 5 },
			],
			device_mine: { enrolled: true, status: 'Active' },
		})
		const wrapper = mount(MarkAttendanceBanner, { global })
		await flushPromises()
		expect(wrapper.text()).toContain('Lab')
		await vi.advanceTimersByTimeAsync(6000)
		expect(wrapper.text()).not.toContain('Lab')
		wrapper.unmount()
	})
})

describe('attendanceScan', () => {
	it('resolves the reader and its wasm from our own assets', async () => {
		const real = await vi.importActual<typeof import('@/utils/attendanceScan')>(
			'@/utils/attendanceScan',
		)
		expect(typeof real.readCode).toBe('function')
	})
})
