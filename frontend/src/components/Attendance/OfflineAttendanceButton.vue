<template>
	<Button size="sm" :label="__('Attendance')" @click.stop="openDialog">
		<template #prefix>
			<span class="lucide-user-check size-4" aria-hidden="true" />
		</template>
	</Button>
	<Dialog
		:open="open && !projecting"
		@update:open="(value) => (open = value)"
		:title="__('Attendance: {0}').format(title)"
		size="2xl"
	>
		<div class="space-y-3 text-base" @click.stop>
			<p v-if="loading" class="text-p-sm text-ink-gray-6">
				{{ __('Loading…') }}
			</p>
			<template v-else>
				<!-- Before: how QR attendance works, and whether the phones are ready. -->
				<section
					v-if="stage === 'before'"
					class="space-y-3 rounded-6 bg-surface-gray-1 p-4"
					data-testid="stage-before"
				>
					<div class="space-y-1">
						<h3 class="font-medium text-ink-gray-9">
							{{ __('Take attendance by QR') }}
						</h3>
						<p class="text-p-sm text-ink-gray-7">
							{{
								__(
									'Students scan the code on the projector with their phone. {0} of {1} students have an approved phone.'
								).format(state.phones.approved, state.students.length)
							}}
						</p>
					</div>
					<div class="flex flex-wrap items-center gap-3">
						<Checkbox
							v-model="minutePaper"
							:label="__('Ask for a minute paper')"
						/>
						<Button
							variant="solid"
							:disabled="!state.today"
							:loading="busy"
							@click="start"
						>
							{{ __('Start attendance') }}
						</Button>
					</div>
					<p v-if="!state.today" class="text-p-sm text-ink-gray-6">
						{{
							__(
								"Attendance by QR can be started only on the class's date. You can still mark students by hand below."
							)
						}}
					</p>
				</section>

				<!-- Live: the countdown and how many have marked, then the room check. -->
				<template v-else-if="stage === 'live'">
					<section
						class="space-y-2 rounded-6 bg-surface-gray-1 p-4"
						data-testid="stage-live"
					>
						<div class="flex flex-wrap items-center gap-3">
							<div class="min-w-0 flex-1">
								<div class="text-lg font-semibold text-ink-gray-9">
									{{ __('Attendance open · closes in {0}').format(countdown) }}
								</div>
								<div class="text-p-sm text-ink-gray-7">
									{{
										__('{0} of {1} marked').format(
											presentCount,
											state.students.length
										)
									}}
									<template v-if="!state.minute_paper">
										· {{ __('no minute paper') }}
									</template>
								</div>
							</div>
							<Button variant="solid" @click="project">
								{{ __('Show code') }}
							</Button>
							<Button :loading="busy" @click="close">
								{{ __('Close attendance') }}
							</Button>
						</div>
						<div
							class="h-2 overflow-hidden rounded-full bg-surface-gray-3"
							role="progressbar"
							:aria-valuenow="presentCount"
							aria-valuemin="0"
							:aria-valuemax="state.students.length"
							:aria-label="__('Students marked')"
						>
							<div
								class="h-full rounded-full bg-surface-gray-7 transition-all"
								:style="{ width: `${markedPercent}%` }"
							/>
						</div>
					</section>

					<section
						class="space-y-2 rounded-6 border border-outline-gray-2 p-3"
						data-testid="spot-check"
					>
						<div class="flex flex-wrap items-end gap-2">
							<div class="min-w-0 flex-1">
								<h3 class="font-medium text-ink-gray-9">
									{{ __('Check the room') }}
								</h3>
								<p class="text-p-sm text-ink-gray-6">
									{{
										__(
											'Pick a few marked students at random and call their names.'
										)
									}}
								</p>
							</div>
							<FormControl
								v-model="spotCount"
								type="number"
								class="w-20"
								:aria-label="__('How many students')"
							/>
							<Button @click="spotCheck">{{ __('Pick students') }}</Button>
						</div>
						<ul v-if="spotted.length" class="space-y-1">
							<li
								v-for="student in spotted"
								:key="student.enrollment"
								class="flex items-center justify-between gap-2"
							>
								<span class="text-lg text-ink-gray-9">{{
									student.member_name
								}}</span>
								<Button
									size="sm"
									:disabled="saving.has(student.enrollment)"
									@click="missing(student.enrollment)"
								>
									{{ __('Not here') }}
								</Button>
							</li>
						</ul>
					</section>
				</template>

				<!-- Ending: papers from scans already made can still arrive. -->
				<section
					v-else-if="stage === 'ending'"
					class="space-y-1 rounded-6 bg-surface-gray-1 p-4"
					data-testid="stage-ending"
				>
					<div class="text-lg font-semibold text-ink-gray-9">
						{{ __('Collecting minute papers · {0}').format(unlockCountdown) }}
					</div>
					<div
						class="h-2 overflow-hidden rounded-full bg-surface-gray-3"
						role="progressbar"
						:aria-valuenow="Math.round(papersLeftPercent)"
						aria-valuemin="0"
						aria-valuemax="100"
						:aria-label="__('Time left for minute papers')"
						data-testid="papers-time-left"
					>
						<div
							class="h-full rounded-full bg-surface-gray-7 transition-all duration-1000 ease-linear"
							:style="{ width: `${papersLeftPercent}%` }"
						/>
					</div>
					<p class="text-p-sm text-ink-gray-7">
						{{
							__(
								'{0} of {1} marked. Students who scanned before attendance closed can still submit; ticks unlock after that.'
							).format(presentCount, state.students.length)
						}}
					</p>
					<div
						v-if="state.today"
						class="flex flex-wrap items-center gap-3 pt-2"
					>
						<Checkbox
							v-model="minutePaper"
							:label="__('Ask for a minute paper')"
						/>
						<!-- Closed too soon (an Esc, say): open it again with a new code. -->
						<Button variant="solid" :loading="busy" @click="start">
							{{ __('Start again') }}
						</Button>
					</div>
				</section>

				<!-- After: the attendance first, the report one click away. -->
				<div
					v-else
					class="flex flex-wrap items-center gap-2"
					data-testid="stage-after"
				>
					<TabButtons v-model="view" :options="views" />
					<span class="flex-1" />
					<Button v-if="state.today" :loading="busy" @click="start">
						{{ __('Start again') }}
					</Button>
				</div>

				<button
					v-if="state.phones.pending && stage !== 'live'"
					type="button"
					class="text-p-sm font-medium text-ink-gray-8 underline underline-offset-2"
					data-testid="pending-phones"
					@click="goToPhones"
				>
					{{
						__('{0} students have a phone waiting for approval').format(
							state.phones.pending
						)
					}}
				</button>

				<AttendanceReport
					v-if="stage === 'after' && view === 'report'"
					:live-class="liveClass"
				/>
				<template v-else>
					<div class="flex flex-wrap items-center gap-2">
						<FormControl
							v-model="search"
							type="text"
							class="min-w-0 flex-1"
							:placeholder="__('Search by name or roll number')"
							:aria-label="__('Search by name or roll number')"
							data-testid="attendance-search"
						/>
						<Switch
							v-model="absentOnly"
							:label="__('Show absent only')"
							data-testid="attendance-absent-only"
						/>
					</div>
					<div
						class="flex items-center justify-between text-p-sm text-ink-gray-6"
					>
						<span>
							{{
								__('{0} of {1} present').format(
									presentCount,
									state.students.length
								)
							}}
						</span>
						<button
							type="button"
							class="font-medium text-ink-gray-8 underline underline-offset-2 disabled:opacity-50"
							:disabled="state.ticks_locked || !shown.length"
							@click="tickShown(!allShownPresent)"
						>
							{{ allShownPresent ? __('Clear all') : __('Mark all present') }}
						</button>
					</div>
					<div
						class="max-h-96 overflow-y-auto rounded-6 border border-outline-gray-2"
					>
						<table class="w-full text-start text-base">
							<thead
								class="sticky top-0 bg-surface-gray-2 text-xs text-ink-gray-6"
							>
								<tr>
									<th scope="col" class="px-3 py-2 text-start font-medium">
										{{ __('Roll No.') }}
									</th>
									<th scope="col" class="px-3 py-2 text-start font-medium">
										{{ __('Name') }}
									</th>
									<th scope="col" class="px-3 py-2 text-start font-medium">
										{{ __('Marked by') }}
									</th>
									<th
										scope="col"
										class="w-24 px-3 py-2 text-center font-medium"
									>
										{{ __('Present') }}
									</th>
								</tr>
							</thead>
							<tbody>
								<tr
									v-for="student in shown"
									:key="student.enrollment"
									class="border-t border-outline-gray-1"
								>
									<td class="px-3 py-2 text-ink-gray-7">
										{{ student.roll_number || '—' }}
									</td>
									<td class="px-3 py-2 text-ink-gray-9">
										{{ student.member_name }}
									</td>
									<td class="px-3 py-2 text-ink-gray-7">
										{{ sourceLabel(student) }}
									</td>
									<td class="px-3 py-2 text-center">
										<Checkbox
											:modelValue="student.present"
											:disabled="
												state.ticks_locked || saving.has(student.enrollment)
											"
											:aria-label="
												__('{0} present').format(student.member_name)
											"
											@update:modelValue="
												(on) => tick([student.enrollment], Boolean(on))
											"
										/>
									</td>
								</tr>
								<tr v-if="!shown.length">
									<td
										colspan="4"
										class="px-3 py-6 text-center text-p-sm text-ink-gray-6"
									>
										{{
											absentOnly && !search
												? __('Everyone is marked present.')
												: __('No student matches.')
										}}
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</template>
			</template>
		</div>
		<template #actions>
			<div class="flex justify-end">
				<Button :label="__('Done')" @click="open = false" />
			</div>
		</template>
	</Dialog>

	<Teleport to="body">
		<div
			v-if="projecting"
			class="fixed inset-0 z-50 flex flex-col items-center justify-center gap-6 bg-surface-base p-6"
			data-testid="projector"
		>
			<svg
				v-if="qr"
				:viewBox="`0 0 ${qr.size} ${qr.size}`"
				shape-rendering="crispEdges"
				role="img"
				:aria-label="__('Attendance code')"
				class="aspect-square h-[70vh] max-w-full text-ink-gray-9"
			>
				<path :d="qr.path" fill="currentColor" />
			</svg>
			<p class="text-3xl font-semibold text-ink-gray-9">
				{{
					__('{0} of {1} marked').format(qr?.present ?? 0, qr?.enrolled ?? 0)
				}}
				· {{ countdown }}
			</p>
			<Button variant="solid" theme="red" :loading="busy" @click="close">
				{{ __('Close attendance') }}
			</Button>
		</div>
	</Teleport>
