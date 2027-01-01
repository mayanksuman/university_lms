<template>
	<div class="space-y-1 text-p-sm text-ink-gray-6 empty:hidden">
		<p v-if="lock?.opens_on">
			{{
				__('Grading opens when submissions close on {0}.').format(lock.opens_on)
			}}
		</p>
		<p v-if="lock?.graded_by">
			{{ __('Graded by {0}').format(lock.graded_by) }}
		</p>
		<p v-else-if="lock?.evaluators.length">
			{{ __('Assigned to {0}').format(lock.evaluators.join(', ')) }}
		</p>
	</div>
</template>

<script setup lang="ts">
// Fork: says who graded or should grade a submission, and tells the grading panel what to
// close. The server's rule is the gate (lms/lms/grading_lock.py).
import { computed, watch } from 'vue'
import { useFrappeGetCall } from '@/data'

const props = defineProps<{ submission: { name: string; status: string } }>()
/** The evaluation is someone else's. */
const locked = defineModel<boolean>('locked')
/** Learners can still change their work: no grade yet. */
const waiting = defineModel<boolean>('waiting')

const answer = useFrappeGetCall<{
	message: {
		locked: boolean
		opens_on: string | null
		graded_by: string | null
		evaluators: string[]
	}
}>('lms.lms.grading_lock.get_grading_lock', () => ({
	submission: props.submission.name,
}))
const lock = computed(() => answer.data.value?.message)
watch(
	lock,
	(now) => {
		locked.value = Boolean(now?.locked)
		waiting.value = Boolean(now?.opens_on)
	},
	{ immediate: true }
)
</script>
