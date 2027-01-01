<template>
	<LoadError
		v-if="loadError"
		:error="loadError"
		:compact="embedded"
		@retry="reload"
	/>
	<div v-else-if="assignmentDoc" ref="root" :class="rootClass">
		<div v-if="showTitle" class="mb-4 text-lg-semibold text-ink-gray-9">
			<div v-if="currentSubmission === 'new'">
				{{ __('Submission by {0}').format(user.data?.full_name ?? '') }}
			</div>
			<div v-else>
				{{ __('Submission by {0}').format(submissionDoc?.member_name ?? '') }}
			</div>
		</div>
		<AssessmentCard>
			<AssessmentCardHeader
				icon="lucide-notebook-pen"
				:title="__('Assignment')"
				:subtitle="assignmentDoc.title"
			>
				<ShortcutTooltip
					v-if="
						(canModifyAssignment || canGradeSubmission) &&
						(!scheduleBlocked || canGradeSubmission) &&
						(!isKit || canGradeSubmission)
					"
					:label="saveLabel"
					combo="Mod+S"
				>
					<Button
						variant="solid"
						size="sm"
						:loading="isSubmitting"
						:disabled="scheduleBlocked && !canGradeSubmission"
						@click="submitAssignment()"
					>
						{{ saveLabel }}
					</Button>
				</ShortcutTooltip>
			</AssessmentCardHeader>

			<div
				class="grid grid-cols-1 @2xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]"
				:class="reviewColumns"
				:style="{ '--grading-w': `${gradingWidth * 100}vw` }"
			>
				<ArchiveReview
					v-if="isArchiveReview && submissionDoc"
					v-model:grading-open="isGradingOpen"
					:submission="submissionDoc"
					:assignment="assignmentDoc"
					:can-grade="canGradeSubmission && !isGradeLocked"
				/>
				<div
					v-else
					class="min-w-0 space-y-2 border-b border-outline-gray-1 p-3.5 md:border-b-0 md:border-e"
				>
					<div class="text-sm text-ink-gray-6">{{ __('Brief') }}</div>
					<div
						v-safe-html:rich="assignmentDoc.question"
						class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal"
					></div>
					<AssignmentReferenceFiles
						v-if="!isKit"
						:modelValue="assignmentDoc.reference_files"
					/>
					<RubricPreview :assignment="assignmentDoc" />
				</div>

				<div
					v-show="!isArchiveReview || isGradingOpen"
					data-testid="submission-column"
					class="relative flex min-w-0 flex-col"
				>
					<PaneResizer
						v-if="isArchiveReview"
						v-model="gradingWidth"
						grows="left"
						:label="__('Resize grading')"
					/>
					<div
						class="flex h-11 shrink-0 items-center justify-between gap-x-2 border-b border-outline-gray-1 bg-surface-gray-1 px-3.5"
					>
						<span class="text-sm text-ink-gray-7">{{ __('Submission') }}</span>
						<Badge v-if="isDirty" theme="amber" size="sm">
							{{ __('Not Saved') }}
						</Badge>
						<Badge
							v-else-if="submissionDoc?.status && !submissionDoc.manual_part"
							:theme="statusTheme"
							size="sm"
						>
							{{ __(submissionDoc?.status) }}
						</Badge>
					</div>

					<div class="space-y-3 p-3.5">
						<Alert
							v-if="scheduleBlocked"
							theme="amber"
							:title="scheduleMessage"
						/>
						<GroupWork
							v-if="assignmentDoc.group_work && !canGradeSubmission"
							ref="groupWork"
							v-model:contributions="contributions"
							v-model:captain="isCaptain"
							:assignment="assignmentID"
							:is-kit="isKit"
							:editable="canModifyAssignment && !isKit"
						/>
						<AssignmentKitPanel
							v-if="isKit && !canGradeSubmission"
							:captain-only="isGroupMate"
							:assignment="assignmentID"
							:closed="
								scheduleBlocked ||
								(currentSubmission != 'new' && !isOwnSubmission)
							"
							:submission="currentSubmission"
						/>
						<p
							v-if="isFileClosed"
							data-testid="submission-closed"
							class="text-p-sm text-ink-gray-6"
						>
							{{
								__(
									'Your batch has ended, so your submitted files are no longer available.'
								)
							}}
						</p>
						<template v-else-if="showUploader()">
							<template v-if="attachment">
								<div
									data-testid="assignment-attachment"
									class="flex h-9 items-center gap-x-2 rounded-4 border border-outline-gray-2 px-2.5"
								>
									<span
										class="lucide-file-text size-4 shrink-0 text-ink-gray-6"
									/>
									<a
										:href="safeUrl(attachment)"
										v-external
										class="min-w-0 flex-1 truncate text-base text-ink-gray-8 !no-underline"
									>
										{{ attachment.split('/').pop() }}
									</a>
									<Button
										v-if="canModifyAssignment"
										variant="ghost"
										size="sm"
										:aria-label="__('Remove submission')"
										@click="removeSubmission()"
									>
										<template #icon>
											<span class="lucide-x size-4" />
										</template>
									</Button>
								</div>
								<!-- An evaluator listens here instead of downloading the file. -->
								<AudioBlock
									v-if="assignmentDoc.type == 'Audio'"
									:key="attachment"
									data-testid="assignment-audio"
									:file="attachment"
								/>
							</template>
							<AssignmentUploadPrompt
								v-else-if="canModifyAssignment"
								:type="assignmentDoc.type"
							>
								<ChunkedFileUploader
									:fileTypes="getType()"
									:private="true"
									:validateFile="
										(file) =>
											validateFile(
												file,
												false,
												assignmentDoc?.type === 'Video'
													? 'assignment-video'
													: (assignmentDoc?.type ?? '').toLowerCase()
											)
									"
									@success="(file) => saveSubmission(file)"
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
													: __('Upload File')
											}}
										</Button>
										<ErrorMessage :message="error ?? undefined" class="mt-2" />
									</template>
								</ChunkedFileUploader>
							</AssignmentUploadPrompt>
						</template>
						<div
							v-else-if="
								assignmentDoc.type == 'URL' && (!scheduleBlocked || answer)
							"
						>
							<FormControl
								v-model="answer"
								type="text"
								placeholder="https://"
								:label="__('Enter a URL')"
								:disabled="!canModifyAssignment"
							/>
						</div>
						<div v-else-if="(!scheduleBlocked || answer) && !isKit">
							<InputLabel
								:id="answerLabelId"
								:label="__('Write your answer here')"
								class="mb-1.5"
							/>
							<RichTextEditor
								:ariaLabelledby="answerLabelId"
								:content="answer"
								@change="(val) => (answer = val)"
								:editable="canModifyAssignment"
								:fixedMenu="true"
								:uploadArgs="{
									private: true,
								}"
								minHeight="7rem"
							/>
						</div>
						<AssignmentPdfReview
							v-if="
								attachment &&
								submissionDoc &&
								assignmentDoc.type == 'PDF' &&
								!isFileClosed
							"
							:key="attachment"
							:file="attachment"
							:submission="submissionDoc"
							:can-grade="canGradeSubmission && !isGradeLocked"
						/>

						<div
							v-if="
								currentSubmission != 'new' &&
								!['Pass', 'Fail', 'Awaiting results'].includes(
									submissionDoc?.status ?? ''
								) &&
								isOwnSubmission &&
								!isGroupMate
							"
							class="flex items-start gap-x-2"
						>
							<span
								class="lucide-circle-help mt-0.5 size-3.5 shrink-0 text-ink-gray-5"
							/>
							<p class="text-p-sm text-ink-gray-6">
								{{ __("You've successfully submitted the assignment.") }}
								{{
									__(
										"Once the moderator grades your submission, you'll find the details here."
									)
								}}
								{{
									__('Feel free to make edits to your submission if needed.')
								}}
							</p>
						</div>

						<div
							v-if="
								isOwnSubmission &&
								!canGradeSubmission &&
								submissionDoc?.comments
							"
							class="space-y-2 rounded-6 border border-outline-gray-2 bg-surface-gray-1 p-3"
						>
							<div class="text-sm text-ink-gray-6">
								{{ __('Comments by Evaluator') }}
							</div>
							<div
								class="text-p-base text-ink-gray-9"
								v-safe-html:rich="submissionDoc.comments"
							></div>
						</div>

						<ResultHeldNotice
							v-if="submissionDoc?.status == 'Awaiting results'"
						/>
						<SubmissionMarks
							v-if="!canGradeSubmission"
							:submission="submissionDoc"
						/>

						<GradedRubric
							v-if="!canGradeSubmission"
							:submission="submissionDoc"
						/>

						<div v-if="canGradeSubmission" class="space-y-4 pt-2">
							<div class="text-sm-semibold text-ink-gray-9">
								{{ __('Grading') }}
							</div>
							<GradingLockNotice
								v-if="submissionDoc"
								v-model:locked="isGradeLocked"
								v-model:waiting="isGradeWaiting"
								:submission="submissionDoc"
							/>
							<AssignmentKitReviewNotes
								v-if="submissionDoc && isKit"
								:submission="submissionDoc"
							/>
							<GroupGrading
								v-if="submissionDoc && assignmentDoc.group_work"
								ref="groupGrading"
								:assignment-i-d="assignmentID"
								:submission="submissionDoc"
								:rubric="rubric"
								:locked="isGradeLocked"
								:waiting="isGradeWaiting"
							/>
							<RubricGrading
								v-else-if="submissionDoc && rubric"
								:rubric="rubric"
								:submission="submissionDoc"
								:assignment="gradedAssignment"
								:disabled="isGradeLocked || isGradeWaiting"
							/>
							<AssignmentMarksInput
								v-else-if="submissionDoc && assignmentDoc.max_marks"
								:submission="submissionDoc"
								:assignment="gradedAssignment"
								:disabled="isGradeLocked || isGradeWaiting"
							/>
							<FormControl
								v-else-if="submissionDoc"
								v-model="submissionDoc.status"
								:label="__('Grade')"
								type="select"
								:options="submissionStatusOptions"
								:disabled="isGradeLocked || isGradeWaiting"
							/>
							<div v-if="!assignmentDoc.group_work">
								<InputLabel
									:id="commentsLabelId"
									:label="__('Comments')"
									class="mb-1.5"
								/>
								<RichTextEditor
									:ariaLabelledby="commentsLabelId"
									:content="comments"
									@change="
										(val) => {
											comments = val
											isDirty = true
										}
									"
									:editable="!isGradeLocked"
									:fixedMenu="true"
									:uploadArgs="{
										private: true,
									}"
									minHeight="7rem"
								/>
							</div>
							<NextUngradedButton
								v-if="submissionDoc && !assignmentDoc.group_work"
								:assignment-i-d="assignmentID"
								:submission="submissionDoc"
								:dirty="isDirty"
							/>
						</div>
					</div>
				</div>
			</div>
		</AssessmentCard>
	</div>
	<AssessmentCard
		v-else-if="assignment.isValidating"
		aria-busy="true"
		data-testid="assignment-skeleton"
	>
		<AssessmentCardHeader icon="lucide-notebook-pen" :title="__('Assignment')">
			<Skeleton class="h-7 w-16 rounded-4" />
		</AssessmentCardHeader>
		<div
			class="grid grid-cols-1 @2xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]"
		>
			<div
				class="space-y-2.5 border-b border-outline-gray-1 p-3.5 md:border-b-0 md:border-e"
			>
				<Skeleton class="h-4 w-12 rounded-4" />
				<Skeleton class="h-4 w-full rounded-4" />
				<Skeleton class="h-4 w-11/12 rounded-4" />
				<Skeleton class="h-4 w-4/5 rounded-4" />
				<Skeleton class="h-4 w-2/3 rounded-4" />
			</div>
			<div class="flex flex-col">
				<div
					class="flex h-11 items-center border-b border-outline-gray-1 bg-surface-gray-1 px-3.5"
				>
					<Skeleton class="h-4 w-20 rounded-4" />
				</div>
				<div class="p-3.5">
					<Skeleton class="h-32 w-full rounded-6" />
				</div>
			</div>
		</div>
	</AssessmentCard>
