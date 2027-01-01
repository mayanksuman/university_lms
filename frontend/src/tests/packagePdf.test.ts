import { expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import { PdfUpload } from '@/utils/pdfUpload'

// It fetches the translations when installed.
vi.mock('@/translation', () => ({
	default: (app: { config: { globalProperties: Record<string, unknown> } }) => {
		app.config.globalProperties.__ = (text: string) => text
	},
}))
vi.mock('@/components/PdfViewer.vue', () => ({
	default: { props: ['file'], template: '<i class="viewer">{{ file }}</i>' },
}))

it("offers the PDFs of the course's components beside the uploader", async () => {
	window.history.replaceState({}, '', '/lms/courses/gis')
	installFrappe((request: any) =>
		message(
			methodOf(request).endsWith('get_course_components')
				? [
						{
							name: 'abc',
							title: 'Theory',
							can_open: true,
							main_file: 'main.pdf',
						},
						{ name: 'def', title: 'Empty', can_open: false },
				  ]
				: {
						files: [
							{ path: 'main.pdf' },
							{ path: 'code/a b.pdf' },
							{ path: 'x.py' },
						],
				  }
		)
	)
	const block = new PdfUpload({ data: {}, api: {}, readOnly: false } as any)
	const host = block.render()
	await flushPromises()
	const select = host.querySelector('select')!
	expect([...select.options].map((option) => option.text)).toEqual([
		'Choose…',
		'main.pdf (main)',
		'code/a b.pdf',
	])
	select.value = '/course-package/abc/code/a%20b.pdf'
	select.dispatchEvent(new Event('change'))
	expect(host.querySelector('.viewer')!.textContent).toBe(select.value)
	expect(block.save()).toMatchObject({
		file_url: select.value,
		file_type: 'PDF',
	})
})
