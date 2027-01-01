<template>
	<DashboardStudentList
		v-model:search="search"
		v-model:page-length="pageLength"
		:rows="rows"
		:total="total"
		:loading="loading"
		:error="error"
		:columns="columns"
		row-key="enrollment"
		:list-key="listKey"
		:start="start"
		:list-options="listOptions"
		:filter-label="filterLabel"
		:filter-choices="filterChoices"
		:filter-value="stage"
		:empty-description="__('Try a different name, username or filter')"
		@page="showPage"
		@retry="reload"
		@clear-filter="clearFilter"
		@choose-filter="(value) => (stage = value as BatchFilter)"
	>
		<template #cell="{ columnKey, row, compact }">
			<PhoneBadge
				v-if="columnKey === 'phone'"
				:status="phones?.[asStudent(row).enrollment]?.status"
			/>
			<BatchStudentRowCell
				v-else
				:column-key="columnKey"
				:student="asStudent(row)"
				:actions="rowActions(asStudent(row))"
				:compact="compact"
			/>
		</template>
		<template v-if="phones && !filterLabel" #toolbar>
			<Button
				class="ms-auto"
				icon-left="lucide-smartphone"
				:label="__('Phones waiting')"
				@click="phoneWaiting = true"
			/>
		</template>
		<template #selection-actions="{ selections, unselectAll }">
			<Button
				variant="ghost"
				theme="red"
				:label="__('Remove from batch')"
				@click="confirmBulkRemove(selections, unselectAll)"
			/>
		</template>
	</DashboardStudentList>
	<StudentPhoneDialog
		v-model:open="showPhone"
		:name="phoneStudent?.member_name ?? ''"
		:phone="phones?.[phoneStudent?.enrollment ?? ''] ?? null"
		@changed="reloadPhones"
	/>
	<Dialog
		v-model:open="showRemoveDialog"
		:title="removeTitle"
		:message="removeMessage"
		size="sm"
		:actions="removeActions"
	/>
</template>
<script setup lang="ts">
import { Button, Dialog, toast } from 'frappe-ui'
import { certificateUrl } from '@/utils/certificate'
import type { DropdownOption } from 'frappe-ui'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { can, useFrappeGetCall } from '@/data'
import PhoneBadge from '@/components/Attendance/PhoneBadge.vue'
import StudentPhoneDialog, {
	type StudentPhone,
} from '@/components/Attendance/StudentPhoneDialog.vue'
import DashboardStudentList from '@/components/Dashboard/DashboardStudentList.vue'
import BatchStudentRowCell from '@/pages/Batches/components/BatchStudentRowCell.vue'
import {
	BATCH_FILTER_GROUPS,
	BATCH_FILTER_LABELS,
} from '@/utils/dashboard/filters'
import { openExternal } from '@/utils/openExternal'
import { useDashboardStudents } from '@/composables/dashboard/useDashboardStudents'
import { useStudentReminder } from '@/composables/dashboard/useDashboard'
import type {
	BatchFilter,
	BatchStudentRow,
	BatchStudentsParams,
	ClassAttendanceFilter,
	ListColumn,
	ListRow as ListRowData,
	ListViewOptions,
} from '@/types'

const props = defineProps<{
	batchName: string
}>()

const emit = defineEmits<{
	viewProgress: [student: BatchStudentRow]
	removed: []
}>()

const stage = defineModel<BatchFilter | null>('stage', { default: null })
const classFilter = defineModel<ClassAttendanceFilter | null>('classFilter', {
	default: null,
})

// Fork: phones for QR attendance, sent only to those who approve them. The Attendance dialog
// links here with ?phone=waiting. One filter at a time.
const phoneWaiting = ref(useRoute()?.query?.phone === 'waiting')
watch([stage, classFilter], ([s, c]) => {
	if (s || c) phoneWaiting.value = false
})
watch(phoneWaiting, (on) => {
	if (on) stage.value = classFilter.value = null
})
const showPhone = ref(false)
const phoneStudent = ref<BatchStudentRow | null>(null)
const { data: phoneData, mutate: refetchPhones } = useFrappeGetCall<{
	message: Record<string, StudentPhone> | null
}>('lms.lms.minute_paper.get_batch_phones', () => ({ batch: props.batchName }))
const phones = computed(() => phoneData.value?.message)
const reloadPhones = () => {
	refetchPhones()
	reload()
}

