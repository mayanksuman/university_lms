<template>
	<div v-if="group.data" class="space-y-4 pt-2" data-testid="group-grading">
		<div class="text-sm-semibold text-ink-gray-9">
			{{ __('Grading group {0}').format(group.data.group_name) }}
		</div>
		<AssignedEvaluatorLabel :name="lock.assignedEvaluatorName" />
		<GradingLockNotice
			:graderName="lock.graderName ?? null"
			:opensOn="lock.opensOn ?? null"
		/>
		<RubricGrading
			v-if="rubric"
			:assignment="groupAssignment"
			:submission="rubricSubmission"
			:resource="group"
			:locked="lock.locked"
			:opensOn="lock.opensOn"
		/>
		<FormControl
			v-else
			v-model="form.group_marks"
			type="number"
			min="0"
			step="0.01"
			:max="group.data.manual_max"
			:label="
				mixed
					? __('Group marks, manual part (out of {0})').format(
							group.data.manual_max,
						)
					: __('Group marks (out of {0})').format(group.data.manual_max)
			"
			:description="
				group.data.group_total != null && mixed
					? __('With the tests: {0} of {1}').format(
							group.data.group_total,
							group.data.max_group_marks,
						)
					: ''
			"
			:disabled="locked"
			data-testid="group-marks"
		/>

		<div class="space-y-2">
			<div class="text-sm text-ink-gray-6">
				{{
					individual
						? __(
								'Members: contribution, individual marks (out of {0}) and feedback',
							).format(group.data.max_individual_marks)
						: __('Members and contributions')
				}}
			</div>
			<div
				v-for="member in group.data.members"
				:key="member.member"
				class="space-y-1.5 rounded-6 border border-outline-gray-2 p-2.5"
			>
				<div class="flex items-center gap-2 text-sm text-ink-gray-9">
					{{ member.member_name }}
					<span v-if="member.captain" class="text-ink-gray-6"
						>· {{ __('Captain') }}</span
					>
					<Badge
						size="sm"
						:theme="
							member.status == 'Pass'
								? 'green'
								: member.status == 'Fail'
									? 'red'
									: 'blue'
						"
						class="ms-auto"
					>
						{{ __(member.status) }}
					</Badge>
				</div>
				<p class="whitespace-pre-wrap text-p-sm text-ink-gray-7">
					{{ member.contribution || '—' }}
				</p>
				<FormControl
					v-if="individual"
					v-model="form.members[member.member].individual_marks"
					type="number"
					min="0"
					step="0.01"
					:max="group.data.max_individual_marks"
					:aria-label="__('Individual marks of {0}').format(member.member_name)"
					:placeholder="__('Individual marks')"
					:disabled="locked"
				/>
				<FormControl
					v-model="form.members[member.member].comments"
					type="textarea"
					:rows="2"
					:placeholder="__('Feedback to {0}').format(member.member_name)"
					:disabled="lock.locked"
				/>
			</div>
		</div>

		<div>
			<div class="mb-1.5 text-sm text-ink-gray-6">
				{{ __('Feedback to the group') }}
			</div>
			<RichTextEditor
				:content="form.group_comments"
				@change="(val: string) => (form.group_comments = val)"
				:editable="!lock.locked"
				:fixedMenu="true"
				minHeight="5rem"
			/>
		</div>
		<div
			class="sticky bottom-0 flex items-center gap-2 border-t border-outline-gray-1 bg-surface-base py-3"
		>
			<Button
				variant="solid"
				:loading="saving"
				:disabled="lock.locked"
				@click="save"
			>
				{{ __('Save') }}
			</Button>
			<Button
				v-if="graded"
				variant="subtle"
				:disabled="saving || lock.locked"
				@click="clear"
			>
				{{ __('Clear evaluation') }}
			</Button>
			<NextUngradedButton
				class="ms-auto"
				:assignment-i-d="assignmentID"
				:submission="submission"
				:dirty="false"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