</template>

<script setup lang="ts">
// Fork: an offline class's attendance (lms/lms/offline_class.py, lms/lms/minute_paper.py),
// laid out by stage: before (start QR attendance, are the phones ready), live (countdown,
// count, show the code, check the room), ending (papers still arriving) and after (the
// report, then the students). The batch's students by roll number update every 2 s while
// marks can arrive; ticks save one at a time and wait while QR marking is under way.
// Phones are approved from the batch dashboard's student list, not here.
import {
	Button,
	Checkbox,
	Dialog,
	FormControl,
	Switch,
	TabButtons,
	toast,
} from 'frappe-ui'
import { useRouter } from 'vue-router'
import {
	computed,
	defineAsyncComponent,
	nextTick,
	onBeforeUnmount,
	ref,
	watch,
} from 'vue'
import { attendanceCall } from '@/utils/attendanceCall'
import { resourceErrorMessage } from '@/utils/resource'

const AttendanceReport = defineAsyncComponent(
	() => import('@/components/Attendance/AttendanceReport.vue')
)

type Student = {
	enrollment: string
	member_name: string
	roll_number: string | null
	present: boolean
	source: 'QR' | 'Hand' | null
	clearest: string | null
}

type State = {
	students: Student[]
	open: boolean
	closes_in: number
	minute_paper: boolean
	ticks_locked: boolean
	unlocks_in: number
	status: '' | 'Attendance open' | 'Ended'
	phones: { approved: number; pending: number }
	batch: string
	today: boolean
}