</template>
<script setup lang="ts">
import {
	Alert,
	Badge,
	Button,
	ErrorMessage,
	FormControl,
	Skeleton,
	toast,
} from 'frappe-ui'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import { InputLabel } from 'frappe-ui/experimental'
import {
	computed,
	defineAsyncComponent,
	inject,
	reactive,
	ref,
	useId,
	watch,
} from 'vue'
import { useFrappe, useFrappeGetCall } from '@/data'
import type { FrappeError } from '@/data'
import AssessmentCard from '@/components/Assessment/AssessmentCard.vue'
import AssessmentCardHeader from '@/components/Assessment/AssessmentCardHeader.vue'
import AssignmentUploadPrompt from '@/components/Assessment/AssignmentUploadPrompt.vue'
import AssignmentPdfReview from '@/components/AssignmentPdfReview.vue'
import AssignmentMarksInput from '@/components/AssignmentMarksInput.vue'
import GradingLockNotice from '@/components/GradingLockNotice.vue'
import NextUngradedButton from '@/components/NextUngradedButton.vue'
import PaneResizer from '@/components/PaneResizer.vue'
import AssignmentReferenceFiles from '@/components/AssignmentReferenceFiles.vue'
import GradedRubric from '@/components/GradedRubric.vue'
import RubricGrading from '@/components/RubricGrading.vue'
import RubricPreview from '@/components/RubricPreview.vue'
import { activeRubric } from '@/utils/rubric'
import { forManualPart, gradedPart } from '@/utils/assignmentKit'
import type { ReferenceFile } from '@/components/AssignmentReferenceFiles.vue'
import type { ManualPart } from '@/utils/assignmentKit'
import { useArchiveColumns } from '@/composables/useArchiveColumns'
import { useSubmissionFilesClosed } from '@/composables/useSubmissionFilesClosed'
import ResultHeldNotice from '@/components/ResultHeldNotice.vue'
import SubmissionMarks from '@/components/SubmissionMarks.vue'
import ShortcutTooltip from '@/components/ShortcutTooltip.vue'
import LoadError from '@/components/LoadError.vue'
import { firstLoadError } from '@/utils/loadError'
import {
	sameBlock,
	saveShortcut,
	useKeyboardShortcuts,
} from '@/composables/useKeyboardShortcuts'
import router from '@/router'
import { assignmentVideoExtensions, validateFile } from '@/utils'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { safeUrl } from '@/utils/safeUrl'
import { audioUploadExtensions } from '@/utils/audio'
import AudioBlock from '@/components/AudioBlock.vue'
import { useAssessmentSchedule } from '@/composables/useAssessmentSchedule'
import type { ScheduledAssessment } from '@/composables/useAssessmentSchedule'
import { markLessonProgress } from '@/utils/markLessonProgress'
import type { SessionUser } from '@/types'

