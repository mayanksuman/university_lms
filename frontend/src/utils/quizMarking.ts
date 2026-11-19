// Saving an evaluator's marks on a quiz submission (spec-quiz-evaluation.md).
// Upstream blocks direct writes to LMS Quiz Submission, so the Open Ended marks
// go through lms.lms.quiz_evaluation.mark_quiz_submission, then the page reloads
// the document (score, percentage, "Marked by").
import { call } from 'frappe-ui'

interface QuizResultRow {
	name: string
	question_type?: string
	marks?: number | string | null
}

interface QuizSubmissionResource {
	doc: { name: string; result?: QuizResultRow[] } | null
	reload: () => Promise<unknown> | unknown
}

export async function saveQuizMarks(resource: QuizSubmissionResource) {
	const doc = resource.doc
	if (!doc) return
	const marks = Object.fromEntries(
		(doc.result || [])
			.filter((row) => row.question_type === 'Open Ended')
			.map((row) => [row.name, Number(row.marks) || 0])
	)
	await call('lms.lms.quiz_evaluation.mark_quiz_submission', {
		submission: doc.name,
		marks,
	})
	await resource.reload()
}
