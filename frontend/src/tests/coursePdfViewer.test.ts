// The course's "Use Built-in PDF Viewer" setting, read from the URL's course.
import { afterEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ call: vi.fn(), webkit: false }))
vi.mock('@/data', () => ({ useFrappe: () => ({ call: { get: api.call } }) }))
vi.mock('@/utils/pdfViewer', () => ({ usesWebkitPdfViewer: () => api.webkit }))

import {
	courseFromLocation,
	inlinePdfSetting,
	loadInlinePdfSetting,
	useInlinePdfViewer,
} from '@/utils/coursePdfViewer'

afterEach(() => {
	api.call.mockReset()
	api.webkit = false
})

describe('courseFromLocation', () => {
	it('reads the course of a lesson page and the lesson editor', () => {
		expect(courseFromLocation('/lms/courses/intro-to-x/learn/1-2')).toBe(
			'intro-to-x'
		)
		expect(courseFromLocation('/lms/courses/intro-to-x/learn/1-2/edit')).toBe(
			'intro-to-x'
		)
		expect(courseFromLocation('/lms/courses/caf%C3%A9/learn/1-1')).toBe('café')
	})

	it('reads the course of its own page, where lessons are edited', () => {
		expect(courseFromLocation('/lms/courses/intro-to-x')).toBe('intro-to-x')
	})

	it('is empty outside a course', () => {
		expect(courseFromLocation('/lms/quizzes')).toBe('')
	})
})

describe('course PDF viewer setting', () => {
	it('asks the server once for concurrent readers', async () => {
		api.call.mockResolvedValue({ message: true })
		const [a, b] = await Promise.all([
			loadInlinePdfSetting('course-a'),
			loadInlinePdfSetting('course-a'),
		])
		expect([a, b]).toEqual([true, true])
		expect(api.call).toHaveBeenCalledTimes(1)
		expect(api.call).toHaveBeenCalledWith(
			'lms.lms.pdf_viewer.get_course_pdf_viewer',
			{
				course: 'course-a',
			}
		)
		expect(inlinePdfSetting('course-a')).toBe(true)
	})

	it('falls back to the browser’s viewer when the server fails', async () => {
		api.call.mockRejectedValue(new Error('offline'))
		expect(await loadInlinePdfSetting('course-b')).toBe(false)
	})

	it('needs no request without a course', async () => {
		expect(await loadInlinePdfSetting('')).toBe(false)
		expect(api.call).not.toHaveBeenCalled()
	})

	it('uses LMS’s viewer on WebKit whatever the course says', async () => {
		api.webkit = true
		api.call.mockResolvedValue({ message: false })
		const inline = useInlinePdfViewer('course-c')
		expect(inline.value).toBe(true)
	})

	it('follows the course once its setting arrives', async () => {
		api.call.mockResolvedValue({ message: true })
		const inline = useInlinePdfViewer('course-d')
		expect(inline.value).toBe(false)
		await loadInlinePdfSetting('course-d')
		expect(inline.value).toBe(true)
	})
})
