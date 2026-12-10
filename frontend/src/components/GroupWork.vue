<template>
	<div class="space-y-3 p-3.5" data-testid="group-work">
		<p v-if="work.data && !work.data.group" class="text-p-sm text-ink-gray-7">
			{{ __("You haven't been put in a group yet. Ask your instructor.") }}
		</p>
		<template v-else-if="work.data">
			<Alert v-if="scheduleBlocked" theme="amber" :title="scheduleMessage" />
			<div class="text-sm text-ink-gray-7">
				{{ __('Group {0}').format(work.data.group) }} ·
				{{
					work.data.is_captain
						? __('You are its captain: you submit its work.')
						: __('Captain: {0}. Only they can submit the work.').format(
								work.data.captain_name,
							)
				}}
			</div>
			<AssignmentKitPanel
				v-if="isKit"
				:assignment="assignmentID"
				:closed="scheduleBlockReason === 'ended'"
				:schedule="assignment"
				:submission="work.data.submission || 'new'"
				:results-held="!work.data.result"
			/>
			<template v-if="!isKit">
				<div v-if="isFile" class="space-y-2">
					<a
						v-if="attachment"
						:href="safeUrl(attachment)"
						v-external
						class="flex h-9 items-center gap-x-2 rounded-4 border border-outline-gray-2 px-2.5 text-base text-ink-gray-8 !no-underline"
					>
						<span class="lucide-file-text size-4 shrink-0 text-ink-gray-6" />
						<span class="truncate">{{ attachment.split('/').pop() }}</span>
					</a>
					<AssignmentPdfReview
						v-if="attachment && assignment.type == 'PDF'"
						:key="attachment"
						:file="attachment"
						:resource="annotations"
						:can-grade="false"
						:hide-annotations="!work.data.result"
					/>
					<FileUploader
						v-if="canEdit"
						:fileTypes="fileTypes"
						:private="true"
						@success="
							(file: { file_url: string }) => (attachment = file.file_url)
						"
					>
						<template
							#default="{ uploading, progress, openFileSelector, error }"
						>
							<Button
								variant="outline"
								size="sm"
								:loading="uploading"
								@click="openFileSelector"
							>
								{{
									uploading
										? __('Uploading {0}%').format(progress)
										: attachment
											? __('Upload a new file')
											: __('Upload File')
								}}
							</Button>
							<ErrorMessage :message="error ?? undefined" class="mt-2" />
						</template>
					</FileUploader>
				</div>
				<FormControl
					v-else-if="assignment.type == 'URL'"
					v-model="answer"
					type="text"
					placeholder="https://"
					:label="__('URL')"
					:disabled="!canEdit"
				/>
				<RichTextEditor
					v-else-if="canEdit"
					:content="answer"
					@change="(val: string) => (answer = val)"
					:editable="true"
					:fixedMenu="true"
					:uploadArgs="{ private: true }"
					minHeight="7rem"
				/>
				<div
					v-else-if="answer"
					v-safe-html:rich="answer"
					data-testid="group-answer"
					class="prose prose-sm max-w-none rounded-6 border border-outline-gray-2 p-3"
				/>
			</template>

			<div class="space-y-1.5">
				<div class="text-sm text-ink-gray-6">{{ __('Contributions') }}</div>
				<p
					v-if="isKit && work.data.is_captain"
					class="text-p-sm text-ink-gray-6"
				>
					{{
						__(
							'Write them in contribution.csv in the kit folder; submit.py sends it with your work.',
						)
					}}
				</p>
				<div
					v-for="member in work.data.members"
					:key="member.member"
					class="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)] items-start gap-2"
				>
					<div class="pt-1.5 text-sm text-ink-gray-8">
						{{ member.member_name }}
						<span v-if="member.roll_number" class="text-ink-gray-6"
							>({{ member.roll_number }})</span
						>
						<span v-if="member.captain" class="text-ink-gray-6"
							>· {{ __('Captain') }}</span
						>
					</div>
					<FormControl
						v-if="canEdit && !isKit"
						v-model="contributions[member.member]"
						type="textarea"
						:rows="2"
						:aria-label="__('Contribution of {0}').format(member.member_name)"
					/>
					<p
						v-else
						class="whitespace-pre-wrap pt-1.5 text-p-sm text-ink-gray-7"
					>
						{{ member.contribution || '—' }}
					</p>
				</div>
			</div>
			<p v-if="work.data.submitted_by" class="text-p-sm text-ink-gray-6">
				{{
					__('Last handed in by {0}, {1}').format(
						work.data.submitted_by,
						dayjs(work.data.submitted_on).format('D MMM, HH:mm'),
					)
				}}
			</p>
			<Button
				v-if="canEdit && !isKit"
				variant="solid"
				:loading="saving"
				:disabled="!complete"
				data-testid="group-submit"
				@click="submit"
			>
				{{ work.data.submission ? __('Resubmit') : __('Submit') }}
			</Button>

			<ResultHeldNotice v-if="work.data.graded && !work.data.result" />
			<div
				v-if="work.data.result"
				data-testid="group-result"
				class="space-y-2 rounded-6 border border-outline-gray-2 bg-surface-gray-1 p-3 text-sm"
			>
				<div class="text-ink-gray-9">
					{{ __(work.data.result.status) }} ·
					<template v-if="Number(work.data.max_individual_marks) > 0">
						{{
							__('Group {0} + individual {1} = {2} / {3}').format(
								displayMarks(work.data.result.group_marks),
								displayMarks(work.data.result.individual_marks),
								displayMarks(work.data.result.obtained_marks),
								displayMarks(work.data.result.max_marks),
							)
						}}
					</template>
					<template v-else>
						{{ displayMarks(work.data.result.obtained_marks) }} /
						{{ displayMarks(work.data.result.max_marks) }}
					</template>
				</div>
				<div v-if="work.data.result.group_comments">
					<div class="text-ink-gray-6">{{ __('Feedback to the group') }}</div>
					<div
						v-safe-html:rich="work.data.result.group_comments"
						class="text-p-base text-ink-gray-9"
					/>
				</div>
				<div v-if="work.data.result.comments">
					<div class="text-ink-gray-6">{{ __('Feedback to you') }}</div>
					<div
						v-safe-html:rich="work.data.result.comments"
						class="text-p-base text-ink-gray-9"
					/>
				</div>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
