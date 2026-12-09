// An assignment's reference files: listed for learners, edited in the form
// (lms/lms/assignment_files.py attaches them on save).
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { translate } from './helpers/translate'
import AssignmentReferenceFiles from '@/components/AssignmentReferenceFiles.vue'

vi.mock('frappe-ui', () => ({
	Button: defineComponent({
		emits: ['click'],
		setup:
			(_p, { slots, emit, attrs }) =>
			() =>
				h('button', { ...attrs, onClick: () => emit('click') }, [
					slots.icon?.(),
					slots.default?.(),
				]),
	}),
	// Hands its slot a selector that "uploads" a fixed file at once.
	FileUploader: defineComponent({
		props: ['private'],
		emits: ['success'],
		setup:
			(_p, { slots, emit }) =>
			() =>
				slots.default?.({
					uploading: false,
					progress: 0,
					openFileSelector: () =>
						emit('success', { file_url: '/private/files/new.csv', file_name: 'new.csv' }),
				}),
	}),
}))

const STORED = JSON.stringify([
	{ file_url: '/private/files/sheet.pdf', file_name: 'sheet.pdf' },
	{ file_url: '/private/files/data.csv', file_name: 'data.csv' },
])

const render = (props: Record<string, unknown>) =>
	mount(AssignmentReferenceFiles, { props, global: { mocks: { __: translate } } })

describe('AssignmentReferenceFiles', () => {
	it('lists the files as downloads for learners, and nothing without any', () => {
		const wrapper = render({ modelValue: STORED })
		const links = wrapper.findAll('a')
		expect(links.map((a) => [a.text(), a.attributes('href')])).toEqual([
			['sheet.pdf', '/private/files/sheet.pdf'],
			['data.csv', '/private/files/data.csv'],
		])
		expect(wrapper.find('button').exists()).toBe(false)
		expect(render({ modelValue: null }).html()).toBe('<!--v-if-->')
		expect(render({ modelValue: 'not json' }).html()).toBe('<!--v-if-->')
	})

	it('adds an upload and removes a file in the form', async () => {
		const wrapper = render({ modelValue: STORED, editable: true })
		await wrapper.get('button[aria-label="Remove sheet.pdf"]').trigger('click')
		const buttons = wrapper.findAll('button')
		await buttons[buttons.length - 1].trigger('click') // Add a file
		const emitted = wrapper.emitted('update:modelValue')!.map(([v]) => JSON.parse(v as string))
		expect(emitted[0].map((f: { file_name: string }) => f.file_name)).toEqual(['data.csv'])
		expect(emitted[1].map((f: { file_name: string }) => f.file_name)).toEqual([
			'sheet.pdf',
			'data.csv',
			'new.csv',
		])
	})
})
