<template>
	<span
		v-if="entry?.open_until"
		class="shrink-0 text-[12px] text-ink-green-6"
		data-testid="deadline-exemption-open"
	>
		{{ __('Open until {0}').format(time(entry.open_until)) }}
	</span>
	<Button
		v-else-if="entry?.can_grant"
		size="sm"
		variant="subtle"
		:loading="granting"
		:title="
			__(
				'Reopen it for this student for 30 minutes, or until they submit. A quiz must be opened in that time, then runs its full duration.',
			)
		"
		data-testid="deadline-exemption-grant"
		@click.stop="grant"
	>
		{{ __('Reopen 30 min') }}
	</Button>
</template>

<script setup lang="ts">
// A batch instructor reopens a closed assessment for one student who hasn't
// submitted it (lms/lms/deadline_exemption.py). One row of the student sheet's
// Assessments; the rows of one sheet share one request.
import { Button, call, createResource, toast } from 'frappe-ui'
import { computed, ref } from 'vue'
import dayjs from '@/utils/dayjs'

interface ExemptionState {
	open_until: string | null
	can_grant: boolean
}

const props = defineProps<{
	batch: string
	member: string
	/** The sheet row's key: "quiz:<name>", "assignment:<name>" or "exercise:<name>". */
	rowKey: string
}>()

const DOCTYPES: Record<string, string> = {
	quiz: 'LMS Quiz',
	assignment: 'LMS Assignment',
	exercise: 'LMS Programming Exercise',
}

const states = sharedStates(props.batch, props.member)
const entry = computed<ExemptionState | undefined>(
	() => (states.data as Record<string, ExemptionState> | null)?.[props.rowKey],
)
const time = (at: string) => dayjs(at).format('h:mm a')

const granting = ref(false)
async function grant() {
	const [type, ...rest] = props.rowKey.split(':')
	granting.value = true
	try {
		states.data = await call(
			'lms.lms.deadline_exemption.grant_deadline_exemption',
			{
				batch: props.batch,
				member: props.member,
				assessment_type: DOCTYPES[type],
				assessment_name: rest.join(':'),
			},
		)
		toast.success(__('Reopened for 30 minutes'))
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message || __('Could not reopen it'))
	} finally {
		granting.value = false
	}
}
</script>

<script lang="ts">
const cache = new Map<string, ReturnType<typeof createResource>>()

/** One request per sheet: every row of a student reads the same answer. */
function sharedStates(batch: string, member: string) {
	const key = `${batch}\u0000${member}`
	let resource = cache.get(key)
	if (!resource) {
		resource = createResource({
			url: 'lms.lms.deadline_exemption.get_deadline_exemptions',
			method: 'POST',
			params: { batch, member },
		})
		cache.set(key, resource)
	}
	// Fresh each time a sheet opens: the open time runs out.
	if (!resource.loading) resource.reload()
	return resource
}
</script>
