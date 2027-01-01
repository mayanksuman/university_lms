import { describe, expect, it, vi } from 'vitest'
import { Attachment } from '@/utils/attachment'
import { attachmentName } from '@/utils/attachmentFile'

// The plugin fetches the site's translations.
vi.mock('@/translation', () => ({
	default: (app: { config: { globalProperties: Record<string, unknown> } }) => {
		app.config.globalProperties.__ = globalThis.__
	},
}))

const served =
	'/api/method/lms.lms.doctype.course_lesson.course_lesson.serve_resource?file_url=/private/files/Book%20One.pdf'

describe('a Link File block', () => {
	it('is called Link File in the editor menu', () => {
		expect(Attachment.toolbox.title).toBe('Link File')
	})

	it('offers the file as a download and never embeds it', () => {
		const tool = new Attachment({
			data: {
				file_url: served,
				file_name: 'Book One.pdf',
				file_size: 2_621_440,
			},
			readOnly: true,
		})
		const block = tool.render()

		const link = block.querySelector('a') as HTMLAnchorElement
		expect(link.getAttribute('href')).toBe(served)
		expect(link.getAttribute('download')).toBe('Book One.pdf')
		expect(block.textContent).toContain('2.5 MB')
		expect(block.querySelector('iframe, embed, object, img, video')).toBeNull()
		tool.destroy()
	})

	it('shows the uploader when empty, but not to a reader', () => {
		const editor = new Attachment({ data: {}, readOnly: false }).render()
		expect(editor.textContent).toContain('Upload File')

		const reader = new Attachment({ data: {}, readOnly: true }).render()
		expect(reader.textContent).toBe('')
	})

	it('saves the file and refuses an empty block', () => {
		const tool = new Attachment({
			data: { file_url: '/private/files/data.zip', file_size: 10 },
			readOnly: false,
		})
		tool.render()
		const saved = tool.save()
		expect(saved).toEqual({
			file_url: '/private/files/data.zip',
			file_name: 'data.zip',
			file_size: 10,
		})
		expect(tool.validate(saved)).toBe(true)
		expect(tool.validate({})).toBe(false)
		tool.destroy()
	})

	it('refuses an unsafe href', () => {
		const tool = new Attachment({
			data: { file_url: 'javascript:alert(1)', file_name: 'x' },
			readOnly: true,
		})
		const link = tool.render().querySelector('a') as HTMLAnchorElement
		expect(link.hasAttribute('href')).toBe(false)
		tool.destroy()
	})
})

describe('attachment names', () => {
	it('names a file from its URL when no name was saved', () => {
		expect(attachmentName(served)).toBe('Book One.pdf')
		expect(attachmentName('/private/files/a.pdf', 'Given.pdf')).toBe(
			'Given.pdf'
		)
	})
})