// fork: loaded for an Assignment Kit only
const ArchiveReview = defineAsyncComponent(() =>
	import('@/components/ArchiveReview.vue').then((m) => m.default)
)
const AssignmentKitPanel = defineAsyncComponent(() =>
	import('@/components/AssignmentKitPanel.vue').then((m) => m.default)
)
const AssignmentKitReviewNotes = defineAsyncComponent(() =>
	import('@/components/AssignmentKitReviewNotes.vue').then((m) => m.default)
)

// fork: group work only
const GroupWork = defineAsyncComponent(() =>
	import('@/components/GroupWork.vue').then((m) => m.default)
)
const GroupGrading = defineAsyncComponent(() =>
	import('@/components/GroupGrading.vue').then((m) => m.default)
)

type SubmissionStatus = 'Not Graded' | 'Pass' | 'Fail' | 'Awaiting results'

interface AssignmentDetails extends ScheduledAssessment {
	title: string
	question: string
	type:
		| 'Document'
		| 'PDF'
		| 'URL'
		| 'Assignment Kit'
		| 'Image'
		| 'Text'
		| 'Audio'
		| 'Video'
	max_marks?: number
	passing_percentage?: number
	group_work?: number
	reference_files?: ReferenceFile[]
	use_rubric?: number
	rubric?: string | null
}

