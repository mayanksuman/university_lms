// The batch's own settings for each of its assessments (lms/lms/batch_assessment.py):
// the Evaluator, Opens and Closes columns and the edit button that the batch
// settings' Assessments list adds. One resource per batch, shared by every cell, so
// a save reloads them all. The server refuses anyone but the batch's instructors;
// then the columns stay out.
import { createResource } from 'frappe-ui'
import { watch } from 'vue'

export interface BatchAssessmentSetting {
	assessment_type: string
	assessment_name: string
	needs_evaluator: boolean
	has_own_window: boolean
	/** Who is responsible for marking it here: a label, shared as they see fit. */
	evaluators: string[]
	evaluator_names: string[]
	/** Their full names, joined: "Tara Assist, Ravi Kumar". */
	evaluator_name: string | null
	schedule_start: string | null
	schedule_end: string | null
	own_start: string | null
	own_end: string | null
	/** The batch's staff: they change the times. */
	can_edit: boolean
	/** An instructor of the batch: only they change the evaluator. */
	can_choose_evaluator: boolean
	// Group work (lms/lms/group_work.py): the learners still without a group.
	group_work?: boolean
	ungrouped?: string[]
}

export const SETTING_COLUMNS = [
	'setting_title',
	'setting_evaluator',
	'setting_opens',
	'setting_closes',
	'setting_edit',
] as const

const resources = new Map<string, ReturnType<typeof createResource>>()

export function batchAssessmentSettings(batch: string) {
	if (!resources.has(batch))
		resources.set(
			batch,
			createResource({
				url: 'lms.lms.batch_assessment.get_batch_assessment_settings',
				method: 'POST',
				params: { batch },
				auto: true,
			}),
		)
	return resources.get(batch)!
}

export function settingFor(
	batch: string,
	row: { assessment_type: string; assessment_name: string },
): BatchAssessmentSetting | undefined {
	const data = batchAssessmentSettings(batch).data as
		BatchAssessmentSetting[] | null
	return data?.find(
		(s) =>
			s.assessment_type === row.assessment_type &&
			s.assessment_name === row.assessment_name,
	)
}

export function useBatchAssessmentSettings(
	batch: () => string | null | undefined,
	rows: () => unknown[] | null | undefined,
) {
	// An assessment added or removed: its settings row comes or goes with it.
	watch(
		() => rows()?.length,
		(now, before) => {
			const name = batch()
			if (name && before !== undefined) batchAssessmentSettings(name).reload()
		},
	)
	/** The list's columns in batch settings: the title with its type, then the
	 * settings, to fit the narrow column. `base` until the settings load (or when
	 * the server refuses them). */
	const withSettings = (base: unknown[]) => {
		const name = batch()
		if (!name) return base
		const data = batchAssessmentSettings(name).data as
			BatchAssessmentSetting[] | null
		if (!data) return base
		const columns = [
			{ label: __('Assessment'), key: 'setting_title' },
			{ label: __('Evaluator'), key: 'setting_evaluator', width: '6.5rem' },
			{ label: __('Opens'), key: 'setting_opens', width: '4.5rem' },
			{ label: __('Closes'), key: 'setting_closes', width: '4.5rem' },
		]
		// Every staff member may edit the times (the server refuses anyone else).
		return data.some((row) => row.can_edit)
			? [
					...columns,
					{ label: '', key: 'setting_edit', width: '2rem', kind: 'actions' },
				]
			: columns
	}
	return { withSettings }
}

export const isSettingColumn = (key: string) =>
	(SETTING_COLUMNS as readonly string[]).includes(key)
