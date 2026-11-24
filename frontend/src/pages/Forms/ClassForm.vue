<template>
	<FormShell
		:title="liveClassName ? __('Edit Class') : __('New Class')"
		size="xl"
		position="top"
		:loading="loading"
		:message="refusal"
		@close="close"
	>
		<template #default>
			<div data-testid="class-form-fields" class="flex flex-col gap-4">
				<div>
					<RadioGroup
						:modelValue="form.type"
						:label="__('Type of class')"
						orientation="horizontal"
						@update:modelValue="setType"
					>
						<Radio
							v-for="option in typeOptions"
							:key="option.value"
							:value="option.value"
							:label="option.label"
							:disabled="option.disabled"
						/>
					</RadioGroup>
					<p
						v-if="!liveClassName && !hasProviderAccount"
						class="mt-1 text-p-sm text-ink-gray-6"
					>
						{{
							__(
								'Online classes need a Zoom or Google Meet account in the batch settings.',
							)
						}}
					</p>
				</div>

				<div class="grid grid-cols-1 md:grid-cols-2 gap-4">
					<FormControl
						v-model="form.title"
						:label="__('Title')"
						:required="true"
						class="md:col-span-2"
					/>
					<FormControl
						v-model="form.start"
						type="datetime"
						format="YYYY-MM-DD HH:mm"
						:label="__('Start Date and Time')"
						:required="true"
						:disabled="hasAttendance"
					/>
					<FormControl
						v-model="form.duration"
						type="number"
						:label="__('Duration (in minutes)')"
						:required="true"
						:disabled="hasAttendance"
					/>
					<Combobox
						:modelValue="form.timezone"
						:options="timezones"
						:label="__('Timezone')"
						:required="true"
						:disabled="hasAttendance"
						@update:modelValue="(value) => (form.timezone = value)"
					/>
					<FormControl
						v-if="isNewOnline && provider === 'Zoom'"
						v-model="form.auto_recording"
						type="select"
						:options="recordingOptions"
						:label="__('Auto Recording')"
					/>
				</div>
				<p v-if="hasAttendance" class="text-p-sm text-ink-gray-6">
					{{ __('This class has attendance, so its date, time and duration are fixed.') }}
				</p>
				<FormControl
					v-model="form.description"
					type="textarea"
					:label="__('Description')"
				/>
				<p
					v-if="calendarMissing"
					data-testid="class-form-calendar-missing"
					role="alert"
					class="text-p-sm text-ink-gray-7"
				>
					{{ calendarMissing.message }}
					<button
						v-if="calendarMissing.setUp"
						type="button"
						class="font-medium text-ink-gray-9 underline underline-offset-2"
						@click="calendarMissing.setUp"
					>
						{{ __('Set up') }}
					</button>
				</p>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="class-form-save"
				:label="liveClassName ? __('Save') : __('Create')"
				variant="solid"
				:loading="saving"
				@click="save"
			/>
		</template>
	</FormShell>
</template>

