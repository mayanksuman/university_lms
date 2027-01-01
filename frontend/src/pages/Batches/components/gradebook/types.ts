import type { Mark, GradebookAssessment, GradeGroup } from '@/utils/gradebook'
import type { ExportGrading, ExportStudent } from '@/utils/gradebookExport'
import type { ExternalExam } from '@/utils/externalMarks'

/** lms.lms.gradebook.get_grading */
export interface Grading extends ExportGrading {
	saved: boolean
	finalized: boolean
	frozen: boolean
	external: (ExternalExam & { name: string })[]
}

/** lms.lms.gradebook.get_gradebook */
export interface Gradebook {
	title: string
	students: ExportStudent[]
	grading: Grading
	groups: GradeGroup[]
	assessments: GradebookAssessment[]
	/** assessment row -> student -> mark; a student who did not submit has none */
	marks: Record<string, Record<string, Mark>>
}
