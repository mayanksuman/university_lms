// A student's phone for QR attendance in the batch dashboard's student list: the Phone
// column's badge and the dialog that approves, rejects or revokes it. Kept apart from
// upstream tests (FORK_GUIDELINES.md, section 1).
import { beforeEach, describe, expect, it, vi } from 'vitest'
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

const { call } = vi.hoisted(() => ({ call: vi.fn() }))

vi.mock('frappe-ui', () => ({
	call,
	toast: { success: vi.fn(), error: vi.fn() },
	Avatar: defineComponent({ setup: () => () => h('span') }),
	Dropdown: defineComponent({
		setup:
			(_p, { slots }) =>
			() =>
				slots.default?.(),
	}),
	Badge: defineComponent({
		props: ['label', 'theme'],
		setup: (props) => () =>
			h('span', { 'data-theme': props.theme }, props.label),
	}),
	Button: defineComponent({
		props: ['loading', 'variant', 'theme', 'icon', 'label'],
		emits: ['click'],
		setup:
			(props, { emit, slots }) =>
			() =>
				h(
					'button',
					{ onClick: () => emit('click') },
					slots.default?.() ?? props.label,
				),
	}),
	FormControl: defineComponent({
		props: ['modelValue', 'ariaLabel'],
		emits: ['update:modelValue'],
		setup:
			(props, { emit }) =>
			() =>
				h('input', {
					'aria-label': props.ariaLabel,
					value: props.modelValue,
					onInput: (e: Event) =>
						emit('update:modelValue', (e.target as HTMLInputElement).value),
				}),
	}),
	Dialog: defineComponent({
		props: ['open'],
		setup:
			(props, { slots }) =>
			() =>
				props.open
					? h('div', { role: 'dialog' }, [slots.default?.(), slots.actions?.()])
					: null,
	}),
}))

const { students } = vi.hoisted(() => ({ students: { options: null as any } }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }) }))
vi.mock('@/composables/dashboard/useDashboard', () => ({
	useStudentReminder: () => ({ sendReminder: vi.fn() }),
}))
vi.mock('@/composables/dashboard/useDashboardStudents', async () => {
	const { ref } = await import('vue')
	return {
		useDashboardStudents: (options: any) => {
			students.options = options
			return {
				search: ref(''),
				pageLength: ref(20),
				rows: ref([]),
				total: ref(0),
				start: ref(0),
				loading: ref(false),
				error: ref(null),
				reload: vi.fn(),
				listKey: ref('k'),
				filterChoices: ref([]),
				showPage: vi.fn(),
				pending: ref([]),
				showRemoveDialog: ref(false),
				confirmRemove: vi.fn(),
				confirmBulkRemove: vi.fn(),
				removeActions: ref([]),
			}
		},
	}
})
vi.mock('@/components/Dashboard/DashboardStudentList.vue', () => ({
	default: defineComponent({
		props: ['filterLabel'],
		emits: ['clearFilter'],
		setup:
			(props, { slots, emit }) =>
			() =>
				h('div', [
					slots.toolbar?.(),
					props.filterLabel &&
						h(
							'button',
							{ 'data-testid': 'chip', onClick: () => emit('clearFilter') },
							props.filterLabel,
						),
				]),
	}),
}))

import BatchStudentsPanel from '@/pages/Batches/components/BatchStudentsPanel.vue'
import StudentPhoneDialog from '@/components/StudentPhoneDialog.vue'
import BatchStudentRowCell from '@/pages/Batches/components/BatchStudentRowCell.vue'

const global = {
	provide: { $dayjs: dayjs },
	mocks: { __: (t: string) => t },
}

const student = (phone: Record<string, unknown> | undefined) =>
	({
		member: 's@x',
		member_name: 'Asha Rao',
		phone: phone && {
			status: null,
			pending: null,
			pending_since: null,
			active: null,
			...phone,
		},
	}) as any

const button = (wrapper: any, text: string) =>
	wrapper.findAll('button').find((b: any) => b.text() === text)

beforeEach(() => call.mockReset())

describe('Phone column', () => {
	it.each([
		[{ status: 'Pending' }, 'Waiting'],
		[{ status: 'Active' }, 'Approved'],
		[{ status: 'Revoked' }, 'Revoked'],
		[{ status: null }, '—'],
	])('shows %o as %s', (phone, label) => {
		const wrapper = mount(BatchStudentRowCell, {
			props: {
				columnKey: 'phone',
				student: student(phone),
				actions: [],
				compact: false,
			},
			global,
		})
		expect(wrapper.text()).toBe(label)
	})
})

describe('StudentPhoneDialog', () => {
	it('approves a waiting phone with the code it shows', async () => {
		call.mockResolvedValue({ status: 'Active' })
		const wrapper = mount(StudentPhoneDialog, {
			props: {
				open: true,
				student: student({
					status: 'Pending',
					pending: 'D2',
					pending_since: '2026-12-04 09:00:00',
					active: 'D1',
				}),
			},
			global,
		})
		await wrapper
			.get('input[aria-label="Code shown on the phone"]')
			.setValue('7KQ2-M9XD')
		await button(wrapper, 'Approve').trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.minute_paper.device_approve', {
			device: 'D2',
			code: '7KQ2-M9XD',
		})
		expect(wrapper.emitted('changed')).toHaveLength(1)
	})

	it('revokes an approved phone', async () => {
		call.mockResolvedValue({ status: 'Revoked' })
		const wrapper = mount(StudentPhoneDialog, {
			props: {
				open: true,
				student: student({ status: 'Active', active: 'D1' }),
			},
			global,
		})
		expect(button(wrapper, 'Approve')).toBeUndefined()
		await button(wrapper, 'Revoke phone').trigger('click')
		await flushPromises()
		expect(call).toHaveBeenCalledWith('lms.lms.minute_paper.device_revoke', {
			device: 'D1',
		})
	})
})

describe('Phones waiting filter', () => {
	const paging = { start: 0, page_length: 20 }

	it('lists the students whose phone waits, for the batch instructors', async () => {
		const wrapper = mount(BatchStudentsPanel, {
			props: { batchName: 'B1', canRemove: true },
			global,
		})
		expect(students.options.params(paging).phone).toBeNull()
		await button(wrapper, 'Phones waiting').trigger('click')
		expect(students.options.params(paging).phone).toBe('waiting')
		expect(wrapper.get('[data-testid="chip"]').text()).toBe('Phones waiting')
		expect(button(wrapper, 'Phones waiting')?.attributes('data-testid')).toBe(
			'chip',
		) // the toolbar button gives way to the clearable chip
		await wrapper.get('[data-testid="chip"]').trigger('click')
		expect(students.options.params(paging).phone).toBeNull()
	})

	it('is not offered to TAs', () => {
		const wrapper = mount(BatchStudentsPanel, {
			props: { batchName: 'B1', canRemove: false },
			global,
		})
		expect(button(wrapper, 'Phones waiting')).toBeUndefined()
	})
})
