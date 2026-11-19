import { computed, onUnmounted, ref, watch } from 'vue'
import dayjs from '@/utils/dayjs'
import { getScheduleBlockReason } from '@/utils/schedule'
import {
	dateLabel,
	instant,
	onDay,
	timeLabel,
	type OnDayCopy,
} from '@/utils/quizSchedule'

export interface ScheduledAssessment {
	enable_scheduling?: 0 | 1
	schedule_start?: string | null
	schedule_start_iso?: string | null
	schedule_end?: string | null
	schedule_end_iso?: string | null
}

type BlockReason = 'not_started' | 'ended' | null

const CLOCK_INTERVAL_MS = 15000

// The clock ticks only while scheduling is on, so an unscheduled card leaves
// no interval behind.
function useScheduleClock(enabled: () => unknown) {
	const now = ref(new Date())
	let clock: ReturnType<typeof setInterval> | null = null

	const stop = () => {
		if (clock) clearInterval(clock)
		clock = null
	}

	watch(enabled, (on) => {
		stop()
		if (!on) return
		now.value = new Date()
		clock = setInterval(() => {
			now.value = new Date()
		}, CLOCK_INTERVAL_MS)
	})
	onUnmounted(stop)
	return now
}

export function useAssessmentSchedule(
	assessment: () => ScheduledAssessment | null | undefined,
	// Worded like the quiz's notice: `opens` per day, `ended` with {0} date, {1} time.
	messages: { opens: OnDayCopy; ended: string }
) {
	const now = useScheduleClock(() => assessment()?.enable_scheduling)
	const start = () =>
		assessment()?.schedule_start_iso || assessment()?.schedule_start
	const end = () => assessment()?.schedule_end_iso || assessment()?.schedule_end

	const scheduleBlockReason = computed<BlockReason>(() =>
		getScheduleBlockReason(
			assessment()?.enable_scheduling,
			start(),
			end(),
			now.value
		)
	)
	const scheduleBlocked = computed(() => !!scheduleBlockReason.value)
	const scheduleMessage = computed(() => {
		const reason = scheduleBlockReason.value
		const moment = instant(reason === 'not_started' ? start() : end())
		if (!reason || !moment) return ''
		const at = dayjs(now.value)
		if (reason === 'not_started') return onDay(moment, at, messages.opens)
		return messages.ended.format(dateLabel(moment, at), timeLabel(moment))
	})

	return { now, scheduleBlockReason, scheduleBlocked, scheduleMessage }
}