interface SubmissionDoc {
	name: string
	username: string
	member_name?: string
	status: SubmissionStatus
	obtained_marks?: number
	max_marks?: number
	answer?: string | null
	assignment_attachment?: string | null
	comments?: string | null
	evaluator_annotations?: string | null
	evaluator_name?: string | null
	rubric_scores?: string | null
	evaluated_on?: string | null
	manual_part?: ManualPart | null
	can_grade_own?: boolean
}

interface OwnAnswer {
	assignment: string
	answer?: string | null
	assignment_attachment?: string | null
}

const SUBMISSION_API =
	'lms.lms.doctype.lms_assignment_submission.lms_assignment_submission'

const answer = ref<string | null>(null)
const attachment = ref<string | null>(null)
const comments = ref<string | null>(null)
const answerLabelId = useId()
const commentsLabelId = useId()
const user = inject<SessionUser>('$user')!
const isDirty = ref(false)
const isGradeLocked = ref<boolean>(false)
const isGradeWaiting = ref<boolean>(false)
// fork: group work, which its captain hands in with what each member did
const isCaptain = ref<boolean>(false)
const contributions = ref<Record<string, string>>({})
const groupWork = ref<{ reload: () => Promise<unknown> } | null>(null)
const groupGrading = ref<{ save: () => Promise<void> } | null>(null)

