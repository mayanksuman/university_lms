<template>
	<div
		v-if="shown.length || prompt"
		class="space-y-2"
		data-testid="attendance-banner"
	>
		<router-link
			v-for="cls in shown"
			:key="cls.live_class"
			:to="{ name: 'MarkAttendance' }"
			class="flex items-center justify-between gap-3 rounded-6 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3 text-ink-gray-9"
		>
			<span>
				<span class="font-medium">{{ __('Attendance is open') }}</span>
				<span class="text-ink-gray-7">· {{ cls.title }}</span>
			</span>
			<span class="inline-flex items-center gap-1 font-medium">
				<span class="lucide-scan-line size-4" aria-hidden="true" />
				{{ __('Mark attendance') }}
			</span>
		</router-link>
		<router-link
			v-if="prompt"
			:to="{ name: 'MarkAttendance' }"
			class="block rounded-6 bg-surface-gray-2 px-4 py-3 text-ink-gray-8"
		>
			{{ prompt }}
		</router-link>
	</div>
</template>

<script setup lang="ts">
// Fork: the student homepage's way into QR attendance: one line per class whose
// attendance is open for them, from Start attendance until Close attendance or ten
// minutes, whatever the class's own time; it reads only attendance_my_open, so it
// doesn't depend on the class card. Also tells a student whose phone awaits approval,
// and invites a student whose account has no phone yet to set one up.
import { attendanceCall } from '@/utils/attendanceCall'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { loadDevice } from '@/utils/attendanceDevice'

const POLL_MS = 30_000

type OpenClass = {
	live_class: string
	title: string
	present: boolean
	closesAt: number
}

const classes = ref<OpenClass[]>([])
const device = ref<any>(null)
const now = ref(Date.now())
let poll: number | undefined
let tick: number | undefined

const shown = computed(() =>
	classes.value.filter((c) => !c.present && c.closesAt > now.value)
)

const prompt = computed(() => {
	if (device.value?.status === 'Pending')
		return __(
			"This phone is waiting for your instructor's approval. Show them this code: {0}"
		).format(device.value.code)
	if (
		device.value?.enrolled &&
		!device.value.status &&
		device.value.first_phone
	)
		return __('Set up this phone for attendance')
	return ''
})

async function refresh() {
	if (document.visibilityState !== 'visible') return
	try {
		const fetched = Date.now()
		const open: any = await attendanceCall('minute_paper.attendance_my_open')
		// closes_in, not a clock time: the phone's clock may be off.
		classes.value = open.map((c: any) => ({
			...c,
			closesAt: fetched + c.closes_in * 1000,
		}))
		if (!device.value || device.value.status !== 'Active') {
			const keys = await loadDevice()
			device.value = await attendanceCall('minute_paper.device_mine', {
				key_id: keys?.keyId,
			})
		}
	} catch {
		// the banner is a convenience; the attendance page shows errors
	}
}

onMounted(() => {
	refresh()
	poll = window.setInterval(refresh, POLL_MS)
	tick = window.setInterval(() => (now.value = Date.now()), 1000)
	document.addEventListener('visibilitychange', refresh)
})

onBeforeUnmount(() => {
	window.clearInterval(poll)
	window.clearInterval(tick)
	document.removeEventListener('visibilitychange', refresh)
})
</script>
