<template>
	<FormShell
		:title="liveClassName ? __('Edit Class') : __('New Live Class')"
		size="xl"
		position="top"
		:loading="loading"
		:message="refusal"
		@close="close"
	>
		<template #loading>
			<FormLoadState
				kind="live-class"
				:failed="Boolean(stored.error)"
				class="min-h-[22rem]"
				@retry="stored.mutate()"
			/>
		</template>
		<template #default>
			<div class="flex min-h-[22rem] flex-col gap-4">
				<ClassTypeChoice
					v-if="!liveClassName && hasProviderAccount"
					type="NewOfflineClass"
					:batchName="batchName"
				/>
				<FormControl v-model="form.title" :label="__('Title')" required />
				<div class="grid grid-cols-1 gap-4 @2xl:grid-cols-2">
					<FormControl
						v-model="form.date"
						type="date"
						:format="dateFormat"
						:label="__('Date')"
						:disabled="attended"
						required
					/>
					<FormControl
						v-model="form.time"
						type="time"
						:label="__('Time')"
						:disabled="attended"
						required
					/>
					<FormControl
						v-model="form.duration"
						type="number"
						:label="__('Duration (in minutes)')"
						:disabled="attended"
						required
					/>
					<Combobox
						v-model="form.timezone"
						:options="timezones"
						:label="__('Timezone')"
						:disabled="attended"
						required
					/>
				</div>
				<p v-if="attended" class="text-p-sm text-ink-gray-6">
					{{
						__(
							'This class has attendance, so its date, time and duration are fixed.'
						)
					}}
				</p>
				<FormControl
					v-model="form.description"
					type="textarea"
					:label="__('Description')"
				/>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				:label="liveClassName ? __('Save') : __('Create')"
				variant="solid"
				:loading="saving"
				@click="save"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
// Fork: a new in-person class (lms/lms/offline_class.py), or editing any class. Online ones are
// booked through upstream's LiveClassForm.
import { Combobox, FormControl, toast } from 'frappe-ui'
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ClassTypeChoice from '@/components/Attendance/ClassTypeChoice.vue'
import FormLoadState from '@/components/FormLoadState.vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'
import { useFrappe, useFrappeGetDoc, useFrappeMutation } from '@/data'
import { getTimezones, getUserTimezone } from '@/utils/'
import dayjs from '@/utils/dayjs'
import { getDateFormat } from '@/utils/format'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps<{ batchName: string; liveClassName?: string }>()

const route = useRoute()
const { close } = useFormRoute(
	batchRouteLocation('BatchDetail', props.batchName, route.hash)
)
const batch = useBatchDetails(() => props.batchName)
const dateFormat = getDateFormat()
const timezones = getTimezones().map((zone: string) => ({
	label: zone,
	value: zone,
}))

// A new class: today, at the current hour (14:00 at 14:37), an hour long.
const form = reactive({
	title: '',
	description: '',
	date: dayjs().format('YYYY-MM-DD'),
	time: dayjs().startOf('hour').format('HH:mm'),
	duration: 60,
	timezone: getUserTimezone(),
})
const attended = ref(false)
const stored = reactive(
	useFrappeGetDoc<any>('LMS Live Class', () => props.liveClassName ?? null)
)
watch(
	() => stored.data,
	(doc) => {
		if (!doc) return
		for (const field of [
			'title',
			'description',
			'date',
			'duration',
			'timezone',
		])
			(form as any)[field] = doc[field] ?? ''
		form.time = dayjs(`${doc.date} ${doc.time}`).format('HH:mm')
		attended.value = doc.attendees > 0
	},
	{ immediate: true }
)
const loading = computed(
	() =>
		(!batch.data && batch.loading) ||
		(Boolean(props.liveClassName) && !stored.data)
)
const hasProviderAccount = computed(() =>
	Boolean(batch.data?.zoom_account || batch.data?.google_meet_account)
)
// The server's rule too: the batch's editors and live class conductors.
const refusal = computed(() => {
	if ((window as any).read_only_mode)
		return __('This site is in read-only mode.')
	if (batch.data && !batch.data.can_schedule_classes)
		return __(
			"You can't schedule live classes for this batch. Ask one of its instructors or a Moderator."
		)
	return null
})

const { call } = useFrappe()
const saving = ref(false)
const mutation = useFrappeMutation({
	run: (values: typeof form) => {
		if (!props.liveClassName)
			return call.post('lms.lms.offline_class.create_offline_class', {
				batch: props.batchName,
				...values,
			})
		const { title, description } = values
		return call.post('frappe.client.set_value', {
			doctype: 'LMS Live Class',
			name: props.liveClassName,
			fieldname: attended.value ? { title, description } : values,
		})
	},
	refreshes: [
		['lms.lms.live_classes.classes.get_batch_live_classes'],
		['lms.lms.home.lists.get_my_live_classes'],
		['lms.lms.home.lists.get_admin_live_classes'],
	],
	validate() {
		if (!form.title.trim()) return __('Please enter a title.')
		if (!form.date) return __('Please select a date.')
		if (!form.time) return __('Please select a time.')
		if (!(Number(form.duration) > 0)) return __('Please select a duration.')
		if (!form.timezone) return __('Please select a timezone.')
	},
})

async function save() {
	if (refusal.value || saving.value) return
	saving.value = true
	await mutation.run(
		{ ...form, duration: Number(form.duration) },
		{
			onSuccess: close,
			onError: (error: unknown) =>
				toast.error(
					resourceErrorMessage(error, __('Could not save the class'))
				),
		}
	)
	saving.value = false
}
</script>