// Group work for a learner (spec-group-submissions.md, lms/lms/group_work.py): their
// group, its work and its members' contributions. Only the captain submits, here or,
// for an Assignment Kit, with submit.py; the others read. Mounted by one tag in
// Assignment.vue in place of the learner's own submission.
import {
	Alert,
	Button,
	call,
	createResource,
	ErrorMessage,
	FileUploader,
	FormControl,
	toast,
} from 'frappe-ui'
import { computed, defineAsyncComponent, reactive, ref, watch } from 'vue'
import AssignmentPdfReview from '@/components/AssignmentPdfReview.vue'
import ResultHeldNotice from '@/components/ResultHeldNotice.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import {
	useAssessmentSchedule,
	type ScheduledAssessment,
} from '@/composables/useAssessmentSchedule'
import { assignmentVideoExtensions } from '@/utils'
import { audioUploadExtensions } from '@/utils/audio'
import dayjs from '@/utils/dayjs'
import { displayMarks } from '@/utils/marks'
import { markLessonProgress } from '@/utils/markLessonProgress'
import { safeUrl } from '@/utils/safeUrl'

const AssignmentKitPanel = defineAsyncComponent(
	() => import('@/components/AssignmentKitPanel.vue'),
)

interface GroupMember {
	member: string
	member_name: string
	roll_number: string
	captain: boolean
	contribution: string
}
export interface GroupWorkData {
	group: string | null
	is_captain: boolean
	captain_name: string | null
	members: GroupMember[]
	submitted_by: string | null
	submitted_on: string | null
	answer: string | null
	attachment: string | null
	evaluator_annotations: string | null
	submission: string | null
	work_submission: string | null
	graded: boolean
	max_individual_marks: number
	result: {
		group_marks: number | null
		individual_marks: number | null
		group_comments: string | null
		comments: string | null
		status: string
		obtained_marks: number
		max_marks: number
	} | null
}

const props = defineProps<{
	assignmentID: string
	assignment: ScheduledAssessment & { type: string; question?: string }
}>()

// Assignment.vue lays a kit's archive out from this, as it does a learner's own.
const emit = defineEmits<{ work: [data: GroupWorkData] }>()

const answer = ref<string | null>(null)
const attachment = ref<string | null>(null)
const contributions = reactive<Record<string, string>>({})
const saving = ref(false)

const work = createResource<GroupWorkData>({
	url: 'lms.lms.group_work.get_group_work',
	makeParams: () => ({ assignment: props.assignmentID }),
	auto: true,
})
watch(
	() => work.data,
	(data) => {
		if (data) emit('work', data)
		if (!data?.group) return
		answer.value = data.answer
		attachment.value = data.attachment
		for (const m of data.members) contributions[m.member] = m.contribution
	},
)

const { scheduleBlocked, scheduleBlockReason, scheduleMessage } =
	useAssessmentSchedule(() => props.assignment, {
		opens: {
			today: __('This assignment opens today at {0}.'),
			tomorrow: __('This assignment opens tomorrow at {0}.'),
			later: __('This assignment opens on {0} at {1}.'),
		},
		ended: __('This assignment closed on {0} at {1}.'),
	})

const isKit = computed(() => props.assignment.type == 'Assignment Kit')
const isFile = computed(() =>
	['PDF', 'Image', 'Document', 'Audio', 'Video'].includes(
		props.assignment.type,
	),
)
const canEdit = computed(
	() => !!work.data?.is_captain && !scheduleBlocked.value && !work.data.graded,
)
const complete = computed(() =>
	(work.data?.members ?? []).every((m) => contributions[m.member]?.trim()),
)
// The annotations the grader left, read-only, as AssignmentPdfReview reads them.
const annotations = computed(
	() =>
		({
			doc: { evaluator_annotations: work.data?.evaluator_annotations },
		}) as never,
)

const fileTypes = computed(() => {
	const type = props.assignment.type
	if (type == 'Image')
		return ['.png', '.jpg', '.jpeg', 'image/png', 'image/jpeg']
	if (type == 'Document') return ['.doc', '.docx', '.odt']
	if (type == 'PDF') return ['.pdf']
	if (type == 'Audio') return audioUploadExtensions.map((e) => `.${e}`)
	if (type == 'Video')
		return assignmentVideoExtensions.map((e: string) => `.${e}`)
	return undefined
})

async function submit() {
	saving.value = true
	try {
		await call('lms.lms.group_work.submit_group_work', {
			assignment: props.assignmentID,
			contributions,
			answer: isFile.value ? null : answer.value,
			attachment: isFile.value ? attachment.value : null,
		})
		toast.success(__('Assignment submitted successfully'))
		markLessonProgress()
		work.reload()
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message)
	} finally {
		saving.value = false
	}
}
</script>
