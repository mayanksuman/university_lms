<template>
	<div class="p-5 space-y-5">
		<div v-if="data" class="flex flex-wrap items-center gap-2">
			<h2 class="text-lg-semibold text-ink-gray-9 me-auto">
				{{ __('Gradebook') }}
			</h2>
			<Badge v-if="data.grading.frozen" theme="blue">{{ __('Frozen') }}</Badge>
			<Button
				v-else
				:label="__('Groups & weights')"
				@click="showGroups = true"
			/>
			<Button
				v-if="data.grading.external.length && !data.grading.frozen"
				:label="__('External marks')"
				@click="showExternal = true"
			/>
			<Dropdown :options="downloadOptions">
				<Button :label="__('Download')">
					<template #prefix>
						<span class="lucide-download size-4" aria-hidden="true" />
					</template>
				</Button>
			</Dropdown>
		</div>

		<SectionEmptyState
			v-if="data && !data.assessments.length"
			icon="lucide-sheet"
			:message="
				__('Add assessments to this batch in its Settings to see them here.')
			"
		/>

		<template v-else-if="data">
			<ul
				class="rounded-6 border p-3 space-y-1 text-p-sm text-ink-gray-7"
				:aria-label="__('Grading rules')"
			>
				<li
					v-for="(line, i) in rules"
					:key="i"
					:class="{
						'text-ink-green-8':
							i === rules.length - 1 && check.ok && check.weighted,
						'text-ink-red-5': i === rules.length - 1 && !check.ok,
					}"
				>
					{{ line }}
				</li>
			</ul>
			<p v-if="check.weighted && !check.ok" class="text-p-sm text-ink-red-5">
				{{
					__(
						'Weights total {0}%, not 100%. Final marks are not shown until the weights are fixed.'
					).format(check.total)
				}}
			</p>

			<div class="overflow-x-auto rounded-6 border">
				<table class="min-w-full text-sm">
					<thead class="bg-surface-gray-2 text-ink-gray-7">
						<tr v-if="headerGroups.length">
							<th class="sticky start-0 bg-surface-gray-2" />
							<th
								v-for="group in headerGroups"
								:key="group.key"
								:colspan="group.span"
								class="border-s px-3 py-1.5 text-start font-medium"
							>
								{{ group.label }}
							</th>
						</tr>
						<tr>
							<th class="sticky start-0 bg-surface-gray-2 px-3 py-2 text-start">
								<button class="font-medium" @click="sortBy('name')">
									{{ __('Student') }}
								</button>
							</th>
							<th
								v-for="column in columns"
								:key="column.key"
								class="border-s px-3 py-2 text-start whitespace-nowrap"
							>
								<button class="font-medium" @click="sortBy(column.key)">
									{{ column.label }}
								</button>
							</th>
						</tr>
					</thead>
					<tbody>
						<tr
							v-for="student in sortedStudents"
							:key="student.student"
							class="border-t"
						>
							<th
								scope="row"
								class="sticky start-0 bg-surface-base px-3 py-2 text-start font-normal"
							>
								<div class="text-ink-gray-9">{{ student.full_name }}</div>
								<div class="text-xs text-ink-gray-6">{{ student.roll }}</div>
							</th>
							<td
								v-for="column in columns"
								:key="column.key"
								class="border-s px-3 py-2 tabular-nums whitespace-nowrap"
							>
								<template v-if="column.kind === 'item'">
									<span
										v-if="cell(student.student, column.key) === 'ng'"
										class="italic text-ink-amber-5"
										:title="__('Not graded')"
									>
										NG
									</span>
									<span
										v-else-if="
											cell(student.student, column.key) === 'not_submitted'
										"
										class="text-ink-gray-6"
									>
										{{ __('Not submitted') }}
									</span>
									<span
										v-else-if="cell(student.student, column.key) === 'graded'"
										:class="{
											'text-ink-gray-6 line-through': dropped(
												student.student,
												column.key
											),
										}"
										:title="
											dropped(student.student, column.key)
												? __('Not counted: best-of dropped it')
												: ''
										"
									>
										{{ display(student.student, column.key) }}
									</span>
								</template>
								<span
									v-else-if="results?.[student.student]?.error"
									class="text-ink-red-5"
								>
									{{ __('Error') }}
								</span>
								<template v-else-if="column.kind === 'group'">
									{{ fraction(results?.[student.student]?.groups[column.key]) }}
								</template>
								<template v-else-if="column.kind === 'final'">
									<span class="font-medium text-ink-gray-9">
										{{ fraction(results?.[student.student]) }}
									</span>
									<Badge
										v-if="results?.[student.student]?.incomplete"
										class="ms-2"
										theme="amber"
										size="sm"
									>
										{{ __('Incomplete') }}
									</Badge>
								</template>
								<template v-else-if="column.kind === 'grade'">
									{{ gradeCell(student.student)?.grade ?? '—' }}
								</template>
								<template v-else-if="column.kind === 'point'">
									{{ gradeCell(student.student)?.grade_point ?? '—' }}
								</template>
							</td>
						</tr>
					</tbody>
					<tfoot v-if="data.students.length" class="border-t-2 text-ink-gray-7">
						<tr v-for="stat in STAT_ROWS" :key="stat.key" class="border-t">
							<th
								scope="row"
								class="sticky start-0 bg-surface-gray-1 px-3 py-1 text-start font-medium"
							>
								{{ stat.label }}
							</th>
							<td
								v-for="column in columns"
								:key="column.key"
								class="border-s bg-surface-gray-1 px-3 py-1 tabular-nums"
								:title="
									statColumns[column.key] === null
										? __(
												'Students have different maximums so far: statistics would mix unlike numbers'
										  )
										: ''
								"
							>
								{{ statValue(column.key, stat.key) }}
							</td>
						</tr>
					</tfoot>
				</table>
			</div>

			<GradeScalePanel
				:batch="batchName"
				:grading="data.grading"
				:finals="completeFinals"
				:incomplete="incompleteCount"
				:build-workbook="buildWorkbook"
				@saved="gradebook.mutate()"
			/>
		</template>

		<Dialog
			v-model:open="showMismatches"
			:title="__('Final marks differ in the spreadsheet')"
			size="2xl"
		>
			<p class="mb-3 text-p-sm text-ink-gray-7">
				{{
					__(
						'The file was downloaded, but for these students its final mark, worked out from the file itself, differs from this page. Each one has a comment on its Final obtained cell.'
					)
				}}
			</p>
			<table class="w-full text-sm">
				<thead class="text-ink-gray-7">
					<tr>
						<th class="py-1 text-start">{{ __('Student') }}</th>
						<th class="py-1 text-start">{{ __('Roll') }}</th>
						<th class="py-1 text-start">{{ __('On this page') }}</th>
						<th class="py-1 text-start">{{ __('In the file') }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="m in mismatches" :key="m.student" class="border-t">
						<td class="py-1">{{ m.full_name }}</td>
						<td class="py-1">{{ m.roll }}</td>
						<td class="py-1 tabular-nums">
							{{ m.page.obtained }} / {{ m.page.maximum }}
						</td>
						<td class="py-1 tabular-nums">
							{{ m.file ? `${m.file.obtained} / ${m.file.maximum}` : '—' }}
						</td>
					</tr>
				</tbody>
			</table>
		</Dialog>

		<ExternalMarksDialog
			v-if="data && showExternal"
			v-model="showExternal"
			:batch="batchName"
			:data="data"
			@saved="gradebook.mutate()"
		/>

		<GradeGroupsDialog
			v-if="data && showGroups"
			v-model="showGroups"
			:batch="batchName"
			:data="data"
			@saved="gradebook.mutate()"
		/>
	</div>
</template>

<script setup lang="ts">
// Fork: the batch's marks, its weighted groups and its grades, for its editors
// (lms/lms/gradebook.py). The finals are worked out here (utils/gradebook.ts).
import { Badge, Button, Dialog, Dropdown, toast } from 'frappe-ui'
import { computed, ref } from 'vue'
import SectionEmptyState from '@/components/SectionEmptyState.vue'
import { useFrappe, useFrappeGetCall } from '@/data'
import ExternalMarksDialog from '@/pages/Batches/components/gradebook/ExternalMarksDialog.vue'
import GradeGroupsDialog from '@/pages/Batches/components/gradebook/GradeGroupsDialog.vue'
import GradeScalePanel from '@/pages/Batches/components/gradebook/GradeScalePanel.vue'
import type { Gradebook } from '@/pages/Batches/components/gradebook/types'
import {
	cellOf,
	computeGradebook,
	formatMark,
	orderedAssessments,
	round2,
	rulesText,
	weightsCheck,
	weightedGroups,
	type GradebookAssessment,
	type Mark,
	type StudentResult,
} from '@/utils/gradebook'
import { describe as describeStats, type Stats } from '@/utils/gradebookStats'
import { gradeOf, type Grade } from '@/utils/gradeScales'
import {
	checkedFile,
	downloadGradebook,
	type FinalMismatch,
	type Format,
	type RecordSheet,
} from '@/utils/gradebookExport'

const props = defineProps<{ batch: { data: { name: string } | null } }>()
const batchName = computed(() => props.batch.data!.name)

const showGroups = ref(false)
const showExternal = ref(false)

const gradebook = useFrappeGetCall<{ message: Gradebook }>(
	'lms.lms.gradebook.get_gradebook',
	() => ({ batch: batchName.value })
)
const data = computed(() => gradebook.data.value?.message)
const check = computed(() => weightsCheck(data.value?.groups || []))
const rules = computed(() =>
	rulesText(data.value?.groups || [], data.value?.assessments || [])
)
const results = computed<Record<string, StudentResult> | null>(() =>
	data.value
		? computeGradebook(
				data.value,
				data.value.students.map((s) => s.student)
		  )
		: null
)
const weighted = computed(() =>
	check.value.weighted && check.value.ok
		? weightedGroups(data.value?.groups || [], data.value?.assessments || [])
		: []
)
const finalized = computed(() =>
	data.value?.grading.finalized ? data.value.grading : null
)

interface Column {
	key: string
	label: string
	kind: 'item' | 'group' | 'final' | 'grade' | 'point'
}
const items = computed(() =>
	orderedAssessments(data.value?.groups || [], data.value?.assessments || [])
)
const columns = computed<Column[]>(() => {
	const out: Column[] = []
	const groupNames = (data.value?.groups || []).map((g) => g.name)
	for (const name of [...groupNames, null]) {
		for (const a of items.value.filter((i) =>
			name ? i.group === name : !groupNames.includes(i.group || '')
		)) {
			out.push({ key: a.row, label: a.title, kind: 'item' })
		}
		const w = weighted.value.find((x) => x.group.name === name)
		if (w)
			out.push({
				key: w.group.name,
				label: `${w.group.name} (${round2(w.group.weight)})`,
				kind: 'group',
			})
	}
	if (weighted.value.length) {
		out.push({ key: '__final', label: __('Final'), kind: 'final' })
		if (finalized.value) {
			out.push({ key: '__grade', label: __('Grade'), kind: 'grade' })
			out.push({ key: '__point', label: __('Grade point'), kind: 'point' })
		}
	}
	return out
})
const headerGroups = computed(() => {
	const groups = data.value?.groups || []
	if (!groups.length) return []
	const out: { key: string; label: string; span: number }[] = []
	for (const column of columns.value) {
		const a = items.value.find((i) => i.row === column.key)
		const label =
			column.kind === 'item'
				? groups.some((g) => g.name === a?.group)
					? (a?.group as string)
					: __('Not in a group')
				: column.kind === 'group'
				? column.key
				: ''
		const last = out[out.length - 1]
		if (last && last.label === label) last.span += 1
		else out.push({ key: `${label}-${out.length}`, label, span: 1 })
	}
	return out
})

const markOf = (student: string, row: string) =>
	data.value?.marks[row]?.[student]
const assessmentOf = (row: string) =>
	data.value?.assessments.find((a) => a.row === row) as GradebookAssessment
const cell = (student: string, row: string) =>
	cellOf(markOf(student, row), assessmentOf(row))
function display(student: string, row: string): string {
	const mark = markOf(student, row) as Mark
	if (assessmentOf(row).pass_fail || !mark.maximum)
		return mark.passed ? __('Pass') : __('Fail')
	return `${formatMark(mark.obtained)} / ${formatMark(mark.maximum)}`
}
function dropped(student: string, row: string): boolean {
	const group = assessmentOf(row).group
	const result = results.value?.[student]?.groups[group || '']
	return !!result && !result.counted.has(row)
}
const fraction = (r?: { obtained: number; maximum: number }) =>
	r ? `${formatMark(r.obtained)} / ${formatMark(r.maximum)}` : ''
function gradeCell(student: string): Grade | null {
	const r = results.value?.[student]
	if (!finalized.value || !r || r.error || r.incomplete) return null
	return gradeOf(r.obtained, finalized.value.grades)
}

const completeFinals = computed(() =>
	Object.values(results.value || {})
		.filter((r) => !r.error && !r.incomplete)
		.map((r) => r.obtained)
)
const incompleteCount = computed(() =>
	results.value
		? Object.values(results.value).filter((r) => r.error || r.incomplete).length
		: 0
)

// Sorting: by name, an item's percentage, a group's or the final's obtained marks.
const sort = ref<{ key: string; dir: 1 | -1 }>({ key: 'name', dir: 1 })
function sortBy(key: string) {
	sort.value = {
		key,
		dir: sort.value.key === key ? (-sort.value.dir as 1 | -1) : 1,
	}
}
function sortValue(student: string, key: string): number | string {
	if (key === 'name')
		return (
			data.value?.students.find((s) => s.student === student)?.full_name || ''
		)
	const r = results.value?.[student]
	if (key === '__final' || key === '__grade' || key === '__point')
		return r?.obtained ?? -1
	if (r?.groups[key]) return r.groups[key].obtained
	const mark = markOf(student, key)
	return mark?.state === 'graded'
		? assessmentOf(key).pass_fail
			? mark.passed
				? 1
				: 0
			: mark.obtained ?? 0
		: -1
}
const sortedStudents = computed(() =>
	[...(data.value?.students || [])].sort((a, b) => {
		const x = sortValue(a.student, sort.value.key)
		const y = sortValue(b.student, sort.value.key)
		return (x < y ? -1 : x > y ? 1 : 0) * sort.value.dir
	})
)

// Statistics under the table : an item's graded marks; a group's or the final's
// obtained marks, only when every student has the same maximum so far.
const STAT_ROWS: { key: keyof Stats; label: string }[] = [
	{ key: 'n', label: 'n' },
	{ key: 'mean', label: __('Mean') },
	{ key: 'median', label: __('Median') },
	{ key: 'sd', label: __('Standard deviation') },
	{ key: 'se', label: __('Standard error') },
	{ key: 'skew', label: __('Skewness') },
	{ key: 'kurt', label: __('Kurtosis') },
]
const statColumns = computed<Record<string, Stats | null>>(() => {
	const out: Record<string, Stats | null> = {}
	const students = data.value?.students || []
	for (const column of columns.value) {
		if (column.kind === 'item') {
			// Graded marks, and 0 for work missed after the class reached the item (as
			// the final counts it and the spreadsheet holds it); NG is left out.
			const values = students
				.map((s) =>
					cell(s.student, column.key) === 'not_submitted'
						? 0
						: markOf(s.student, column.key)
				)
				.filter((m): m is Mark | 0 => m === 0 || m?.state === 'graded')
				.map((m) =>
					m === 0
						? 0
						: assessmentOf(column.key).pass_fail || !m.maximum
						? m.passed
							? 100
							: 0
						: m.obtained ?? 0
				)
			out[column.key] = describeStats(values)
		} else if (column.kind === 'group' || column.kind === 'final') {
			const rs = students
				.map((s) => results.value?.[s.student])
				.filter((r) => r && !r.error) as StudentResult[]
			const parts = rs.map((r) =>
				column.kind === 'final' ? r : r.groups[column.key]
			)
			const same = parts.every(
				(p) => Math.abs(p.maximum - (parts[0]?.maximum ?? 0)) < 1e-6
			)
			out[column.key] = same
				? describeStats(parts.map((p) => p.obtained))
				: null
		}
	}
	return out
})
function statValue(key: string, stat: keyof Stats): string {
	const s = statColumns.value[key]
	if (s === undefined) return ''
	const v = s?.[stat]
	return v == null ? '—' : String(round2(v))
}

// A final that differs between the file and the page doesn't stop the download:
// the file notes it on the cell, and the instructor sees the list here.
const mismatches = ref<FinalMismatch[]>([])
const showMismatches = ref(false)
const exportInput = () => ({
	...data.value!,
	results: results.value,
	grading: finalized.value,
})
const { call } = useFrappe()
async function buildWorkbook() {
	const record = await call.get<{ message: RecordSheet[] }>(
		'lms.lms.batch_record.get_record_sheets',
		{ batch: batchName.value }
	)
	return (await checkedFile(exportInput(), 'xlsx', record.message)).file
}
async function download(format: Format) {
	try {
		mismatches.value = await downloadGradebook(exportInput(), format)
		showMismatches.value = mismatches.value.length > 0
	} catch (e) {
		console.error(e)
		toast.error(__('The download failed'))
	}
}
const downloadOptions = computed(() =>
	(['ods', 'xlsx', 'csv'] as Format[]).map((format) => ({
		label: format === 'ods' ? 'ODS' : format.toUpperCase(),
		onClick: () => download(format),
	}))
)
</script>