const {
	search,
	pageLength,
	rows,
	total,
	start,
	loading,
	error,
	reload,
	listKey,
	filterChoices,
	showPage,
	pending,
	showRemoveDialog,
	confirmRemove,
	confirmBulkRemove,
	removeActions,
} = useDashboardStudents<BatchStudentRow, BatchFilter, BatchStudentsParams>({
	url: 'lms.lms.dashboard.batch.get_batch_students',
	doctype: 'LMS Batch Enrollment',
	stage,
	filterGroups: BATCH_FILTER_GROUPS,
	filterLabels: BATCH_FILTER_LABELS,
	params: (paging) => ({
		batch: props.batchName,
		stage: stage.value,
		...paging,
		live_class: classFilter.value?.liveClass ?? null,
		attendance: classFilter.value?.attendance ?? null,
		...(phoneWaiting.value && { phone: 'waiting' as const }),
	}),
	filters: [classFilter, phoneWaiting],
	onRemoved: (done) => {
		reportRemoved(done)
		emit('removed')
	},
})

const filterLabel = computed<string | null>(() => {
	if (phoneWaiting.value) return __('Phones waiting')
	if (classFilter.value)
		return (
			classFilter.value.attendance === 'missed'
				? __('Missed {0}')
				: __('Attended {0}')
		).format(classFilter.value.label)
	return stage.value ? BATCH_FILTER_LABELS[stage.value]() : null
})

const clearFilter = (): void => {
	stage.value = null
	classFilter.value = null
	phoneWaiting.value = false
}

const asStudent = (row: ListRowData): BatchStudentRow => row as BatchStudentRow

const columns = computed<ListColumn[]>(() => [
	{ label: __('Student'), key: 'member_name', width: 'minmax(0, 2fr)' },
	{ label: __('Progress'), key: 'progress', width: 'minmax(0, 0.8fr)' },
	{ label: __('Attendance'), key: 'attendance', width: 'minmax(0, 0.8fr)' },
	...(phones.value
		? [{ label: __('Phone'), key: 'phone', width: 'minmax(0, 0.8fr)' }]
		: []),
	{
		label: __('Last active'),
		key: 'last_active',
		width: 'minmax(0, 1fr)',
		hideOnMobile: true,
	},
	{ label: '', key: 'actions', width: '3rem', kind: 'actions' },
])

const listOptions = computed<ListViewOptions>(() => ({
	selectable: can('LMS Batch Enrollment', 'delete'),
	showTooltip: false,
	selectionText: (count: number) =>
		count === 1
			? __('1 student selected')
			: __('{0} students selected').format(String(count)),
	onRowClick: (row: ListRowData) => emit('viewProgress', asStudent(row)),
}))

const { sendReminder } = useStudentReminder(
	'lms.lms.dashboard.batch.send_batch_reminder'
)

const rowActions = (student: BatchStudentRow): DropdownOption[] => [
	{
		label: __('View progress'),
		icon: 'lucide-list-checks',
		onClick: () => emit('viewProgress', student),
	},
	{
		label: __('View certificate'),
		icon: 'lucide-award',
		condition: () => Boolean(student.certificate),
		onClick: () => openExternal(certificateUrl(student.certificate!)),
	},
	{
		label: __('Phone for attendance'),
		icon: 'lucide-smartphone',
		condition: () => Boolean(phones.value?.[student.enrollment]),
		onClick: () => {
			phoneStudent.value = student
			showPhone.value = true
		},
	},
	{
		label: __('Send reminder'),
		icon: 'lucide-send',
		condition: () => !student.certificate,
		onClick: () =>
			sendReminder({ batch: props.batchName, enrollment: student.enrollment }),
	},
	{
		label: __('Remove from batch'),
		icon: 'lucide-user-minus',
		theme: 'red',
		condition: () => can('LMS Batch Enrollment', 'delete'),
		onClick: () => confirmRemove([student]),
	},
]

const removeTitle = computed<string>(() => {
	const [first, ...others] = pending.value
	if (others.length)
		return __('Remove {0} students from the batch?').format(
			String(pending.value.length)
		)
	return __('Remove {0} from the batch?').format(first?.member_name ?? '')
})

const removeMessage = computed<string>(() =>
	__(
		'They lose access to the batch, its live classes and announcements. Their course enrollments, progress and payment records are kept.'
	)
)

const reportRemoved = (done: BatchStudentRow[]): void => {
	if (done.length === 1)
		toast.success(__('{0} removed from the batch').format(done[0]!.member_name))
	else if (done.length)
		toast.success(
			__('{0} students removed from the batch').format(String(done.length))
		)
}
</script>