const props = withDefaults(
	defineProps<{
		assignmentID: string
		submissionName?: string
		showTitle?: boolean
		// Mounted inline in a lesson: no navigation, no grading, natural height.
		embedded?: boolean
	}>(),
	{
		submissionName: 'new',
		showTitle: true,
		embedded: false,
	}
)

// Starts as the prop and becomes the real name after the first save, so the
// next save updates it instead of inserting a duplicate (there is no route
// push to remount the card inline).
const currentSubmission = ref<string>(props.submissionName)
const root = ref<HTMLElement | null>(null)

const rootClass = computed<string>(() => {
	if (props.embedded) return ''
	return props.showTitle
		? 'h-full overflow-y-auto p-5'
		: 'h-full overflow-y-auto'
})

useKeyboardShortcuts({
	ignoreTyping: false,
	shortcuts: [
		{ ...saveShortcut(() => submitAssignment()), guard: sameBlock(root) },
	],
})

const assignment = reactive(
	useFrappeGetCall<{ message: AssignmentDetails }>(
		'lms.lms.doctype.lms_assignment.lms_assignment.get_assignment',
		{ name: props.assignmentID }
	)
)
const assignmentDoc = computed(() => assignment.data?.message ?? null)
const rubric = computed(() => activeRubric(assignmentDoc.value))

// After the assignment, and only for a real name: a card holding 'new' has none.
const submission = reactive(
	useFrappeGetCall<{ message: SubmissionDoc }>(
		() =>
			assignmentDoc.value && currentSubmission.value != 'new'
				? `${SUBMISSION_API}.get_submission`
				: null,
		() => ({ name: currentSubmission.value })
	)
)
// A learner who already filed lands on that submission, so a graded one is not offered the form.
const ownSubmission = reactive(
	useFrappeGetCall<{ message: string | null }>(
		() =>
			assignmentDoc.value && currentSubmission.value == 'new'
				? `${SUBMISSION_API}.get_own_submission`
				: null,
		() => ({ assignment: props.assignmentID })
	)
)
watch(
	() => ownSubmission.data?.message,
	(name) => {
		if (name) currentSubmission.value = name
	}
)

// A copy: a reviewer sets the status on it before saving.
const submissionDoc = ref<SubmissionDoc | null>(null)
watch(
	() => submission.data,
	(body) => {
		if (body) submissionDoc.value = forManualPart(body.message)
	},
	{ immediate: true }
)

const reload = () => {
	assignment.mutate()
	submission.mutate()
}

