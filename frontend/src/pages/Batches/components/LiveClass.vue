<template>
	<div class="flex flex-1 flex-col p-5">
		<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
		<CardGridSkeleton
			v-if="isPending"
			heading
			:count="4"
			:lines="3"
			columns="@lg:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4"
			:empty="needsProvider"
		/>
		<template v-if="liveClasses.data?.length">
			<Alert
				v-if="canManageClasses() && !hasProviderAccount()"
				theme="amber"
				class="mb-5"
				:title="__('No conferencing account')"
				:description="
					__(
						'Please select a conferencing provider and add an account to the batch to create live classes.'
					)
				"
			/>

			<div class="flex items-center justify-between">
				<div class="text-lg-semibold text-ink-gray-9">
					{{ __('Live Class') }}
				</div>
				<Button
					v-if="canCreateClass()"
					data-testid="live-class-add"
					@click="openLiveClassForm"
				>
					<template #prefix>
						<span class="lucide-plus h-4 w-4" />
					</template>
					<span>
						{{ __('Add') }}
					</span>
				</Button>
			</div>
		</template>
		<div
			v-if="liveClasses.data?.length"
			class="grid grid-cols-1 @lg:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-5 mt-5"
		>
			<div
				v-for="cls in liveClasses.data"
				:key="cls.name"
				class="flex flex-col border rounded-5 h-full text-ink-gray-7 hover:border-outline-gray-3 p-3"
				:class="{
					'cursor-pointer': isAdmin() && cls.attendees > 0,
				}"
				@click="
					() => {
						openAttendanceModal(cls)
					}
				"
			>
				<div class="flex items-start justify-between gap-2 mb-1">
					<div class="font-semibold text-ink-gray-9">
						{{ cls.title }}
					</div>
					<Button
						v-if="canEditClasses()"
						size="sm"
						variant="ghost"
						icon="lucide-pencil"
						:aria-label="`${__('Edit')}: ${cls.title}`"
						@click.stop="editClass(cls)"
					/>
					<Button
						v-if="canEditClasses() && !hasClassEnded(cls) && !cls.attendees"
						size="sm"
						variant="ghost"
						icon="lucide-trash-2"
						:aria-label="`${__('Remove')}: ${cls.title}`"
						@click.stop="removeClass(cls)"
					/>
				</div>
				<div class="short-introduction">
					{{ cls.description }}
				</div>
				<div class="mt-auto space-y-3">
					<div class="flex items-center gap-x-2">
						<span class="lucide-calendar w-4 h-4" />
						<span>
							{{ dayjs(cls.date).format('DD MMMM YYYY') }}
						</span>
					</div>
					<div class="flex items-center gap-x-2">
						<span class="lucide-clock w-4 h-4" />
						<span>
							{{ dayjs(getClassStart(cls)).format('hh:mm A') }} -
							{{ dayjs(getClassEnd(cls)).format('hh:mm A') }}
						</span>
					</div>
					<div
						v-if="cls.conferencing_provider === 'Offline'"
						class="flex items-center justify-between gap-2"
					>
						<div class="flex items-center gap-x-2">
							<span class="lucide-map-pin w-4 h-4" />
							<span>{{ __('Offline') }}</span>
						</div>
						<OfflineAttendanceButton
							v-if="user.data?.is_moderator || batch.data?.can_change_instructors"
							:live-class="cls.name"
							:title="cls.title"
							@saved="liveClasses.reload()"
						/>
					</div>
					<div
						v-if="canManageClasses() && cls.invite_status === 'Failed'"
						class="flex items-center justify-between gap-2"
					>
						<div class="flex items-center gap-x-2 text-ink-amber-5">
							<span class="lucide-circle-alert w-4 h-4" />
							<span>{{ __('Invites not sent') }}</span>
						</div>
						<Button
							size="sm"
							:loading="isRetrying(cls)"
							@click.stop="retryClassInvites(cls)"
						>
							{{ __('Retry') }}
						</Button>
					</div>
					<div
						v-if="canAccessClass(cls) && cls.join_url"
						class="flex items-center gap-x-2 text-ink-gray-9 mt-auto"
					>
						<a
							v-if="
								user.data?.is_moderator ||
								user.data?.is_evaluator ||
								batch.data?.can_manage
							"
							:href="safeUrl(startUrl(cls))"
							v-external
							class="cursor-pointer inline-flex items-center justify-center gap-2 transition-colors text-ink-gray-8 bg-surface-gray-2 hover:bg-surface-gray-3 active:bg-surface-gray-4 h-7 text-base px-2 rounded-4"
							:class="cls.join_url ? 'w-full' : 'w-1/2'"
						>
							<span class="lucide-monitor h-4 w-4" />
							{{ __('Start') }}
						</a>
						<a
							:href="safeUrl(cls.join_url)"
							v-external
							class="w-full cursor-pointer inline-flex items-center justify-center gap-2 transition-colors text-ink-gray-8 bg-surface-gray-2 hover:bg-surface-gray-3 active:bg-surface-gray-4 h-7 text-base px-2 rounded-4"
						>
							<span class="lucide-video h-4 w-4" />
							{{ __('Join') }}
						</a>
					</div>
					<Tooltip
						v-else-if="hasClassEnded(cls)"
						:text="__('This class has ended')"
						:side="inlineEndSide()"
					>
						<div class="flex items-center gap-x-2 text-ink-amber-5 w-fit">
							<span class="lucide-info w-4 h-4" />
							<span>
								{{ __('Ended') }}
							</span>
							<span
								v-if="myAttendance.data"
								role="img"
								class="size-2 rounded-full"
								:class="
									attendedClasses.has(cls.name)
										? 'bg-surface-green-4'
										: 'bg-surface-red-4'
								"
								:aria-label="
									attendedClasses.has(cls.name)
										? __('Present')
										: __('Absent')
								"
							/>
						</div>
					</Tooltip>
				</div>
			</div>
		</div>
		<EmptyStateLayout
			v-else-if="liveClasses.data"
			name="Live Classes"
			icon="lucide-laptop"
			width="lg"
			:title="emptyState.title"
			:description="emptyState.description"
		>
			<Button
				v-if="canCreateClass()"
				data-testid="live-class-add"
				variant="subtle"
				:label="__('Schedule a Class')"
				@click="openLiveClassForm"
			>
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
			</Button>
			<Button
				v-else-if="needsProvider"
				variant="subtle"
				:label="__('Open Settings')"
				@click="openSettings"
			/>

		</EmptyStateLayout>
		<div
			v-if="liveClasses.data?.length && liveClasses.hasNextPage"
			class="flex justify-center mt-5"
		>
			<Button
				:label="__('Load More')"
				:loading="liveClasses.list.loading"
				@click="liveClasses.next()"
			/>
		</div>
	</div>

	<LiveClassAttendance
		v-if="showAttendance"
		v-model="showAttendance"
		:live_class="attendanceFor"
	/>