<script setup>
// The Classes tab's one form: a new class, online (Zoom or Google Meet, booked through
// upstream's endpoints) or offline (lms/lms/offline_class.py), or editing any class.
// Its online half carries over upstream's LiveClassForm (provider, auto recording, a
// future start, the missing Google Calendar), which no route opens any more.
import {
	call,
	Combobox,
	FormControl,
	getCachedListResource,
	Radio,
	RadioGroup,
	toast,
} from 'frappe-ui'
import { computed, inject, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'
// @/utils (and the settings helpers) load when needed, not with this module: the
// route table imports it, and @/utils pulls in the video player.
const utils = () => import('@/utils/')

const props = defineProps({
	batchName: { type: String, required: true },
	liveClassName: { type: String, default: '' },
})

const user = inject('$user')
const dayjs = inject('$dayjs')
const route = useRoute()
const router = useRouter()
const { close } = useFormRoute(
	batchRouteLocation('BatchDetail', props.batchName, route.hash),
)
const batch = useBatchDetails(() => props.batchName)
const timezones = ref([])
const recordingOptions = [
	{ label: __('No Recording'), value: 'No Recording' },
	{ label: __('Local'), value: 'Local' },
	{ label: __('Cloud'), value: 'Cloud' },
]

const form = reactive({
	type: '',
	title: '',
	description: '',
	start: '',
	duration: 60,
	timezone: '',
	auto_recording: 'No Recording',
})
const loadingClass = ref(Boolean(props.liveClassName))
const saving = ref(false)
const calendarMissing = ref(null)
// Once a class has attendance its time is fixed (lms.lms.minute_paper.lock_attended_class).
const hasAttendance = ref(false)

const provider = computed(() => batch.data?.conferencing_provider || null)
const hasProviderAccount = computed(() => {
	const data = batch.data
	if (data?.conferencing_provider === 'Zoom') return Boolean(data.zoom_account)
	if (data?.conferencing_provider === 'Google Meet')
		return Boolean(data.google_meet_account)
	return false
})
const isNewOnline = computed(
	() => !props.liveClassName && form.type === 'Online',
)

// A class's type is fixed once made: an online one has its meeting booked.
const typeOptions = computed(() => [
	{
		label: __('Online'),
		value: 'Online',
		disabled: Boolean(props.liveClassName) || !hasProviderAccount.value,
	},
	{
		label: __('Offline'),
		value: 'Offline',
		disabled: Boolean(props.liveClassName),
	},
])

function setType(type) {
	form.type = type
	calendarMissing.value = null
	if (type === 'Offline') {
		// Today, the current hour (14:00 at 14:37), an hour long.
		form.start = dayjs().startOf('hour').format('YYYY-MM-DD HH:mm')
		form.duration = 60
	} else {
		form.start = ''
	}
}

// A new class starts online when the batch can book one, offline otherwise.
watch(
	() => batch.data,
	(data) => {
		if (data && !props.liveClassName && !form.type)
			setType(hasProviderAccount.value ? 'Online' : 'Offline')
	},
	{ immediate: true },
)

const loading = computed(
	() => loadingClass.value || (!batch.data && batch.loading),
)

// The server's rule too (check_can_schedule_live_class, LMS Live Class's write rule):
// the batch's instructors and Moderators.
const refusal = computed(() => {
	if (window.read_only_mode) return __('This site is in read-only mode.')
	if (
		batch.data &&
		!user.data?.is_moderator &&
		!batch.data.can_schedule_classes
	)
		return __(
			"You can't schedule classes for this batch. Ask one of its instructors or a Moderator.",
		)
	return null
})

onMounted(async () => {
	const { getTimezones, getUserTimezone } = await utils()
	timezones.value = getTimezones().map((tz) => ({ label: tz, value: tz }))
	if (!props.liveClassName) {
		form.timezone ||= getUserTimezone()
		return
	}
	try {
		const doc = await call('frappe.client.get', {
			doctype: 'LMS Live Class',
			name: props.liveClassName,
		})
		form.type = doc.conferencing_provider === 'Offline' ? 'Offline' : 'Online'
		for (const field of ['title', 'description', 'duration', 'timezone'])
			form[field] = doc[field] ?? ''
		form.start = `${doc.date} ${String(doc.time || '').slice(0, 5)}`
		hasAttendance.value = Boolean(doc.attendees > 0 || doc.class_status)
	} catch (e) {
		toast.error(e?.messages?.[0] || __('Could not load the class'))
	} finally {
		loadingClass.value = false
	}
})

const start = computed(() => dayjs(form.start))

const invalid = () => {
	if (!form.type) return __('Choose the type of class.')
	if (!form.title.trim()) return __('Please enter a title.')
	if (!form.start || !start.value.isValid())
		return __('Please select the start date and time.')
	if (!(Number(form.duration) > 0)) return __('Please enter a duration.')
	if (!form.timezone) return __('Please select a timezone.')
	// A meeting can only be booked ahead (upstream LiveClassForm's rule).
	if (
		isNewOnline.value &&
		dayjs(start.value.format('YYYY-MM-DDTHH:mm'))
			.tz(form.timezone, true)
			.isSameOrBefore(dayjs().tz(form.timezone, false), 'minute')
	)
		return __('Please select a future date and time.')
	return null
}

async function save() {
	if (refusal.value || saving.value) return
	const error = invalid()
	if (error) return toast.error(error)
	const values = {
		title: form.title,
		description: form.description,
		date: start.value.format('YYYY-MM-DD'),
		time: start.value.format('HH:mm'),
		duration: form.duration,
		timezone: form.timezone,
	}
	saving.value = true
	calendarMissing.value = null
	try {
		if (props.liveClassName) {
			await call('frappe.client.set_value', {
				doctype: 'LMS Live Class',
				name: props.liveClassName,
				fieldname: hasAttendance.value
					? { title: values.title, description: values.description }
					: values,
			})
		} else if (form.type === 'Offline') {
			await call('lms.lms.offline_class.create_offline_class', {
				batch_name: props.batchName,
				...values,
			})
		} else if (provider.value === 'Google Meet') {
			await call(
				'lms.lms.doctype.lms_batch.lms_batch.create_google_meet_live_class',
				{
					batch_name: props.batchName,
					google_meet_account: batch.data.google_meet_account,
					...values,
				},
			)
		} else {
			await call('lms.lms.doctype.lms_batch.lms_batch.create_live_class', {
				batch_name: props.batchName,
				zoom_account: batch.data.zoom_account,
				auto_recording: form.auto_recording,
				...values,
			})
		}
		getCachedListResource(['liveClasses', props.batchName])?.reload()
		close()
	} catch (e) {
		if (e?.exc_type === 'GoogleCalendarMissingError') {
			showCalendarMissing(e.messages?.[0] || String(e))
			return
		}
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not save the class'),
		)
	} finally {
		saving.value = false
	}
}

// Online classes go out through Google Calendar, so a missing one blocks them. Shown
// above Save (upstream LiveClassForm's), with Set up where the user can fix it.
async function showCalendarMissing(message) {
	const meet = provider.value === 'Google Meet'
	const [
		{ canManageGoogleIntegrations },
		{ canManageGoogleMeet },
		{ openSettings },
	] = await Promise.all([
		import('@/components/Settings/GoogleApi/googleApi'),
		import('@/components/Settings/GoogleMeet/googleMeet'),
		utils(),
	])
	let setUp = null
	if (
		user.data?.is_moderator &&
		(meet ? canManageGoogleMeet() : canManageGoogleIntegrations())
	) {
		setUp = () => openSettings(meet ? 'google-meet' : 'google-calendar')
	} else if (!meet && user.data?.is_evaluator && user.data?.username) {
		setUp = () =>
			router.push({
				name: 'ProfileEvaluator',
				params: { username: user.data.username },
			})
	}
	calendarMissing.value = {
		message: setUp
			? message
			: meet
				? __(
						'Ask your site administrator to add a Google Calendar to this Google Meet account.',
					)
				: __(
						'Ask your site administrator to set up your Google Calendar to schedule Zoom classes.',
					),
		setUp,
	}
}
</script>
