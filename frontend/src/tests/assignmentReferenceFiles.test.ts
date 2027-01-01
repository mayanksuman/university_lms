// An assignment's reference files: listed for learners, edited in the form
// (lms/lms/assignment_files.py attaches them on save).
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import AssignmentReferenceFiles from '@/components/AssignmentReferenceFiles.vue'

const uploadFile = vi.hoisted(() => vi.fn())
vi.mock('@/utils/chunkedUpload', () => ({ uploadFile }))

const FILES = ['sheet.pdf', 'data.csv'].map((file_name) => ({
	file_url: `/private/files/${file_name}`,
	file_name,
}))
const render = (props: Record<string, unknown>) =>
	mount(AssignmentReferenceFiles, {
		props,
		global: { mocks: { __: globalThis.__ } },
	})

it('lists the files as downloads for learners, and nothing without any', () => {
	const wrapper = render({ modelValue: FILES })
	expect(
		wrapper.findAll('a').map((a) => [a.text(), a.attributes('href')])
	).toEqual([
		['sheet.pdf', '/private/files/sheet.pdf'],
		['data.csv', '/private/files/data.csv'],
	])
	expect(wrapper.find('button').exists()).toBe(false)
	expect(render({ modelValue: null }).find('section').exists()).toBe(false)
})

it('adds an upload, kept private, and removes a file in the form', async () => {
	uploadFile.mockResolvedValue({
		file_url: '/private/files/new.csv',
		file_name: 'new.csv',
	})
	const wrapper = render({ modelValue: JSON.stringify(FILES), editable: true })
	const names = () =>
		JSON.parse(wrapper.emitted('update:modelValue')!.at(-1)![0] as string).map(
			(file: { file_name: string }) => file.file_name
		)
	await wrapper.get('button[aria-label="Remove sheet.pdf"]').trigger('click')
	expect(names()).toEqual(['data.csv'])

	const input = wrapper.get('input[type="file"]')
	Object.defineProperty(input.element, 'files', {
		value: [new File(['x'], 'new.csv')],
	})
	await input.trigger('change')
	await flushPromises()
	expect(names()).toEqual(['sheet.pdf', 'data.csv', 'new.csv'])
	expect(uploadFile.mock.calls[0][1]).toMatchObject({ private: true })
})
