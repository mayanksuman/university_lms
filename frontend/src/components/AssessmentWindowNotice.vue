<template>
	<p
		v-if="message"
		class="text-sm text-ink-gray-6"
		data-testid="assessment-window-notice"
	>
		{{ message }}
	</p>
</template>

<script setup lang="ts">
// The learner's submission window for a page upstream gives none (the programming
// exercise page): their batch's, from lms.lms.batch_assessment.get_my_window. The
// server refuses a save outside it; this says so before they try. Its own component,
// so the upstream page gains one tag.
import { createResource } from 'frappe-ui'
import { computed, onUnmounted, watch } from 'vue'
import dayjs from '@/utils/dayjs'
import { dateLabel, instant, onDay, timeLabel } from '@/utils/quizSchedule'

const props = defineProps<{ doctype: string; name?: string | null }>()
// Whether the window is shut now, for a page that disables its Submit button.
const emit = defineEmits<{ closed: [value: boolean] }>()

const window = createResource({
	url: 'lms.lms.batch_assessment.get_my_window',
	method: 'POST',
	makeParams: () => ({ doctype: props.doctype, name: props.name }),
	auto: false,
})
watch(
	() => props.name,
	(name) => name && window.reload(),
	{ immediate: true },
)

const closed = computed(() => Boolean(window.data?.schedule_block_reason))
watch(closed, (value) => emit('closed', value), { immediate: true })

// Reloaded as the window opens or ends, so Submit follows it without a page reload.
let timer: ReturnType<typeof setTimeout> | undefined
watch(
	() => window.data,
	(w) => {
		clearTimeout(timer)
		const reason = w?.schedule_block_reason
		const next =
			reason === 'not_started'
				? instant(w?.schedule_start_iso)
				: reason
					? null
					: instant(w?.schedule_end_iso)
		const wait = next ? next.diff(dayjs()) + 1000 : -1
		if (wait > 0 && wait < 24 * 3600 * 1000)
			timer = setTimeout(() => window.reload(), wait)
	},
)
onUnmounted(() => clearTimeout(timer))

const message = computed(() => {
	const w = window.data
	if (!w?.enable_scheduling) return ''
	// Worded like the quiz's notice (utils/quizSchedule.ts).
	const now = dayjs()
	const start = instant(w.schedule_start_iso)
	const end = instant(w.schedule_end_iso)
	if (w.schedule_block_reason === 'not_started')
		return start
			? onDay(start, now, {
					today: __('Submissions open today at {0}.'),
					tomorrow: __('Submissions open tomorrow at {0}.'),
					later: __('Submissions open on {0} at {1}.'),
				})
			: ''
	if (!end) return ''
	if (w.schedule_block_reason === 'ended')
		return __('Submissions closed on {0} at {1}.').format(
			dateLabel(end, now),
			timeLabel(end),
		)
	return onDay(end, now, {
		today: __('Submissions close today at {0}.'),
		tomorrow: __('Submissions close tomorrow at {0}.'),
		later: __('Submissions close on {0} at {1}.'),
	})
})
</script>
