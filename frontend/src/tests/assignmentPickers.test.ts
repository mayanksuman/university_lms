// An assignment's upload picker offers only the formats the server takes
// (lms/lms/assignment_attachment.py FORMATS): no WebP or SVG for Image, and no
// MP3, AAC, OGA, Opus or WebA for Audio.
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const state = vi.hoisted(() => ({
	assignment: null as Record<string, unknown> | null,
}))

const passThrough = vi.hoisted(() => async () => {
	const { defineComponent, h } = await import('vue')
	return {
		default: defineComponent({
			setup:
				(_p, { slots }) =>
				() =>
					h('div', slots.default?.()),
		}),
	}
})

vi.mock('frappe-ui', () => ({
	Badge: defineComponent({ render: () => h('span') }),
	KeyboardShortcut: defineComponent({ render: () => h('span') }),
	Button: defineComponent({ render: () => h('button') }),
	ErrorMessage: defineComponent({ render: () => h('span') }),
	FormControl: defineComponent({ render: () => h('input') }),
	Skeleton: defineComponent({ render: () => h('div') }),
	Tooltip: defineComponent({ render: () => h('div') }),
	call: vi.fn(),
	toast: { error: vi.fn(), success: vi.fn() },
	createResource: () => reactive({ data: state.assignment, reload: vi.fn() }),
	createDocumentResource: () =>
		reactive({ doc: null, reload: vi.fn(), setValue: { submit: vi.fn() } }),
}))
vi.mock('@/router', () => ({
	default: { push: vi.fn(), currentRoute: { value: { query: {} } } },
}))
vi.mock('@/utils', () => ({
	validateFile: vi.fn(),
	assignmentVideoExtensions: ['mp4', 'mov'],
}))
vi.mock('@/composables/useGradingLock', () => ({
	useGradingLock: () => ({ locked: false, graderName: null, opensOn: null }),
}))
vi.mock('@/components/Assessment/AssignmentUploadPrompt.vue', passThrough)
// Upstream's Assignment.vue uploads through ChunkedFileUploader, not frappe-ui's FileUploader.
vi.mock('@/components/Controls/ChunkedFileUploader.vue', () => ({
	default: defineComponent({
		name: 'ChunkedFileUploader',
		props: ['fileTypes', 'upload'],
		setup: (p) => () =>
			h('div', {
				'data-testid': 'picker',
				'data-types': p.fileTypes?.join(' '),
			}),
	}),
}))
const uploadArchive = vi.hoisted(() => vi.fn())
vi.mock('@/utils/archiveUpload', () => ({ uploadArchive }))
vi.mock('@/components/RichTextEditor.vue', passThrough)

import Assignment from '@/components/Assignment.vue'

const translate = (message: string) =>
	/{\d+}/.test(message)
		? {
				format: (...a: unknown[]) =>
					message.replace(/{(\d+)}/g, (_m, i) => String(a[Number(i)])),
			}
		: message

const mountFor = async (type: string) => {
	state.assignment = { title: 'Work', type, question: '<p>Q</p>' }
	const wrapper = mount(Assignment, {
		props: { assignmentID: 'ASG-1', submissionName: 'new' },
		global: {
			provide: { $user: { data: { name: 'learner@example.com' } } },
			mocks: { __: translate },
		},
	})
	await flushPromises()
	return wrapper
}

const picker = async (type: string) =>
	(await mountFor(type)).get('[data-testid="picker"]')

const pickerTypes = async (type: string) =>
	(await picker(type)).attributes('data-types')!.split(' ')

describe('assignment upload picker', () => {
	it('offers PNG and JPG for an Image assignment, not WebP or SVG', async () => {
		const types = await pickerTypes('Image')
		expect(types).toEqual(['.png', '.jpg', '.jpeg', 'image/png', 'image/jpeg'])
	})

	it('offers M4A and Ogg for an Audio assignment', async () => {
		expect(await pickerTypes('Audio')).toEqual(['.m4a', '.ogg'])
	})

	// upload_file refuses archives from learners (no desk access).
	it('uploads an Archive assignment through LMS, every other type through upload_file', async () => {
		const uploader = async (type: string) =>
			(await mountFor(type)).findComponent({ name: 'ChunkedFileUploader' })
		const upload = (await uploader('Archive')).props('upload')
		const file = new File(['x'], 'work.zip')
		const onProgress = vi.fn()
		await upload(file, onProgress)
		expect(uploadArchive).toHaveBeenCalledWith('ASG-1', file, onProgress)
		expect((await uploader('PDF')).props('upload')).toBeUndefined()
	})
})