// Grading group work (lms/lms/group_work.py): the group's marks, by marks or rubric,
// once for everyone; each member's individual marks and feedback beside what the
// group declared they did; feedback to the group. A group-mate's submission opens
// the group's (the one holding its work). Mounted by one tag in Assignment.vue in
// place of the grading panel.
import {
	Badge,
	Button,
	call,
	createResource,
	FormControl,
	toast,
} from 'frappe-ui'
import { computed, reactive, ref } from 'vue'
import AssignedEvaluatorLabel from '@/components/AssignedEvaluatorLabel.vue'
import GradingLockNotice from '@/components/GradingLockNotice.vue'
import NextUngradedButton from '@/components/NextUngradedButton.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import RubricGrading from '@/components/RubricGrading.vue'
import router from '@/router'
import { activeRubric } from '@/utils/rubric'

interface GroupGradingData {
	name: string
	group_name: string
	submission: string | null
	group_marks: number | null
	group_total: number | null
	group_rubric_scores: string | null
	group_comments: string | null
	max_group_marks: number
	manual_max: number
	max_individual_marks: number
	members: {
		member: string
		member_name: string
		captain: boolean
		contribution: string
		individual_marks: number | null
		comments: string
		status: string
	}[]
}

const props = defineProps<{
	assignmentID: string
	submission: string
	assignment: Record<string, any>
	lock: {
		locked: boolean
		graderName?: string | null
		opensOn?: string | null
		assignedEvaluatorName?: string | null
	}
}>()

const saving = ref(false)
const form = reactive({
	group_marks: '' as string | number,
	group_comments: '' as string,
	members: {} as Record<
		string,
		{ individual_marks: string | number; comments: string }
	>,
})

const group = createResource<GroupGradingData>({
	url: 'lms.lms.group_work.get_group_grading',
	makeParams: () => ({ submission: props.submission }),
	auto: true,
	onSuccess(data: GroupGradingData) {
		if (data.submission && data.submission !== props.submission) {
			router.replace({
				name: 'AssignmentSubmission',
				params: {
					assignmentID: props.assignmentID,
					submissionName: data.submission,
				},
			})
			return
		}
		form.group_marks = data.group_marks ?? ''
		form.group_comments = data.group_comments || ''
		for (const m of data.members) {
			form.members[m.member] = {
				individual_marks: m.individual_marks ?? '',
				comments: m.comments,
			}
		}
	},
})

const locked = computed(() => props.lock.locked || !!props.lock.opensOn)
const mixed = computed(
	() =>
		props.assignment.type == 'Assignment Kit' &&
		props.assignment.grading_method == 'Manual + Automatic',
)
const individual = computed(() => Number(group.data?.max_individual_marks) > 0)
const graded = computed(() =>
	(group.data?.members ?? []).some((m) => m.status != 'Not Graded'),
)
// The rubric grades the group marks.
const groupAssignment = computed(() => ({
	...props.assignment,
	max_marks: props.assignment.max_group_marks,
}))
const rubric = computed(() => activeRubric(groupAssignment.value))
const rubricSubmission = computed(() => ({
	name: props.submission,
	status: group.data?.group_rubric_scores ? 'Pass' : 'Not Graded',
	rubric_scores: group.data?.group_rubric_scores,
}))

async function save() {
	saving.value = true
	try {
		await call('lms.lms.group_work.grade_group', {
			submission: props.submission,
			group_marks: rubric.value ? null : form.group_marks,
			group_comments: form.group_comments,
			members: Object.entries(form.members).map(([member, row]) => ({
				member,
				individual_marks: individual.value ? row.individual_marks : null,
				comments: row.comments,
			})),
		})
		await group.reload()
		toast.success(__('Changes saved successfully'))
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message)
	} finally {
		saving.value = false
	}
}

async function clear() {
	saving.value = true
	try {
		await call('lms.lms.group_work.clear_group_grading', {
			submission: props.submission,
		})
		await group.reload()
		toast.success(__('Grade withdrawn'))
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message)
	} finally {
		saving.value = false
	}
}
</script>
