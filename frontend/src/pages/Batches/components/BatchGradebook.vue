<template>
	<div class="p-5 space-y-5">
		<div v-if="setup.data" class="flex flex-wrap items-center gap-2">
			<h2 class="text-lg-semibold text-ink-gray-9 me-auto">
				{{ __('Gradebook') }}
			</h2>
			<Badge v-if="setup.data.frozen" theme="blue">{{ __('Frozen') }}</Badge>
			<Button
				v-if="setup.data.can_edit && !setup.data.frozen"
				:label="__('Groups & weights')"
				@click="showGroups = true"
			/>
			<Button
				v-if="setup.data.is_instructor && !setup.data.frozen"
				:label="__('External marks')"
				@click="showExternal = true"
			/>
			<Dropdown :options="downloadOptions" :disabled="!loaded">
				<Button :label="__('Download')" :disabled="!loaded">
					<template #prefix>
						<span class="lucide-download size-4" aria-hidden="true" />
					</template>
				</Button>
			</Dropdown>
		</div>

		<SectionEmptyState
			v-if="setup.data && !setup.data.assessments.length"
			icon="lucide-sheet"
			:message="
				__('Add assessments to this batch in its Settings to see them here.')
			"
		/>

		<template v-else-if="setup.data">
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
								<span
									v-if="
										column.kind === 'item' && marks[column.key] === 'loading'
									"
									class="lucide-loader-circle ms-1 inline-block size-3 animate-spin"
									:aria-label="__('Loading')"
								/>
								<Button
									v-if="column.kind === 'item' && marks[column.key] === 'error'"
									size="sm"
									variant="ghost"
									class="ms-1"
									:label="__('Could not load, retry')"
									@click="loadOne(column.key)"
								/>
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
								<span v-else-if="!loaded" class="text-ink-gray-4">…</span>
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
					<tfoot
						v-if="loaded && setup.data.students.length"
						class="border-t-2 text-ink-gray-7"
					>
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
				v-if="setup.data.is_instructor"
				:batch="batchName"
				:frozen="setup.data.frozen"
				:finals="completeFinals"
				:incomplete="incompleteCount"
				:loaded="loaded"
				:build-workbook="buildWorkbook"
				:initial="setup.data.grading"
				@grading="grading = $event"
				@frozen="setup.reload()"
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
			v-if="setup.data && showExternal"
			v-model="showExternal"
			:batch="batchName"
			:batch-title="setup.data.title"
			:students="setup.data.students"
			:marks="loadedMarks"
			@uploaded="setup.reload()"
		/>

		<GradeGroupsDialog
			v-if="setup.data && showGroups"
			v-model="showGroups"
			:batch="batchName"
			:setup="setup.data"
			:marks="loadedMarks"
			@saved="setup.reload()"
		/>
	</div>
</template>

<script setup lang="ts">
import {
	Badge,
	Button,
	call,
	createResource,
	Dialog,
	Dropdown,
	toast,
} from 'frappe-ui'
import { computed, onActivated, reactive, ref } from 'vue'
import SectionEmptyState from '@/components/SectionEmptyState.vue'
import ExternalMarksDialog from '@/pages/Batches/components/ExternalMarksDialog.vue'
import GradeGroupsDialog from '@/pages/Batches/components/GradeGroupsDialog.vue'
import GradeScalePanel from '@/pages/Batches/components/GradeScalePanel.vue'
import {
	cellOf,
	computeGradebook,
	formatMark,
	inPlay,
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
	archiveWorkbook,
	type ExtraSheet,
	downloadGradebook,
	type FinalMismatch,
	type ExportGrading,
	type ExportInput,
	type Format,
} from '@/utils/gradebookExport'

const props = defineProps<{
	batch: { data: Record<string, any> | null } | null
}>()
const batchName = computed(() => props.batch?.data?.name as string)

interface Setup {
	title: string
	groups: { name: string; weight: number; best_of: number }[]
	assessments: GradebookAssessment[]
	students: { student: string; full_name: string; roll: string }[]
	can_edit: boolean
	is_instructor: boolean
	frozen: boolean
}

