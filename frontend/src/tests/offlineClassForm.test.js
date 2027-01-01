import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import dayjs from '@/utils/dayjs'
import { installFrappe, methodOf } from './helpers/frappe'

const close = vi.hoisted(() => vi.fn())
vi.mock('vue-router', async (real) => ({
	...(await real()),
	useRoute: () => ({ hash: '#classes' }),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close }),
}))

import OfflineClassForm from '@/pages/Forms/OfflineClassForm.vue'

const STORED = {
	title: 'Old',
	description: 'd',
	date: '2026-11-20',
	time: '10:00:00',
	duration: 45,
	timezone: 'Asia/Kolkata',
}

const open = async (props, stored) => {
	const { frappe, requests } = installFrappe((req) =>
		req.url.includes('LMS Live Class') ||
		req.url.includes('LMS%20Live%20Class')
			? { data: { data: stored } }
			: { data: { message: { can_schedule_classes: true } } }
	)
	const wrapper = shallowMount(OfflineClassForm, {
		props: { batchName: 'b1', ...props },
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $dayjs: dayjs, $user: { data: { name: 'i' } } },
			mocks: { __: globalThis.__ },
			stubs: {
				FormShell: {
					template: '<div><slot /><slot name="actions" /></div>',
				},
			},
		},
	})
	await flushPromises()
	const save = async (title) => {
		wrapper
			.findAllComponents({ name: 'FormControl' })
			.find((field) => field.props('label') === 'Title')
			.vm.$emit('update:modelValue', title)
		await wrapper.findComponent({ name: 'HeaderButton' }).vm.$emit('click')
		await flushPromises()
		return requests
			.filter((req) => /create_offline|set_value/.test(req.url))
			.map((req) => [methodOf(req), JSON.parse(req.data)])
	}
	return { save }
}

beforeEach(() => {
	close.mockReset()
	vi.useFakeTimers({ toFake: ['Date'] })
	vi.setSystemTime(new Date(2026, 10, 24, 14, 37))
})
afterEach(() => vi.useRealTimers())

it('adds a class today at the current hour, for an hour', async () => {
	const { save } = await open({})
	const [[method, sent]] = await save('Lab')
	expect(method).toBe('lms.lms.offline_class.create_offline_class')
	expect(sent).toMatchObject({
		batch: 'b1',
		title: 'Lab',
		date: '2026-11-24',
		time: '14:00',
		duration: 60,
	})
	expect(close).toHaveBeenCalled()
})

it('edits a class, and only its text once it has attendance', async () => {
	let { save } = await open(
		{ liveClassName: 'c1' },
		{ ...STORED, attendees: 0 }
	)
	let [[, sent]] = await save('New')
	expect(sent.fieldname).toEqual({ ...STORED, title: 'New', time: '10:00' })
	;({ save } = await open(
		{ liveClassName: 'c2' },
		{ ...STORED, attendees: 3 }
	))
	;[[, sent]] = await save('New')
	expect(sent.fieldname).toEqual({ title: 'New', description: 'd' })
})