const POLL_MS = 2000

const props = defineProps<{
	liveClass: string
	title: string
}>()
const emit = defineEmits<{ saved: [] }>()

// After attendance, the attendance list comes first; the report is a click away.
const views = [
	{ label: __('Student Participants'), value: 'students' },
	{ label: __('Report'), value: 'report' },
]
const router = useRouter()

const open = ref(false)
const loading = ref(false)
const busy = ref(false)
const view = ref('students')
const state = ref<State>({
	students: [],
	open: false,
	closes_in: 0,
	minute_paper: true,
	ticks_locked: false,
	unlocks_in: 0,
	status: '',
	phones: { approved: 0, pending: 0 },
	batch: '',
	today: false,
})
const minutePaper = ref(true)
const saving = ref(new Set<string>())
const search = ref('')
const absentOnly = ref(false)
const spotCount = ref(5)
const spotted = ref<{ enrollment: string; member_name: string }[]>([])
// The projector replaces the dialog on screen (the dialog is hidden, not closed), so
// the dialog's own Esc and click-outside can't dismiss it. Close attendance or Esc
// closes attendance.
const projecting = ref(false)
const qr = ref<{
	size: number
	path: string
	present: number
	enrolled: number
} | null>(null)
const closesAt = ref(0)
const unlocksAt = ref(0)
const now = ref(Date.now())
let changed = false
let pollTimer: number | undefined
let qrTimer: number | undefined
const clock = window.setInterval(() => (now.value = Date.now()), 1000)

