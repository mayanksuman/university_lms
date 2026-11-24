// The Classes tab's one class form (ClassForm: online or offline, new or edited) and
// an offline class's attendance sheet (OfflineAttendanceButton). Kept apart from
// upstream's liveClassForm.test.ts (FORK_GUIDELINES.md, section 1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, inject, provide } from 'vue'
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

const { call, close, batchData } = vi.hoisted(() => ({
	call: vi.fn(),
	close: vi.fn(),
	batchData: { value: {} as Record<string, unknown> },
}))

vi.mock('frappe-ui', () => {
	const input = () =>
		defineComponent({
			props: ['modelValue', 'label', 'type', 'placeholder', 'ariaLabel'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit }) =>
				() =>
					h('input', {
						'aria-label': props.label || props.ariaLabel,
						value: props.modelValue,
						onInput: (e: Event) =>
							emit('update:modelValue', (e.target as HTMLInputElement).value),
					}),
		})
	return {
		call,
		toast: { success: vi.fn(), error: vi.fn() },
		getCachedListResource: () => null,
		FormControl: input(),
		Combobox: input(),
		Button: defineComponent({
			props: ['label', 'disabled', 'loading', 'variant'],
			emits: ['click'],
			setup:
				(props, { emit, attrs, slots }) =>
				() =>
					h(
						'button',
						{
							...attrs,
							disabled: props.disabled,
							onClick: (e: Event) => emit('click', e),
						},
						[props.label, slots.default?.()],
					),
		}),
		RadioGroup: defineComponent({
			props: ['modelValue', 'label'],
			emits: ['update:modelValue'],
			setup(props, { emit, slots }) {
				provide('radio-group', {
					value: () => props.modelValue,
					pick: (value: string) => emit('update:modelValue', value),
				})
				return () => h('div', { role: 'radiogroup' }, slots.default?.())
			},
		}),
		Radio: defineComponent({
			props: ['value', 'label', 'disabled'],
			setup(props) {
				const group = inject('radio-group') as any
				return () =>
					h('input', {
						type: 'radio',
						value: props.value,
						checked: group.value() === props.value,
						disabled: props.disabled,
						onChange: () => group.pick(props.value),
					})
			},
		}),
		Checkbox: defineComponent({
			props: ['modelValue', 'disabled', 'label'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit, attrs }) =>
				() =>
					h('input', {
						type: 'checkbox',
						'aria-label': attrs['aria-label'] || props.label,
						checked: props.modelValue,
						disabled: props.disabled,
						onChange: (e: Event) =>
							emit('update:modelValue', (e.target as HTMLInputElement).checked),
					}),
		}),
		Switch: defineComponent({
			props: ['modelValue', 'label'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit, attrs }) =>
				() =>
					h(
						'button',
						{
							...attrs,
							'aria-checked': String(Boolean(props.modelValue)),
							onClick: () => emit('update:modelValue', !props.modelValue),
						},
						props.label,
					),
		}),
		TabButtons: defineComponent({
			props: ['modelValue', 'options'],
			emits: ['update:modelValue'],
			setup:
				(props, { emit }) =>
				() =>
					h(
						'div',
						(props.options ?? []).map((o: any) =>
							h(
								'button',
								{ onClick: () => emit('update:modelValue', o.value) },
								o.label,
							),
						),
					),
		}),
		Dialog: defineComponent({
			props: ['open'],
			setup:
				(props, { slots }) =>
				() =>
					props.open
						? h('div', { role: 'dialog' }, [
								slots.default?.(),
								slots.actions?.(),
							])
						: null,
		}),
	}
})
vi.mock('@/components/FormShell.vue', () => ({
	default: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				h('div', [slots.default?.(), slots.actions?.()]),
	}),
}))
vi.mock('@/components/HeaderButton.vue', () => ({
	default: defineComponent({
		props: ['label'],
		emits: ['click'],
		setup:
			(props, { emit }) =>
			() =>
				h('button', { onClick: (e: Event) => emit('click', e) }, props.label),
	}),
}))
vi.mock('@/composables/useBatchForms', () => ({
	batchRouteLocation: () => ({}),
	useBatchDetails: () => ({
		get data() {
			return batchData.value
		},
		loading: false,
	}),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close }),
}))
const { push } = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', () => ({
	useRoute: () => ({ hash: '#classes' }),
	useRouter: () => ({ push }),
}))
vi.mock('@/utils/', () => ({
	getTimezones: () => ['Asia/Kolkata'],
	getUserTimezone: () => 'Asia/Kolkata',
	openSettings: vi.fn(),
}))
vi.mock('@/components/Settings/GoogleApi/googleApi', () => ({
	canManageGoogleIntegrations: () => false,
}))
vi.mock('@/components/Settings/GoogleMeet/googleMeet', () => ({
	canManageGoogleMeet: () => false,
}))