const PARALLEL = 6
const showGroups = ref(false)
const showExternal = ref(false)
const grading = ref<(ExportGrading & { finalized: boolean }) | null>(null)
const marks = reactive<
	Record<string, Record<string, Mark> | 'loading' | 'error'>
>({})

const setup = createResource({
	url: 'lms.lms.gradebook.get_gradebook_setup',
	makeParams: () => ({ batch: batchName.value }),
	auto: true,
	onSuccess: (data: Setup) => loadMarks(data),
})
// Kept alive between tabs: coming back fetches every mark again (§5.5); the first activation is the mount.
let mounted = false
onActivated(() => (mounted ? setup.reload() : (mounted = true)))

async function loadOne(row: string) {
	marks[row] = 'loading'
	try {
		const rows = await call('lms.lms.gradebook.get_assessment_marks', {
			batch: batchName.value,
			row,
		})
		marks[row] = Object.fromEntries(
			rows.map((m: Mark & { student: string }) => [m.student, m])
		)
	} catch {
		marks[row] = 'error'
	}
}

async function loadMarks(data: Setup) {
	const queue = data.assessments.map((a) => a.row)
	for (const row of queue) marks[row] = 'loading'
	const worker = async () => {
		for (let row = queue.shift(); row; row = queue.shift()) await loadOne(row)
	}
	await Promise.all(Array.from({ length: PARALLEL }, worker))
}

const data = computed(() => setup.data as Setup | null)
const loaded = computed(
	() =>
		!!data.value &&
		data.value.assessments.every((a) => typeof marks[a.row] === 'object')
)
const loadedMarks = computed(() =>
	Object.fromEntries(
		Object.entries(marks).filter(([, m]) => typeof m === 'object') as [
			string,
			Record<string, Mark>
		][]
	)
)
const check = computed(() => weightsCheck(data.value?.groups || []))
const rules = computed(() =>
	rulesText(data.value?.groups || [], data.value?.assessments || [])
)
const playing = computed(() =>
	Object.fromEntries(
		(data.value?.assessments || []).map((a) => [
			a.row,
			inPlay(Object.values(loadedMarks.value[a.row] || {}), a),
		])
	)
)
const results = computed<Record<string, StudentResult> | null>(() => {
	if (!loaded.value || !data.value) return null
	return computeGradebook(
		{
			groups: data.value.groups,
			assessments: data.value.assessments,
			marks: loadedMarks.value,
		},
		data.value.students.map((s) => s.student)
	)
})
const weighted = computed(() =>
	check.value.weighted && check.value.ok
		? weightedGroups(data.value?.groups || [], data.value?.assessments || [])
		: []
)
const finalized = computed(() =>
	grading.value?.finalized ? grading.value : null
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
	loadedMarks.value[row]?.[student]
const assessmentOf = (row: string) =>
	data.value?.assessments.find((a) => a.row === row) as GradebookAssessment
const cell = (student: string, row: string) =>
	typeof marks[row] === 'object'
		? cellOf(markOf(student, row), playing.value[row])
		: 'blank'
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
		: -1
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

// Statistics under the table (§9): an item's graded marks; a group's or the final's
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

// Export (§7): built in the browser from what is on screen.
function exportInput(): ExportInput {
	return {
		title: data.value?.title || batchName.value,
		groups: data.value?.groups || [],
		assessments: data.value?.assessments || [],
		students: data.value?.students || [],
		marks: loadedMarks.value,
		results: results.value,
		grading: finalized.value,
	}
}
// A final that differs between the file and the page doesn't stop the download:
// the file notes it on the cell, and the instructor sees the list here.
const mismatches = ref<FinalMismatch[]>([])
const showMismatches = ref(false)
function report(found: FinalMismatch[]) {
	mismatches.value = found
	showMismatches.value = found.length > 0
}
async function download(format: Format) {
	try {
		report(await downloadGradebook(exportInput(), format))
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
async function buildWorkbook(): Promise<ArrayBuffer> {
	const record: ExtraSheet[] = await call(
		'lms.lms.batch_record.get_archive_sheets',
		{ batch: batchName.value }
	)
	const { file, mismatches: found } = await archiveWorkbook(
		exportInput(),
		record
	)
	report(found)
	return file
}
</script>