const { call } = useFrappe()
const sendSubmission = <T>(method: string, params: Record<string, unknown>) =>
	call
		.post<{ message: T }>(`${SUBMISSION_API}.${method}`, params)
		.then((body) => body.message)

// fork: as `save_own_submission`, for the learner or for their group
const saveAnswer = async (params: Record<string, unknown>): Promise<string> => {
	if (!assignmentDoc.value?.group_work)
		return sendSubmission<string>('save_own_submission', params)
	const { message } = await call.post<{ message: string }>(
		'lms.lms.group_work.work.submit_group_work',
		{ ...params, contributions: contributions.value }
	)
	await groupWork.value?.reload()
	return message
}

const isOwnSubmission = computed<boolean>(
	() =>
		Boolean(user.data?.username) &&
		submissionDoc.value?.username === user.data?.username
)

const loadError = computed(
	() => firstLoadError(assignment) ?? firstLoadError(submission)
)

// Not deep: the grade select edits the doc in place, and a deep watch would
// copy the saved comments over unsaved ones. Each load or save swaps the doc.
watch(submissionDoc, (doc) => {
	if (!doc) return
	if (doc.answer) answer.value = doc.answer
	if (doc.assignment_attachment) attachment.value = doc.assignment_attachment
	if (doc.comments) comments.value = doc.comments
})

const isSubmitting = ref(false)

const submitAssignment = () => {
	if (isSubmitting.value) return
	if (scheduleBlocked.value && !canGradeSubmission.value) {
		toast.error(scheduleMessage.value)
		return
	}
	isSubmitting.value = true

	if (currentSubmission.value != 'new') {
		updateSubmission()
	} else {
		addNewSubmission()
	}
}

const prepareSubmissionDoc = (): OwnAnswer => {
	const doc: OwnAnswer = {
		assignment: props.assignmentID,
	}
	if (!showUploader()) {
		doc.answer = answer.value
	} else {
		doc.assignment_attachment = attachment.value
	}
	return doc
}

const addNewSubmission = () => {
	const doc = prepareSubmissionDoc()
	if (!doc.assignment_attachment && !doc.answer) {
		toast.error(
			__('Please provide an answer or upload a file before submitting.')
		)
		isSubmitting.value = false
		return
	}
	saveAnswer({ ...doc })
		.then((name) => {
			toast.success(__('Assignment submitted successfully'))
			currentSubmission.value = name
			if (!props.embedded) {
				router.push({
					name: 'AssignmentSubmission',
					params: {
						assignmentID: props.assignmentID,
						submissionName: name,
					},
					query: {
						fromLesson: router.currentRoute.value.query.fromLesson,
						batch: router.currentRoute.value.query.batch, // fork: utils/submissionBatch.ts
					},
				})
			}
			markLessonProgress()
			isDirty.value = false
		})
		.catch((err: FrappeError) => {
			toast.error(err.messages?.[0] || err.message)
			console.error(err)
		})
		.finally(() => {
			isSubmitting.value = false
		})
}

// The learner edits their answer; a reviewer grades it. Staff may do both on their own.
const saveChanges = async (): Promise<unknown> => {
	if (groupGrading.value) return groupGrading.value.save()
	const saved = submission.data?.message
	if (isOwnSubmission.value && saved?.status == 'Not Graded') {
		await saveAnswer({
			assignment: props.assignmentID,
			answer: answer.value,
			assignment_attachment: attachment.value,
		})
	}
	const isGradeChanged =
		submissionDoc.value?.status != saved?.status ||
		submissionDoc.value?.obtained_marks != saved?.obtained_marks ||
		submissionDoc.value?.rubric_scores != saved?.rubric_scores ||
		(comments.value || '') != (saved?.comments || '')
	if (isOwnSubmission.value && !(canGradeSubmission.value && isGradeChanged))
		return
	return sendSubmission('grade_submission', {
		name: currentSubmission.value,
		status: submissionDoc.value?.status,
		obtained_marks: submissionDoc.value?.obtained_marks,
		rubric_scores: submissionDoc.value?.rubric_scores,
		comments: comments.value,
	})
}

