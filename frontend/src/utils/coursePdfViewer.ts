// The course's "Use Built-in PDF Viewer" setting, for the lesson page and the
// lesson editor.
//
// Kept in its own module (with its own endpoint, lms/lms/pdf_viewer.py) rather
// than threaded through get_lesson / Lesson.vue / LessonForm.vue, so this fork
// does not edit those busy upstream files. The course comes from the URL: every
// page that shows lesson content lives under /courses/:courseName/learn/.
import { computed, reactive } from 'vue'
import type { ComputedRef } from 'vue'
import { call } from 'frappe-ui'
import { usesWebkitPdfViewer } from '@/utils/pdfViewer'

// Re-read at most this often, so an instructor who just changed the setting
// sees it on the next lesson they open without a reload.
const MAX_AGE_MS = 30_000

const settings = reactive<Record<string, boolean>>({})
const fetchedAt = new Map<string, number>()
const pending = new Map<string, Promise<boolean>>()

export function courseFromLocation(path: string = window.location.pathname): string {
	const match = path.match(/\/courses\/([^/]+)\/learn(?:\/|$)/)
	if (!match) return ''
	try {
		return decodeURIComponent(match[1])
	} catch {
		return ''
	}
}

// The cached setting: undefined until it has been read once.
export function inlinePdfSetting(course: string): boolean | undefined {
	return course ? settings[course] : false
}

export function loadInlinePdfSetting(course: string): Promise<boolean> {
	if (!course) return Promise.resolve(false)
	const fresh = Date.now() - (fetchedAt.get(course) || 0) < MAX_AGE_MS
	if (course in settings && fresh) return Promise.resolve(settings[course])
	let request = pending.get(course)
	if (!request) {
		request = Promise.resolve(
			call('lms.lms.pdf_viewer.get_course_pdf_viewer', { course })
		)
			.then((data: unknown) =>
				Boolean((data as { use_inline_pdf_viewer?: number } | null)?.use_inline_pdf_viewer)
			)
			.catch(() => settings[course] ?? false)
			.then((value: boolean) => {
				settings[course] = value
				fetchedAt.set(course, Date.now())
				pending.delete(course)
				return value
			})
		pending.set(course, request)
	}
	return request
}

// For components: true when lesson PDFs should use LMS's viewer, either
// because the browser needs it (WebKit) or the course opted in.
export function useInlinePdfViewer(
	course: string = courseFromLocation()
): ComputedRef<boolean> {
	void loadInlinePdfSetting(course)
	return computed(() => usesWebkitPdfViewer() || Boolean(inlinePdfSetting(course)))
}
