<template>
	<span
		v-if="state?.open_until"
		class="shrink-0 text-[12px] text-ink-green-8"
		data-testid="reopened"
	>
		{{ __('Open until {0}').format(dayjs(state.open_until).format('HH:mm')) }}
	</span>
	<Button
		v-else-if="state?.can_reopen"
		size="sm"
		:label="__('Reopen 30 min')"
		:tooltip="
			__(
				'Reopen it for this student for 30 minutes, or until they submit. A timed quiz started in that time runs its full duration.'
			)
		"
		:loading="loading"
		@click="reopen"
	/>
</template>

<script setup lang="ts">
// Fork: an instructor reopens a closed assessment for one student who hasn't submitted it
// (lms/lms/deadline_exemption.py). A sheet's rows share one request.
import { Button, toast } from 'frappe-ui'
import { computed } from 'vue'
import { useFrappeGetCall, useFrappePostCall } from '@/data'
import dayjs from '@/utils/dayjs'

const props = defineProps<{
	batch: string
	enrollment: string
	/** "quiz:<name>" or "assignment:<name>" */
	assessment: string
}>()

interface State {
	open_until: string | null
	can_reopen: boolean
}
const states = useFrappeGetCall<{ message: Record<string, State> }>(
	'lms.lms.deadline_exemption.get_exemptions',
	() => ({ batch: props.batch, enrollment: props.enrollment })
)
const state = computed(() => states.data.value?.message?.[props.assessment])

const { call, loading } = useFrappePostCall(
	'lms.lms.deadline_exemption.reopen_assessment'
)
async function reopen() {
	try {
		await call({ ...props })
		await states.mutate()
		toast.success(__('Reopened for 30 minutes'))
	} catch (e: any) {
		toast.error(e.messages?.[0] || __('Could not reopen it'))
	}
}
</script>