const updateSubmission = () => {
	saveChanges()
		.then(() => {
			isDirty.value = false
			toast.success(__('Changes saved successfully'))
			submission.mutate()
		})
		.catch((err: FrappeError) => {
			toast.error(err.messages?.[0] || err.message)
			console.error(err)
		})
		.finally(() => {
			isSubmitting.value = false
		})
}

const saveSubmission = (file: { file_url: string }): void => {
	isDirty.value = true
	attachment.value = file.file_url
}

const getType = (): string[] | undefined => {
	const type = assignmentDoc.value?.type
	if (type == 'Image') {
		return ['image/*']
	} else if (type == 'Document') {
		return [
			'.doc',
			'.docx',
			'.odt',
			'.xml',
			'application/msword',
			'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
		]
	} else if (type == 'PDF') {
		return ['.pdf']
	} else if (type == 'Audio') {
		return audioUploadExtensions.map((extension) => `.${extension}`)
	} else if (type == 'Video') {
		return assignmentVideoExtensions.map((extension) => `.${extension}`)
	}
}

const removeSubmission = (): void => {
	isDirty.value = true
	attachment.value = null
}

// Grading lives on the standalone submission page only. Matches require_grader: an
// LMS Instructor alone may not grade others, and the server says who grades their own.
const canGradeSubmission = computed(() => {
	return (
		!props.embedded &&
		(isOwnSubmission.value
			? Boolean(user.data?.can_review_assessments) &&
			  Boolean(submissionDoc.value?.can_grade_own)
			: Boolean(user.data?.can_grade_assignments)) &&
		currentSubmission.value != 'new'
	)
})

const isGroupMate = computed(
	() => Boolean(assignmentDoc.value?.group_work) && !isCaptain.value
)

const canModifyAssignment = computed(() => {
	if (scheduleBlocked.value || isGroupMate.value) {
		return false
	}
	if (currentSubmission.value == 'new') {
		return true
	} else if (
		isOwnSubmission.value &&
		submissionDoc.value?.status == 'Not Graded'
	) {
		return true
	}
	return false
})

const { scheduleBlocked, scheduleMessage } = useAssessmentSchedule(
	() => assignmentDoc.value,
	{
		opensOn: (date) => __('This assignment opens on {0}.').format(date),
		ended: () => __('The schedule for this assignment has ended.'),
	}
)

const saveLabel = computed(() =>
	currentSubmission.value == 'new' ? __('Submit') : __('Save')
)

const submissionStatusOptions = computed(() => {
	return [
		{ label: __('Not Graded'), value: 'Not Graded' },
		{ label: __('Pass'), value: 'Pass' },
		{ label: __('Fail'), value: 'Fail' },
	]
})

const statusTheme = computed(() => {
	if (!submissionDoc.value) {
		return 'amber'
	} else if (submissionDoc.value.status == 'Pass') {
		return 'green'
	} else if (submissionDoc.value.status == 'Awaiting results') {
		return 'gray'
	} else if (submissionDoc.value.status == 'Not Graded') {
		return 'blue'
	} else {
		return 'red'
	}
})

// fork: an Assignment Kit is submitted by its submit.py and read file by file.
const isKit = computed(() => assignmentDoc.value?.type === 'Assignment Kit')
const isArchiveReview = computed(
	() =>
		isKit.value &&
		!props.embedded &&
		Boolean(submissionDoc.value?.assignment_attachment)
)
const { isGradingOpen, gradingWidth, reviewColumns } =
	useArchiveColumns(isArchiveReview)
const gradedAssignment = computed(() =>
	gradedPart(assignmentDoc.value!, submissionDoc.value?.manual_part)
)

const showUploader = (): boolean => {
	return ['PDF', 'Image', 'Document', 'Audio', 'Video'].includes(
		assignmentDoc.value?.type ?? ''
	)
}

const isFileClosed = useSubmissionFilesClosed(() =>
	showUploader() && submissionDoc.value?.assignment_attachment
		? currentSubmission.value
		: null
)
</script>