import ClassForm from '@/pages/Forms/ClassForm.vue'
import OfflineAttendanceButton from '@/components/OfflineAttendanceButton.vue'

const global = {
	provide: { $user: { data: { name: 'i@example.com' } }, $dayjs: dayjs },
	mocks: { __: (t: string) => t },
}

const saveButton = (wrapper: VueWrapper) =>
	wrapper.findAll('button').find((b) => ['Create', 'Save'].includes(b.text()))!
const radio = (wrapper: VueWrapper, value: string) =>
	wrapper.get(`input[type="radio"][value="${value}"]`)
const startInput = (wrapper: VueWrapper) =>
	wrapper.get('input[aria-label="Start Date and Time"]')

beforeEach(() => {
	call.mockReset()
	close.mockReset()
	batchData.value = { can_schedule_classes: true }
	vi.useFakeTimers({ toFake: ['Date'] })
	vi.setSystemTime(new Date(2026, 10, 24, 14, 37))
})
afterEach(() => vi.useRealTimers())

describe('ClassForm', () => {
	it('is offline, today at the current hour for 60 minutes, without a meeting account', async () => {
		call.mockResolvedValue({ name: 'C1' })
		const wrapper = mount(ClassForm, { props: { batchName: 'B1' }, global })
		await flushPromises()
		expect(
			(radio(wrapper, 'Online').element as HTMLInputElement).disabled,
		).toBe(true)
		expect(
			(radio(wrapper, 'Offline').element as HTMLInputElement).checked,
		).toBe(true)
		await wrapper.get('input[aria-label="Title"]').setValue('Lab')
		await saveButton(wrapper).trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith(
			'lms.lms.offline_class.create_offline_class',
			{
				batch_name: 'B1',
				title: 'Lab',
				description: '',
				date: '2026-11-24',
				time: '14:00',
				duration: 60,
				timezone: 'Asia/Kolkata',
			},
		)
		expect(close).toHaveBeenCalled()
	})

	it('books an online class through the batch provider, in the future only', async () => {
		batchData.value = {
			can_schedule_classes: true,
			conferencing_provider: 'Zoom',
			zoom_account: 'zoom-1',
		}
		call.mockResolvedValue({})
		const wrapper = mount(ClassForm, { props: { batchName: 'B1' }, global })
		await flushPromises()
		expect((radio(wrapper, 'Online').element as HTMLInputElement).checked).toBe(
			true,
		)
		await wrapper.get('input[aria-label="Title"]').setValue('Talk')
		await startInput(wrapper).setValue('2026-11-24 10:00')
		await saveButton(wrapper).trigger('click')
		await flushPromises()
		expect(call).not.toHaveBeenCalled() // in the past
		await startInput(wrapper).setValue('2026-11-25 10:00')
		await saveButton(wrapper).trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith(
			'lms.lms.doctype.lms_batch.lms_batch.create_live_class',
			{
				batch_name: 'B1',
				zoom_account: 'zoom-1',
				auto_recording: 'No Recording',
				title: 'Talk',
				description: '',
				date: '2026-11-25',
				time: '10:00',
				duration: 60,
				timezone: 'Asia/Kolkata',
			},
		)
		// Switching to offline fills in today's current hour.
		await radio(wrapper, 'Offline').trigger('change')
		expect((startInput(wrapper).element as HTMLInputElement).value).toBe(
			'2026-11-24 14:00',
		)
	})

	it('edits an existing class with set_value, its type fixed', async () => {
		call.mockResolvedValueOnce({
			title: 'Old',
			description: 'd',
			date: '2026-11-20',
			time: '10:00:00',
			duration: 45,
			timezone: 'Asia/Kolkata',
			conferencing_provider: 'Offline',
		})
		const wrapper = mount(ClassForm, {
			props: { batchName: 'B1', liveClassName: 'C9' },
			global,
		})
		await flushPromises()
		expect(
			(radio(wrapper, 'Offline').element as HTMLInputElement).disabled,
		).toBe(true)
		await wrapper.get('input[aria-label="Title"]').setValue('New')
		call.mockResolvedValueOnce({})
		await saveButton(wrapper).trigger('click')
		await flushPromises()
		expect(call).toHaveBeenLastCalledWith('frappe.client.set_value', {
			doctype: 'LMS Live Class',
			name: 'C9',
			fieldname: {
				title: 'New',
				description: 'd',
				date: '2026-11-20',
				time: '10:00',
				duration: 45,
				timezone: 'Asia/Kolkata',
			},
		})
	})
})

