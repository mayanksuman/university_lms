<template>
	<div v-if="group" class="space-y-4" data-testid="group-grading">
		<div class="text-sm text-ink-gray-8">
			{{ __('Group {0}').format(group.group_name) }}
		</div>
		<RubricGrading
			v-if="rubric"
			:rubric="rubric"
			:submission="marks"
			:assignment="{ max_marks: group.manual_max }"
			:disabled="locked || waiting"
		/>
		<FormControl
			v-else
			v-model="marks.obtained_marks"
			type="number"
			min="0"
			step="any"
			:max="group.manual_max"
			:label="__('Group marks out of {0}').format(group.manual_max)"
			:description="group.is_mixed ? __('The tests give the rest.') : undefined"
			:disabled="locked || waiting"
			data-testid="group-marks"
		/>
		<p v-if="group.is_mixed && group.group_total !== null" class="text-p-sm">
			{{
				__('With the tests: {0} of {1}').format(
					group.group_total,
					group.max_group_marks
				)
			}}
		</p>
		<div
			v-for="member in members"
			:key="member.key"
			class="space-y-1.5 rounded-6 border border-outline-gray-2 p-2.5"
		>
			<div class="flex items-center gap-x-2 text-sm text-ink-gray-9">
				{{ member.member_name }}
				<span v-if="member.captain" class="text-ink-gray-6">
					{{ __('Captain') }}
				</span>
				<Badge class="ms-auto" size="sm">{{ __(member.status) }}</Badge>
			</div>
			<p class="whitespace-pre-wrap text-p-sm text-ink-gray-7">
				{{ member.contribution || '—' }}
			</p>
			<FormControl
				v-if="group.max_individual_marks"
				v-model="member.individual_marks"
				type="number"
				min="0"
				step="any"
				:max="group.max_individual_marks"
				:label="
					__('Individual marks out of {0}').format(group.max_individual_marks)
				"
				:disabled="locked || waiting"
			/>
			<FormControl
				v-model="member.comments"
				type="textarea"
				:rows="2"
				:label="__('Comments')"
				:disabled="locked"
			/>
		</div>
		<div>
			<InputLabel
				:id="feedbackId"
				:label="__('Feedback to the group')"
				class="mb-1.5"
			/>
			<RichTextEditor
				:ariaLabelledby="feedbackId"
				:content="feedback"
				:editable="!locked"
				:fixedMenu="true"
				minHeight="5rem"
				@change="(value: string) => (feedback = value)"
			/>
		</div>
		<NextUngradedButton
			:assignment-i-d="assignmentID"
			:submission="submission"
			:dirty="toSend() !== saved"
		/>
	</div>
</template>

<script setup lang="ts">
// Fork: grades a group as a whole (lms/lms/group_work/marks.py): its marks, and each member's
// own beside what the group says they did. Assignment.vue's Save button calls `save`.
import { Badge, FormControl } from 'frappe-ui'
import { InputLabel } from 'frappe-ui/experimental'
import { computed, reactive, ref, useId, watch } from 'vue'
import NextUngradedButton from '@/components/NextUngradedButton.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import RubricGrading from '@/components/RubricGrading.vue'
import { useFrappe, useFrappeGetCall } from '@/data'
import router from '@/router'
import type { Rubric } from '@/utils/rubric'

interface Member {
	key: string
	member_name: string
	captain: boolean
	contribution: string
	individual_marks: number | string | null
	comments: string
	status: string
}
interface Group {
	group_name: string
	submission: string
	group_marks: number | null
	group_total: number | null
	group_rubric_scores: string | null
	group_comments: string
	max_group_marks: number
	manual_max: number
	is_mixed: boolean
	max_individual_marks: number
	members: Member[]
}

const props = defineProps<{
	assignmentID: string
	submission: { name: string; status: string }
	rubric: Rubric | null
	/** Graded by someone else. */
	locked: boolean
	/** Learners can still change their work: no marks yet. */
	waiting: boolean
}>()

const API = 'lms.lms.group_work.marks'
const feedbackId = useId()
const { call } = useFrappe()

// The shape RubricGrading edits in place.
const marks = reactive({
	status: 'Not Graded',
	obtained_marks: undefined as number | undefined,
	rubric_scores: null as string | null,
})
const members = ref<Member[]>([])
const feedback = ref('')
const saved = ref('')

const toSend = () =>
	JSON.stringify({
		// An emptied field gives ''; the server takes a number or nothing.
		group_marks:
			String(marks.obtained_marks ?? '') === '' ? null : marks.obtained_marks,
		rubric_scores: marks.rubric_scores,
		group_comments: feedback.value,
		members: members.value.map(({ key, individual_marks, comments }) => ({
			key,
			individual_marks,
			comments,
		})),
	})

const fill = (now: Group) => {
	marks.obtained_marks = now.group_marks ?? undefined
	marks.rubric_scores = now.group_rubric_scores
	members.value = now.members.map((member) => ({ ...member }))
	feedback.value = now.group_comments
	saved.value = toSend()
}

const answer = useFrappeGetCall<{ message: Group }>(
	`${API}.get_group_grading`,
	() => ({ submission: props.submission.name })
)
const group = computed(() => answer.data.value?.message)
watch(
	group,
	(now) => {
		if (!now) return
		// A group-mate's submission: the files and tests are on the one that holds the work.
		if (now.submission !== props.submission.name)
			router.replace({
				name: 'AssignmentSubmission',
				params: {
					assignmentID: props.assignmentID,
					submissionName: now.submission,
				},
			})
		// Read again meanwhile: what the grader is writing stays.
		else if (toSend() === saved.value || !saved.value) fill(now)
	},
	{ immediate: true }
)

const save = async (): Promise<void> => {
	const { message } = await call.post<{ message: Group }>(
		`${API}.grade_group`,
		{ submission: props.submission.name, ...JSON.parse(toSend()) }
	)
	fill(message)
	await answer.mutate()
}
defineExpose({ save })
</script>