/** What the instructor needs now: before QR attendance, while it is open, while
 * scanned papers can still arrive, and after. */
const stage = computed(() => {
	if (state.value.open) return 'live'
	if (state.value.ticks_locked) return 'ending'
	return state.value.status === 'Ended' ? 'after' : 'before'
})

const presentCount = computed(
	() => state.value.students.filter((s) => s.present).length
)

const shown = computed(() => {
	const text = search.value.trim().toLowerCase()
	const rows = state.value.students.filter(
		(s) =>
			(!absentOnly.value || !s.present) &&
			(!text ||
				s.member_name.toLowerCase().includes(text) ||
				(s.roll_number || '').toLowerCase().includes(text))
	)
	// While attendance is open, who is still missing comes first (roll order kept).
	return stage.value === 'live'
		? [...rows].sort((a, b) => Number(a.present) - Number(b.present))
		: rows
})

const markedPercent = computed(() =>
	state.value.students.length
		? Math.round((100 * presentCount.value) / state.value.students.length)
		: 0
)

const allShownPresent = computed(
	() => shown.value.length > 0 && shown.value.every((s) => s.present)
)

function minutesSeconds(at: number) {
	const left = Math.max(0, Math.round((at - now.value) / 1000))
	return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`
}
const countdown = computed(() => minutesSeconds(closesAt.value))
const unlockCountdown = computed(() => minutesSeconds(unlocksAt.value))

// The 5 minutes after close in which scanned papers can still arrive
// (FINALISE_AFTER in lms/lms/offline_class.py): the bar drains to empty over them.
const PAPERS_WAIT_MS = 5 * 60 * 1000
const papersLeftPercent = computed(() =>
	Math.min(
		100,
		Math.max(0, (100 * (unlocksAt.value - now.value)) / PAPERS_WAIT_MS)
	)
)

function sourceLabel(student: Student) {
	if (!student.present) return ''
	if (student.source === 'Hand') return __('Hand')
	return student.clearest ? __('QR, with paper') : __('QR')
}

async function load() {
	state.value = await attendanceCall('offline_class.get_offline_attendance', {
		live_class: props.liveClass,
	})
	closesAt.value = Date.now() + state.value.closes_in * 1000
	unlocksAt.value = Date.now() + state.value.unlocks_in * 1000
	if (!state.value.open) projecting.value = false
}

/** Every 2 s while marks can arrive (open, or the 5 minutes after). */
function schedulePoll() {
	window.clearTimeout(pollTimer)
	if (!open.value || !(state.value.open || state.value.ticks_locked)) return
	pollTimer = window.setTimeout(async () => {
		await load().catch(() => {})
		schedulePoll()
	}, POLL_MS)
}

async function openDialog() {
	open.value = true
	loading.value = true
	search.value = ''
	absentOnly.value = false
	spotted.value = []
	view.value = 'students'
	try {
		await load()
		minutePaper.value = state.value.minute_paper
		schedulePoll()
	} catch (e) {
		toast.error(resourceErrorMessage(e, __('Could not load the attendance')))
		open.value = false
	} finally {
		loading.value = false
	}
}

async function start() {
	busy.value = true
	try {
		await attendanceCall('minute_paper.attendance_start', {
			live_class: props.liveClass,
			minute_paper: minutePaper.value,
		})
		changed = true // QR marks change the class's count
		await load()
		schedulePoll()
		project()
	} catch (e) {
		toast.error(resourceErrorMessage(e, __('Could not start attendance')))
	} finally {
		busy.value = false
	}
}

async function close() {
	busy.value = true
	try {
		await attendanceCall('minute_paper.attendance_close', {
			live_class: props.liveClass,
		})
		projecting.value = false
		absentOnly.value = true // who didn't mark is what's left to check
		await load()
		schedulePoll()
	} catch (e) {
		toast.error(resourceErrorMessage(e, __('Could not close attendance')))
	} finally {
		busy.value = false
	}
}

/** The code changes every 30 s: fetch it at each boundary while projecting. */
async function fetchCode() {
	window.clearTimeout(qrTimer)
	if (!projecting.value) return
	try {
		const result: any = await attendanceCall('minute_paper.attendance_qr', {
			live_class: props.liveClass,
		})
		qr.value = {
			size: result.modules.length,
			path: modulePath(result.modules),
			present: result.present,
			enrolled: result.enrolled,
		}
		closesAt.value = Date.now() + result.closes_in * 1000
		qrTimer = window.setTimeout(fetchCode, result.next_in * 1000 + 200)
	} catch {
		projecting.value = false // closed meanwhile
	}
}

/** One square per dark module, as a single path. */
function modulePath(rows: string[]) {
	let d = ''
	rows.forEach((row, y) => {
		for (let x = 0; x < row.length; x++)
			if (row[x] === '1') d += `M${x} ${y}h1v1h-1z`
	})
	return d
}

async function project() {
	projecting.value = true
	qr.value = null
	await nextTick()
	fetchCode()
}

function onProjectorKey(event: KeyboardEvent) {
	if (event.key !== 'Escape') return
	event.preventDefault()
	if (!busy.value) close()
}

watch(projecting, (on) => {
	if (on) window.addEventListener('keydown', onProjectorKey)
	else {
		window.removeEventListener('keydown', onProjectorKey)
		window.clearTimeout(qrTimer)
	}
})

async function tick(enrollments: string[], present: boolean, note?: string) {
	enrollments.forEach((m) => saving.value.add(m))
	saving.value = new Set(saving.value)
	try {
		await attendanceCall('offline_class.save_offline_attendance', {
			live_class: props.liveClass,
			enrollments,
			present,
			note,
		})
		changed = true
		await load()
	} catch (e) {
		toast.error(resourceErrorMessage(e, __('Could not save the attendance')))
	} finally {
		enrollments.forEach((m) => saving.value.delete(m))
		saving.value = new Set(saving.value)
	}
}

function tickShown(present: boolean) {
	return tick(
		shown.value.map((s) => s.enrollment),
		present
	)
}

async function spotCheck() {
	try {
		spotted.value = await attendanceCall('minute_paper.attendance_spot_check', {
			live_class: props.liveClass,
			n: Number(spotCount.value) || 5,
		})
	} catch (e) {
		toast.error(resourceErrorMessage(e, __('Could not pick students')))
	}
}

async function missing(enrollment: string) {
	await tick([enrollment], false, __('Spot check'))
	spotted.value = spotted.value.filter((s) => s.enrollment !== enrollment)
}

/** Phones are approved from the batch dashboard's student list, filtered to those waiting. */
function goToPhones() {
	open.value = false
	router.push({
		name: 'BatchDetail',
		params: { batchName: state.value.batch },
		query: { phone: 'waiting' },
		hash: '#dashboard',
	})
}

watch(open, (isOpen) => {
	if (isOpen) return
	window.clearTimeout(pollTimer)
	projecting.value = false
	if (changed) emit('saved')
	changed = false
})

onBeforeUnmount(() => {
	window.removeEventListener('keydown', onProjectorKey)
	window.clearTimeout(pollTimer)
	window.clearTimeout(qrTimer)
	window.clearInterval(clock)
})
</script>