describe('OfflineAttendanceButton', () => {
	const students = [
		{
			member: 'a@x',
			member_name: 'Asha Rao',
			roll_number: '24CS001',
			present: true,
			source: 'QR',
			paper: true,
		},
		{
			member: 'b@x',
			member_name: 'Bilal Khan',
			roll_number: '24CS002',
			present: false,
			source: null,
			paper: false,
		},
		{
			member: 'c@x',
			member_name: 'Chen Wei',
			roll_number: '24CS003',
			present: false,
			source: null,
			paper: false,
		},
	]
	const state = (overrides = {}) => ({
		students,
		open: false,
		closes_in: 0,
		minute_paper: true,
		ticks_locked: false,
		unlocks_in: 0,
		status: '',
		phones: { approved: 2, pending: 0 },
		batch: 'B1',
		today: true,
		...overrides,
	})
	const sheet = async (overrides = {}) => {
		call.mockResolvedValueOnce(state(overrides))
		const wrapper = mount(OfflineAttendanceButton, {
			props: { liveClass: 'C1', title: 'Lab' },
			global,
		})
		await wrapper.get('button').trigger('click')
		await flushPromises()
		return wrapper
	}
	const names = (wrapper: VueWrapper) =>
		wrapper.findAll('tbody tr td:nth-child(2)').map((td) => td.text())
	const search = (wrapper: VueWrapper) =>
		wrapper.get('input[aria-label="Search by name or roll number"]')
	const button = (wrapper: VueWrapper, text: string) =>
		wrapper.findAll('button').find((b) => b.text() === text)!

	it('before attendance: says how many phones are ready, and links to waiting ones', async () => {
		const wrapper = await sheet({ phones: { approved: 2, pending: 1 } })
		expect(wrapper.get('[data-testid="stage-before"]').text()).toContain(
			'2 of 3 students have an approved phone',
		)
		await wrapper.get('[data-testid="pending-phones"]').trigger('click')
		expect(push).toHaveBeenCalledWith({
			name: 'BatchDetail',
			params: { batchName: 'B1' },
			query: { phone: 'waiting' },
			hash: '#dashboard',
		})
	})

	it('while open: the count, the room check, and who is missing first', async () => {
		const wrapper = await sheet({
			open: true,
			closes_in: 300,
			ticks_locked: true,
		})
		expect(wrapper.get('[data-testid="stage-live"]').text()).toContain(
			'1 of 3 marked',
		)
		expect(wrapper.find('[data-testid="spot-check"]').exists()).toBe(true)
		expect(names(wrapper)).toEqual(['Bilal Khan', 'Chen Wei', 'Asha Rao'])
	})

	it('after closing: waits for papers, then shows the attendance, then the report', async () => {
		const ending = await sheet({
			status: 'Attendance open',
			ticks_locked: true,
			unlocks_in: 200,
		})
		expect(ending.get('[data-testid="stage-ending"]').text()).toContain(
			'Collecting minute papers · 3:20',
		)
		// 200 of the 300 s left: the bar drains from full to empty.
		expect(
			ending
				.get('[data-testid="papers-time-left"]')
				.attributes('aria-valuenow'),
		).toBe('67')
		// Closed by mistake: it can be started again at once, with a new code.
		call.mockResolvedValueOnce({})
		call.mockResolvedValueOnce(state({ open: true, closes_in: 600 }))
		call.mockResolvedValue({
			modules: ['1'],
			next_in: 30,
			closes_in: 600,
			present: 1,
			enrolled: 3,
		})
		await button(ending, 'Start again').trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.minute_paper.attendance_start', {
			live_class: 'C1',
			minute_paper: 1,
		})
		ending.unmount()
		call.mockReset()
		const after = await sheet({ status: 'Ended' })
		expect(after.find('[data-testid="stage-after"]').exists()).toBe(true)
		expect(after.find('tbody').exists()).toBe(true) // the attendance first
		await button(after, 'Report').trigger('click')
		expect(after.find('tbody').exists()).toBe(false) // then the report
	})

	it('lists roll number and name, by roll number, searchable and filterable', async () => {
		const wrapper = await sheet()
		expect(
			wrapper.findAll('tbody tr td:first-child').map((td) => td.text()),
		).toEqual(['24CS001', '24CS002', '24CS003'])
		await search(wrapper).setValue('cs003')
		expect(names(wrapper)).toEqual(['Chen Wei'])
		await search(wrapper).setValue('')
		await wrapper.get('[data-testid="attendance-absent-only"]').trigger('click')
		expect(names(wrapper)).toEqual(['Bilal Khan', 'Chen Wei'])
	})

	it('saves each tick at once, for that student only', async () => {
		const wrapper = await sheet()
		call.mockResolvedValueOnce({ attended: 2 })
		call.mockResolvedValueOnce(state())
		await wrapper.get('input[aria-label="Bilal Khan present"]').setValue(true)
		await flushPromises()
		expect(call).toHaveBeenCalledWith(
			'lms.lms.offline_class.save_offline_attendance',
			{
				live_class: 'C1',
				members: ['b@x'],
				present: 1,
				note: undefined,
			},
		)
	})

	it('disables ticks while QR marking is under way', async () => {
		const wrapper = await sheet({ ticks_locked: true })
		expect(
			(
				wrapper.get('input[aria-label="Bilal Khan present"]')
					.element as HTMLInputElement
			).disabled,
		).toBe(true)
	})

	it('starts attendance with the minute paper choice', async () => {
		const wrapper = await sheet({ minute_paper: false })
		call.mockResolvedValueOnce({})
		call.mockResolvedValueOnce(
			state({ open: true, closes_in: 600, ticks_locked: true }),
		)
		call.mockResolvedValue({
			modules: ['1'],
			next_in: 30,
			closes_in: 600,
			present: 1,
			enrolled: 3,
		})
		await button(wrapper, 'Start attendance').trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.minute_paper.attendance_start', {
			live_class: 'C1',
			minute_paper: 0,
		})
		wrapper.unmount()
	})
})