</template>
<script setup>
// TODO(a11y): the class card is click-activated — it opens the attendance
// modal — but carries nested Start/Join anchors, so it cannot become a
// <button> without invalid nesting. Reaching it by keyboard needs a dedicated
// action control, which is a redesign rather than an attribute.
import {
	Alert,
	call,
	createListResource,
	createResource,
	Button,
	Tooltip,
	toast,
} from 'frappe-ui'
import { inlineEndSide } from '@/utils/textDirection'
import { computed, inject, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { formatTime } from '@/utils/'
import { openBatchForm } from '@/composables/useBatchForms'
import { openFormRoute } from '@/composables/useFormRoute'
import { createDialog } from '@/utils/dialogs'
import OfflineAttendanceButton from '@/components/OfflineAttendanceButton.vue'
import LiveClassAttendance from '@/components/Modals/LiveClassAttendance.vue'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import CardGridSkeleton from '@/components/Skeletons/CardGridSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { safeUrl } from '@/utils/safeUrl'
import { serverNow } from '@/utils/serverTime'

const user = inject('$user')
const route = useRoute()
const router = useRouter()
const dayjs = inject('$dayjs')
const readOnlyMode = window.read_only_mode
const showAttendance = ref(false)
const attendanceFor = ref(null)

const props = defineProps({
	batch: {
		type: Object,
		required: true,
	},
})

// The `cache` key is what lets LiveClassForm refresh this list after a create
// without a prop or a defineModel between them: it looks the instance up by
// this exact key (getCachedListResource) rather than constructing one, so the
// options below stay authoritative. Keep the key in step with the form's.
const liveClasses = createListResource({
	doctype: 'LMS Live Class',
	cache: ['liveClasses', props.batch.data?.name],
	filters: {
		batch_name: props.batch.data?.name,
	},
	fields: [
		'name',
		'title',
		'description',
		'time',
		'date',
		'duration',
		'attendees',
		'start_url',
		'join_url',
		'owner',
		'conferencing_provider',
		'batch_name',
		'invite_status',
	],
	// Every class, in time order: nothing pages this list.
	orderBy: 'date desc, time desc', // fork: latest first
	pageLength: 500,
	auto: true,
})

const isPending = computed(() => liveClasses.list.loading && !liveClasses.data)

const loadingAnnouncement = useLoadingAnnouncement(
	() => isPending.value,
	() => __('Classes loaded')
)

// The student's own attendance, for the present/absent dot on ended classes.
const myAttendance = createResource({
	url: 'lms.lms.offline_class.get_my_attendance',
	params: { batch: props.batch.data?.name },
	auto: Boolean(props.batch.data?.is_student),
})
const attendedClasses = computed(
	() =>
		new Set(
			(myAttendance.data?.classes ?? [])
				.filter((row) => row.status === 'attended')
				.map((row) => row.name)
		)
)

// A class is Failed once Google Calendar has refused its learners' invites on
// every automatic retry; the hosts get a notification pointing here.
const retryInvites = createResource({
	url: 'lms.lms.doctype.lms_live_class.lms_live_class.retry_invites',
})

const isRetrying = (cls) =>
	retryInvites.loading && retryInvites.params?.live_class === cls.name

const retryClassInvites = (cls) => {
	if (retryInvites.loading) return
	retryInvites.submit(
		{ live_class: cls.name },
		{
			onSuccess(sent) {
				if (!sent) {
					toast.error(
						__(
							"Google Calendar still isn't responding. Try again in a few minutes."
						)
					)
					return
				}
				toast.success(__('Invites sent'))
				liveClasses.reload()
			},
			onError(err) {
				toast.error(err.messages?.[0] || err)
			},
		}
	)
}

const openLiveClassForm = () => {
	openBatchForm(router, 'NewLiveClass', props.batch.data?.name, route.hash)
}

// Editing a class (pages/Forms/ClassForm.vue): the batch's instructors and Moderators.
const canEditClasses = () => !readOnlyMode && canManageClasses()
// Removing a class that hasn't ended and has no attendance; after_delete drops its calendar event.
const removeClass = (cls) =>
	createDialog({
		title: __('Remove this class?'),
		message: __('{0} will be removed for everyone in this batch.').format(
			cls.title
		),
		actions: [
			{
				label: __('Remove'),
				theme: 'red',
				variant: 'solid',
				// Not liveClasses.delete: its refetch keeps the current page's start, so past
				// Load More the removed class would stay. reload() refetches every loaded page.
				onClick: ({ close }) =>
					call('frappe.client.delete', {
						doctype: 'LMS Live Class',
						name: cls.name,
					})
						.then(() => {
							close()
							toast.success(__('Class removed'))
							liveClasses.reload()
						})
						.catch((err) => toast.error(err.messages?.[0] || err)),
			},
		],
	})
const editClass = (cls) =>
	openFormRoute(router, {
		name: 'EditLiveClass',
		params: { batchName: props.batch.data?.name, liveClassName: cls.name },
		hash: route.hash,
	})

const hasProviderAccount = () => {
	const data = props.batch.data
	if (data?.conferencing_provider === 'Zoom' && data?.zoom_account) return true
	if (
		data?.conferencing_provider === 'Google Meet' &&
		data?.google_meet_account
	)
		return true
	return false
}

// Moderators and the batch's instructors: the only users the server lets
// create a class or retry its invites. isAdmin also takes in every evaluator,
// who would only get a permission error.
const canManageClasses = () =>
	Boolean(user.data?.is_moderator || props.batch.data?.can_schedule_classes)

// The fork's one Add (pages/Forms/ClassForm.vue) adds an offline class too, which needs
// no Zoom or Google Meet account; the form offers Online only once the batch has one.
const canCreateClass = () => {
	if (readOnlyMode) return false
	return canManageClasses()
}

// Someone who could schedule classes but has no Zoom or Google Meet account on the batch yet.
const needsProvider = computed(
	() => !readOnlyMode && canManageClasses() && !hasProviderAccount()
)

const emptyState = computed(() => {
	if (needsProvider.value) {
		return {
			title: __('Set up live classes'),
			description: __(
				'Pick Zoom or Google Meet for this batch in Settings, then schedule classes your students join from here.'
			),
		}
	}
	if (canCreateClass()) {
		return {
			title: __('No live classes yet'),
			description: __(
				'Schedule a class on Zoom or Google Meet. Students get a reminder and join from here.'
			),
		}
	}
	return {
		title: __('No live classes yet'),
		description: __(
			'Classes your instructors schedule show up here, with a link to join.'
		),
	}
})

const openSettings = () => router.push({ ...route, hash: '#settings' })

const isAdmin = () => {
	return (
		user.data?.is_moderator ||
		user.data?.is_evaluator ||
		Boolean(props.batch.data?.can_manage)
	)
}

// The start link is not sent to every instructor, so Start goes through the
// server, which opens the class for the batch's staff.
const startUrl = (cls) =>
	`/api/method/lms.lms.api.start_live_class?live_class=${encodeURIComponent(
		cls.name
	)}`

const canAccessClass = (cls) => {
	const today = dayjs(serverNow()).format('YYYY-MM-DD')
	if (cls.date !== today) return false
	if (hasClassEnded(cls)) return false
	return true
}

const getClassStart = (cls) => {
	return dayjs(`${cls.date}T${cls.time}`).toDate()
}

const getClassEnd = (cls) => {
	const classStart = getClassStart(cls)
	return new Date(classStart.getTime() + cls.duration * 60000)
}

const hasClassEnded = (cls) => {
	const classEnd = getClassEnd(cls)
	const now = serverNow()
	return now > classEnd
}

const openAttendanceModal = (cls) => {
	if (!isAdmin()) return
	if (cls.attendees <= 0) return
	attendanceFor.value = cls
	showAttendance.value = true
}
</script>
<style>
.short-introduction {
	display: -webkit-box;
	-webkit-line-clamp: 2;
	-webkit-box-orient: vertical;
	text-overflow: ellipsis;
	width: 100%;
	overflow: hidden;
	margin: 0.25rem 0 1.5rem;
	line-height: 1.5;
}
</style>
