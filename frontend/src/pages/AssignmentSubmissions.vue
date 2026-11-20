<template>
	<SubmissionsPage :config="config" :can-delete="canDelete">
		<template #actions>
			<Dropdown v-if="assignment" :options="downloadOptions">
				<Button :label="__('Download')">
					<template #prefix>
						<span class="lucide-download size-4" aria-hidden="true" />
					</template>
				</Button>
			</Dropdown>
		</template>
		<template #cell="{ column, value }">
			<Badge
				v-if="column.key === 'status'"
				:theme="statusTheme(value as string)"
			>
				{{ __(value) }}
			</Badge>
			<div v-else>{{ value }}</div>
		</template>
	</SubmissionsPage>
</template>

<script setup lang="ts">
import { Badge, Button, Dropdown } from 'frappe-ui'
import type { BadgeProps } from 'frappe-ui'
import { computed, inject, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SubmissionsPage from '@/components/Submissions/SubmissionsPage.vue'
import type { ListRow, SessionUser, SubmissionsConfig } from '@/types'
import { serverTime } from '@/utils/dayjs'

const user = inject<SessionUser>('$user')!
const router = useRouter()
const route = useRoute()

// SubmissionsPage keeps its filters in the URL; a download needs one assignment.
const assignment = computed(() =>
	typeof route.query.assignment === 'string' ? route.query.assignment : ''
)

const download = (fmt: 'zip' | 'zst') => {
	const params = new URLSearchParams({ assignment: assignment.value, fmt })
	window.location.href = `/api/method/lms.lms.submission_archive.download_submissions?${params}`
}

const downloadOptions = [
	{ label: __('Download as ZIP'), onClick: () => download('zip') },
	{ label: __('Download as ZST'), onClick: () => download('zst') },
]

onMounted(() => {
	if (
		!user.data?.is_instructor &&
		!user.data?.is_moderator &&
		!user.data?.is_evaluator
	) {
		router.push({ name: 'Courses' })
		return
	}
})

// Course Creators (is_instructor) can read LMS Assignment Submission but not
// delete it, and DocPerm is the only gate.
const canDelete = computed<boolean>(() => Boolean(user.data?.is_moderator))

const statusTheme = (status: string): BadgeProps['theme'] => {
	if (status === 'Pass') return 'green'
	if (status === 'Not Graded') return 'blue'
	return 'red'
}

const config: SubmissionsConfig = {
	doctype: 'LMS Assignment Submission',
	fields: [
		'name',
		'assignment',
		'assignment_title',
		'member_name',
		'creation',
		'status',
	],
	orderBy: 'creation desc',
	columns: [
		{ label: __('Member'), key: 'member_name', width: 1, icon: 'lucide-user' },
		{
			label: __('Assignment'),
			key: 'assignment_title',
			width: 2,
			icon: 'lucide-clipboard-list',
		},
		{
			label: __('Submitted'),
			key: 'creation',
			width: 1,
			align: 'left',
			icon: 'lucide-clock',
		},
		{
			label: __('Status'),
			key: 'status',
			width: 1,
			align: 'left',
			icon: 'lucide-check-circle',
		},
	],
	filters: [
		{
			key: 'assignment',
			doctype: 'LMS Assignment',
			placeholder: __('Filter by Assignment'),
		},
		{ key: 'member', doctype: 'User', placeholder: __('Filter by Member') },
		{
			key: 'status',
			placeholder: __('Filter by Status'),
			options: [
				{ label: '', value: '' },
				{ label: __('Pass'), value: 'Pass' },
				{ label: __('Fail'), value: 'Fail' },
				{ label: __('Not Graded'), value: 'Not Graded' },
			],
		},
	],
	getRowRoute: (row: ListRow) => ({
		name: 'AssignmentSubmission',
		params: {
			assignmentID: String(row.assignment),
			submissionName: String(row.name),
		},
	}),
	parentCrumb: { label: __('Assignments'), route: { name: 'Assignments' } },
	scopeCrumb: {
		filterKey: 'assignment',
		doctype: 'LMS Assignment',
		titleField: 'title',
		route: (value: string) => ({
			name: 'AssignmentForm',
			params: { assignmentID: value },
		}),
	},
	title: __('Submissions'),
	pageTitle: __('Assignment Submissions'),
	emptyName: __('Assignment Submissions'),
	emptyIcon: 'lucide-pencil',
	emptyTitle: __('No assignment submissions yet'),
	emptyDescription: __(
		'Work that learners hand in for your assignments shows up here, ready for you to grade.'
	),
	transform: (rows: ListRow[]) =>
		rows.map((row) => ({
			...row,
			creation: serverTime(row.creation as string).fromNow(),
		})),
}
</script>