describe('OfflineAttendanceButton projector', () => {
	const sheet = (open: boolean) => ({
		students: [],
		open,
		closes_in: open ? 600 : 0,
		minute_paper: true,
		ticks_locked: true, // just closed: papers can still arrive
		unlocks_in: open ? 900 : 300,
		status: 'Attendance open',
		phones: { approved: 0, pending: 0 },
		batch: 'B1',
		today: true,
	})

	async function project() {
		call.mockResolvedValueOnce(sheet(true))
		call.mockResolvedValue({
			modules: ['1'],
			next_in: 30,
			closes_in: 600,
			present: 0,
			enrolled: 0,
		})
		const wrapper = mount(OfflineAttendanceButton, {
			props: { liveClass: 'C1', title: 'Lab' },
			global,
			attachTo: document.body,
		})
		await wrapper.get('button').trigger('click')
		await flushPromises()
		await wrapper
			.findAll('button')
			.find((b) => b.text() === 'Show code')!
			.trigger('click')
		await flushPromises()
		expect(projector()).not.toBeNull()
		expect(wrapper.find('[role="dialog"]').exists()).toBe(false) // hidden, not closed
		call.mockResolvedValueOnce({ closed: true })
		call.mockResolvedValueOnce(sheet(false))
		return wrapper
	}
	const projector = () => document.querySelector('[data-testid="projector"]')

	async function expectClosed(wrapper: any) {
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.minute_paper.attendance_close', {
			live_class: 'C1',
		})
		expect(projector()).toBeNull()
		expect(wrapper.find('[role="dialog"]').exists()).toBe(true) // back in front
		// Who didn't mark is what's left to check: the list shows them only.
		expect(
			wrapper
				.get('[data-testid="attendance-absent-only"]')
				.attributes('aria-checked'),
		).toBe('true')
		wrapper.unmount()
	}

	it('closes attendance from its button', async () => {
		const wrapper = await project()
		;(
			[...projector()!.querySelectorAll('button')].find(
				(b) => b.textContent?.trim() === 'Close attendance',
			) as HTMLButtonElement
		).click()
		await expectClosed(wrapper)
	})

	it('closes attendance on Esc', async () => {
		const wrapper = await project()
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
		await expectClosed(wrapper)
	})
})
